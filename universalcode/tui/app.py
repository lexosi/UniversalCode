from __future__ import annotations

import asyncio
import uuid
from typing import ClassVar

from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    Footer,
    Header,
    Input,
    RichLog,
)

from universalcode.application.tool_extractor import extract_tool_calls
from universalcode.domain.chat import (
    Message,
    Role,
    StreamEvent,
    TextDelta,
)
from universalcode.domain.tool import Tool, ToolCall
from universalcode.infrastructure.di import Dependencies, build_dependencies
from universalcode.infrastructure.logging import setup_logging
from universalcode.tui.screens.help_modal import HelpModal
from universalcode.tui.widgets.confirmation_modal import ConfirmationModal
from universalcode.tui.widgets.diff_view import DiffViewModal
from universalcode.tui.widgets.file_tree_panel import FileTreePanel
from universalcode.tui.widgets.history_panel import HistoryPanel
from universalcode.tui.widgets.terminal_panel import TerminalPanel


class UniversalCodeApp(App[None]):
    """Minimal Textual app – file tree, chat panel."""

    CSS_PATH = "styles.tcss"

    BINDINGS: ClassVar[list[BindingType]] = [
        ("escape", "cancel", "Cancel"),
        ("ctrl+q", "quit", "Quit"),
        ("ctrl+shift+l", "send_capture_to_chat", "Send capture"),
        ("ctrl+shift+s", "send_selection_to_chat", "Send selection"),
        ("ctrl+h", "toggle_history", "Toggle history"),
        # Priority so `?` triggers help even when a TerminalPanel has focus
        # and would otherwise forward the character to the pty.
        Binding("?", "show_help", "Help", priority=True),
    ]

    def __init__(self, dependencies: Dependencies | None = None) -> None:
        super().__init__()
        deps = dependencies or build_dependencies(
            confirmer=self._confirm_run_command
        )
        self._use_case = deps.send_message
        self._storage = deps.storage
        self._fs = deps.filesystem
        self._llm = deps.llm
        self._run_command_use_case = deps.execute_ai_command
        self._terminals = deps.terminals
        self._cwd = deps.config.app.cwd
        self._bridge = deps.bridge_to_chat
        self._load_context = deps.load_project_context
        self._prompt_regexes: dict[str, str] = {
            "cmd": deps.config.terminals.cmd_prompt_regex,
            "powershell": deps.config.terminals.powershell_prompt_regex,
        }
        self._session_id: str = ""

        # Header status (§5.1): "UniversalCode | <model> | cwd: <cwd>".
        # Derive the label from the *wired* adapter (deps.llm.MODEL), not from
        # config, so the header can never claim a model the LLM port is not
        # actually running. Stubs lack MODEL -> "offline".
        active_model: str = getattr(deps.llm, "MODEL", "offline")
        self.title = "UniversalCode"
        self.sub_title = f"{active_model} | cwd: {deps.config.app.cwd}"

        # Tracks the currently running chat-turn task so Esc can cancel it.
        self._chat_task: asyncio.Task[None] | None = None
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
            # ---- left pane: file tree (20%)
            yield FileTreePanel(self._fs)

            # ---- center pane: chat (50%)
            with Vertical(id="main-area"):
                self._chat_log = RichLog(
                    highlight=True, markup=True, wrap=True, auto_scroll=True
                )
                yield self._chat_log
                self._history_panel = HistoryPanel()
                yield self._history_panel
                self._input = Input(
                    placeholder="Type your message…", id="msg-input"
                )
                yield self._input

            # ---- right pane: two elevated terminals stacked (30%, 50/50 vertical)
            with Vertical(id="terminal-column"):
                yield TerminalPanel(
                    terminal=self._terminals["powershell"],
                    shell="powershell",
                    cwd=self._cwd,
                    prompt_regex=self._prompt_regexes["powershell"],
                )
                yield TerminalPanel(
                    terminal=self._terminals["cmd"],
                    shell="cmd",
                    cwd=self._cwd,
                    prompt_regex=self._prompt_regexes["cmd"],
                )
        yield Footer()

    # ------------------------------------------------------------ actions

    async def on_mount(self) -> None:
        self._input.focus()
        context = await self._load_context.execute()
        self._session_id = context.session.id
        for msg in context.messages:
            self._render_message(msg)
        for cmd in context.commands:
            await self._history_panel.add_capture(cmd)

    def _render_message(self, msg: Message) -> None:
        """Render a persisted Message into the chat log on startup reload."""
        if msg.role == Role.USER:
            self._chat_log.write(f"[bold]{msg.content}[/bold]", shrink=False)
        elif msg.role == Role.ASSISTANT:
            self._chat_log.write(msg.content)
        elif msg.role == Role.TOOL:
            self._chat_log.write(f"[dim]{msg.content}[/dim]")
        # SYSTEM messages are config, not displayed.

    # ------------------------------------------------------------ bridge mode A

    def _find_focused_terminal_panel(self) -> TerminalPanel | None:
        focused = self.focused
        if focused is None:
            return None
        if isinstance(focused, TerminalPanel):
            return focused
        for ancestor in focused.ancestors:
            if isinstance(ancestor, TerminalPanel):
                return ancestor
        return None

    def action_send_capture_to_chat(self) -> None:
        """Append the focused terminal's most recent capture to the chat input."""
        panel = self._find_focused_terminal_panel()
        if panel is None or panel.last_capture is None:
            return
        block = self._bridge.execute(panel.last_capture)
        current = self._input.value
        self._input.value = (current + "\n" + block) if current else block

    def action_send_selection_to_chat(self) -> None:
        """Append the focused terminal's mouse selection to the chat input.

        Silent no-op if no panel is focused or the selection is empty —
        same UX shape as ``action_send_capture_to_chat``.
        """
        panel = self._find_focused_terminal_panel()
        if panel is None:
            return
        text = panel.selection_text
        if not text:
            return
        current = self._input.value
        self._input.value = (current + "\n" + text) if current else text

    # ------------------------------------------------------------ bridge mode C

    def action_toggle_history(self) -> None:
        """Show or hide the capture-history panel (Ctrl+H)."""
        self._history_panel.display = not self._history_panel.display

    async def on_terminal_panel_command_captured(
        self, message: TerminalPanel.CommandCaptured
    ) -> None:
        """Bubble a Mode A capture into the history panel and persist it.

        Persistence is best-effort against the storage port: stub adapters
        are no-ops; the SqliteStorageAdapter still raises NotImplementedError
        for ``add_command`` until step 24 lands. Either path is silenced so
        the panel stays usable in any wiring.
        """
        await self._history_panel.add_capture(message.capture)
        try:
            await self._storage.add_command(message.capture)
        except NotImplementedError:
            pass

    async def on_history_panel_send_requested(
        self, message: HistoryPanel.SendRequested
    ) -> None:
        block = self._bridge.execute(message.capture)
        current = self._input.value
        self._input.value = (current + "\n" + block) if current else block

    async def on_history_panel_copy_requested(
        self, message: HistoryPanel.CopyRequested
    ) -> None:
        block = self._bridge.execute(message.capture)
        self.copy_to_clipboard(block)

    async def on_history_panel_delete_requested(
        self, message: HistoryPanel.DeleteRequested
    ) -> None:
        await self._history_panel.remove_capture(message.index)

    # ------------------------------------------------------------ help / cancel

    def action_show_help(self) -> None:
        """Push the help modal listing every keybinding (``?``)."""
        self.push_screen(HelpModal())

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        """Suppress ``show_help`` when an Input has focus.

        The ``?`` binding is ``priority=True`` so it fires even from inside a
        TerminalPanel (whose ``on_key`` would otherwise forward `?` to the
        pty). That priority would also steal `?` from the chat Input. Here
        we tell Textual to skip the action when an Input is focused, which
        lets the keypress fall through to normal text editing.
        """
        if action == "show_help" and isinstance(self.focused, Input):
            return False
        return True

    def action_cancel(self) -> None:
        """Cancel the in-flight chat turn (§13.1).

        No-op if no turn is in progress. The cancelled task surfaces a
        ``[cancelled]`` marker into the chat log via its CancelledError
        handler in ``_process_user_turn``.
        """
        if self._chat_task is not None and not self._chat_task.done():
            self._chat_task.cancel()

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
            result = await self._run_command_use_case.execute(tc)
            if "error" in result:
                return (
                    f"Command not executed: {result['error']}\n"
                    f"exit_code: {result['exit_code']}"
                )
            return (
                f"exit_code: {result['exit_code']}\n"
                f"stdout:\n{result['stdout']}"
            )
        return f"Unknown tool: {tc.name}"

    async def _confirm_run_command(
        self, shell: str, command: str, is_dangerous: bool
    ) -> bool:
        modal = ConfirmationModal(
            shell=shell, command=command, is_dangerous=is_dangerous
        )
        self.push_screen(modal)
        return await modal.decision_future

    def on_file_tree_panel_attachment_requested(
        self, message: FileTreePanel.AttachmentRequested
    ) -> None:
        self._pending_attachment = message.path

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        user_text = event.value.strip()
        if not user_text:
            return
        if self._chat_task is not None and not self._chat_task.done():
            return  # already processing a turn — ignore until it finishes
        event.input.value = ""
        self._chat_task = asyncio.create_task(self._process_user_turn(user_text))

    async def _process_user_turn(self, user_text: str) -> None:
        """Drive one user → assistant turn. Cancellable via Esc (§13.1)."""
        self._input.disabled = True
        try:
            content = user_text
            if self._pending_attachment:
                content = f"[Attached: {self._pending_attachment}]\n{content}"
                self._pending_attachment = ""

            user_msg = Message(
                id=str(uuid.uuid4()), role=Role.USER, content=content
            )
            await self._storage.add_message(user_msg)
            self._chat_log.write(f"[bold]{content}[/bold]", shrink=False)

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
                        self._chat_log.write(stream_event.text)

                assistant_text = "".join(
                    e.text for e in events if isinstance(e, TextDelta)
                )
                # Extract the tool calls the model requested THIS turn before
                # building the assistant Message so its `tool_calls` can carry
                # the tool_use ids the adapters re-inject into the wire.
                tool_calls = extract_tool_calls(events)
                if assistant_text or tool_calls:
                    assistant_msg = Message(
                        id=str(uuid.uuid4()),
                        role=Role.ASSISTANT,
                        content=assistant_text,
                        tool_calls=tuple(tool_calls),
                    )
                    await self._storage.add_message(assistant_msg)
                    conversation.append(assistant_msg)

                if not tool_calls:
                    break
                for tc in tool_calls:
                    result_content = await self._execute_tool_call(tc)
                    tool_msg = Message(
                        id=str(uuid.uuid4()),
                        role=Role.TOOL,
                        content=result_content,
                        metadata={"tool_call_id": tc.id},
                        tool_call_id=tc.id,
                    )
                    await self._storage.add_message(tool_msg)
                    conversation.append(tool_msg)
        except asyncio.CancelledError:
            self._chat_log.write("[dim][cancelled][/dim]")
            raise
        finally:
            self._input.disabled = False
            self._input.focus()


def run_app() -> None:
    """Entry point for the TUI."""
    setup_logging()
    UniversalCodeApp().run()
