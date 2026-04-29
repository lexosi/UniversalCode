from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import nullcontext

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    Footer,
    Header,
    Input,
    RichLog,
    Static,
)

from universalcode.application.send_message import SendMessageUseCase
from universalcode.application.tool_extractor import extract_tool_calls
from universalcode.domain.chat import (
    Message,
    Role,
    StreamEvent,
    TextDelta,
    ToolCallStart,
    ToolCallDelta,
    ToolCallEnd,
)
from universalcode.domain.tool import Tool, ToolCall
from universalcode.infrastructure.di import build_dependencies
from universalcode.tui.widgets.diff_view import DiffViewModal
from universalcode.tui.widgets.file_tree_panel import FileTreePanel


class UniversalCodeApp(App[None]):
    """Minimal Textual app – file tree, chat panel."""

    CSS_PATH = "styles.tcss"

    BINDINGS = [
        ("escape", "cancel", "Cancel"),
        ("ctrl+q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        deps = build_dependencies()
        self._use_case = SendMessageUseCase(deps.llm, deps.storage)
        self._storage = deps.storage
        self._fs = deps.filesystem
        self._llm = deps.llm
        self._tools: list[Tool] = [
            Tool(
                name="read_file",
                description="Read the contents of a file",
                parameters_json_schema={
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Relative path to the file to read",
                        },
                    },
                    "required": ["path"],
                },
            ),
            Tool(
                name="propose_diff",
                description="Propose a unified diff for a file",
                parameters_json_schema={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative file path"},
                        "unified_diff": {"type": "string", "description": "Unified diff to apply"},
                    },
                    "required": ["path", "unified_diff"],
                },
            ),
            Tool(
                name="run_command",
                description="Run a shell command inside a terminal",
                parameters_json_schema={
                    "type": "object",
                    "properties": {
                        "shell": {
                            "type": "string",
                            "enum": ["powershell", "cmd"],
                        },
                        "command": {"type": "string"},
                    },
                    "required": ["shell", "command"],
                },
            ),
        ]
        self._pending_attachment: str = ""

    # ------------------------------------------------------------ compose

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal():
            # ---- left pane: file tree
            yield FileTreePanel(self._fs)

            # ---- right pane: chat
            with Vertical(id="main-area"):
                yield Static("[bold]UniversalCode[/] — v0.1", id="status")
                self._log = RichLog(highlight=True, markup=True, wrap=True, auto_scroll=True)
                yield self._log
                self._input = Input(placeholder="Type your message…", id="msg-input")
                yield self._input
        yield Footer()

    # ------------------------------------------------------------ actions

    async def on_mount(self) -> None:
        self._input.focus()

    async def _execute_tool_call(self, tc: ToolCall) -> str:
        if tc.name == "read_file":
            path = tc.args.get("path", "")
            try:
                content = await self._fs.read_file(path)
                return f"File content:\n{content}"
            except Exception as exc:
                return f"Error reading file: {exc}"
        if tc.name == "propose_diff":
            diff_text = tc.args.get("unified_diff", "")
            file_path = tc.args.get("path", "")
            modal = DiffViewModal(self._fs, file_path, diff_text)
            self.push_screen(modal)
            accepted = await modal.decision_future
            if accepted:
                await self._fs.apply_diff(file_path, diff_text)
                try:
                    from universalcode.domain.diff import DiffProposal, DiffStatus
                    diff_rec = DiffProposal(
                        file_path=file_path,
                        unified_diff=diff_text,
                        status=DiffStatus.APPLIED,
                    )
                    await self._storage.add_diff(diff_rec)
                except NotImplementedError:
                    pass
                return "Diff applied."
            else:
                try:
                    from universalcode.domain.diff import DiffProposal, DiffStatus
                    diff_rec = DiffProposal(
                        file_path=file_path,
                        unified_diff=diff_text,
                        status=DiffStatus.REJECTED,
                    )
                    await self._storage.add_diff(diff_rec)
                except NotImplementedError:
                    pass
                return "Diff rejected by user."
        if tc.name == "run_command":
            return "Command execution not yet implemented."
        return f"Unknown tool: {tc.name}"

    def on_file_tree_panel_attachment_requested(
        self, message: FileTreePanel.AttachmentRequested
    ) -> None:
        self._pending_attachment = message.path

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        user_text = event.value.strip()
        if not user_text:
            return

        event.input.value = ""
        self._input.disabled = True

        # ---- user message (prepend attachment header if any)
        content = user_text
        if self._pending_attachment:
            content = f"[Attached: {self._pending_attachment}]\n{content}"
            self._pending_attachment = ""

        user_msg = Message(id=str(uuid.uuid4()), role=Role.USER, content=content)
        await self._storage.add_message(user_msg)

        self._log.write(f"[bold]{content}[/bold]", shrink=False)

        conversation: list[Message] = [user_msg]
        max_turns = 10
        turn = 0

        while turn < max_turns:
            turn += 1
            events: list[StreamEvent] = []
            async for stream_event in self._llm.stream(
                conversation,
                system="You are a concise assistant.",
                tools=self._tools,
            ):
                events.append(stream_event)
                if isinstance(stream_event, TextDelta):
                    self._log.write(stream_event.text)

            # assemble the assistant text from the stream
            assistant_text = "".join(
                e.text for e in events if isinstance(e, TextDelta)
            )
            if assistant_text:
                assistant_msg = Message(
                    id=str(uuid.uuid4()),
                    role=Role.ASSISTANT,
                    content=assistant_text,
                )
                await self._storage.add_message(assistant_msg)
                conversation.append(assistant_msg)

            tool_calls = extract_tool_calls(events)
            if not tool_calls:
                break

            for tc in tool_calls:
                result_content = await self._execute_tool_call(tc)
                tool_msg = Message(
                    id=str(uuid.uuid4()),
                    role=Role.TOOL,
                    content=result_content,
                    metadata={"tool_call_id": tc.id},
                )
                await self._storage.add_message(tool_msg)
                conversation.append(tool_msg)

        self._input.disabled = False
        self._input.focus()


def run_app() -> None:
    """Entry point for the TUI."""
    UniversalCodeApp().run()
