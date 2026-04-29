from __future__ import annotations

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
from universalcode.domain.chat import Message, Role, TextDelta
from universalcode.infrastructure.di import build_dependencies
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

        msg = Message(id=str(uuid.uuid4()), role=Role.USER, content=content)
        await self._storage.add_message(msg)

        self._log.write(f"[bold]{content}[/bold]", shrink=False)

        # ---- stream assistant response
        try:
            async for stream_event in self._use_case.execute(
                [msg],
                system="You are a concise assistant.",
            ):
                if isinstance(stream_event, TextDelta):
                    self._log.write(stream_event.text, end="")
        finally:
            self._input.disabled = False
            self._input.focus()


def run_app() -> None:
    """Entry point for the TUI."""
    UniversalCodeApp().run()
