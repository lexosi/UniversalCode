"""Capture history panel — spec §5.6 mode C.

Collapsible panel listing ``CommandCapture`` entries from the *current
session* in reverse-chronological order. Each row exposes ``[Send]`` /
``[Copy]`` / ``[Delete]`` buttons. The panel posts ``SendRequested`` /
``CopyRequested`` / ``DeleteRequested`` messages for the host App to
handle (formatting, clipboard, persistence). The panel itself owns no
business logic — it is presentation only.

Visibility is toggled by the App-level Ctrl+H binding by flipping
``self.display``. Initial visibility is hidden.
"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Static

from universalcode.domain.terminal import CommandCapture


class HistoryPanel(Vertical):
    """Collapsible list of captured commands."""

    DEFAULT_CSS = """
    HistoryPanel {
        height: auto;
        max-height: 50%;
        border: solid $panel;
    }

    HistoryPanel #history-title {
        height: 1;
        background: $panel;
        color: $text;
        text-style: bold;
        padding: 0 1;
    }

    HistoryPanel .history-row {
        height: 3;
        width: 100%;
    }

    HistoryPanel .history-cmd {
        width: 1fr;
        padding: 1 1 0 1;
    }

    HistoryPanel .history-btn {
        width: auto;
        min-width: 8;
    }
    """

    class SendRequested(Message):
        def __init__(self, capture: CommandCapture) -> None:
            super().__init__()
            self.capture = capture

    class CopyRequested(Message):
        def __init__(self, capture: CommandCapture) -> None:
            super().__init__()
            self.capture = capture

    class DeleteRequested(Message):
        def __init__(self, index: int) -> None:
            super().__init__()
            self.index = index

    def __init__(self) -> None:
        super().__init__(id="history-panel")
        self._captures: list[CommandCapture] = []
        self.display = False

    @property
    def captures(self) -> list[CommandCapture]:
        return list(self._captures)

    def compose(self) -> ComposeResult:
        yield Static("Capture History", id="history-title")
        self._list = VerticalScroll(id="history-list")
        yield self._list

    async def add_capture(self, capture: CommandCapture) -> None:
        """Prepend *capture* (most recent first) and refresh the row widgets."""
        self._captures.insert(0, capture)
        await self._refresh()

    async def remove_capture(self, index: int) -> None:
        if 0 <= index < len(self._captures):
            del self._captures[index]
            await self._refresh()

    async def _refresh(self) -> None:
        if not self.is_mounted:
            return
        await self._list.remove_children()
        for index, capture in enumerate(self._captures):
            await self._list.mount(self._build_row(index, capture))

    def _build_row(self, index: int, capture: CommandCapture) -> Horizontal:
        label = Static(
            f"[{capture.shell}] {capture.command}", classes="history-cmd"
        )
        send_btn = Button(
            "Send", id=f"history-send-{index}", classes="history-btn"
        )
        copy_btn = Button(
            "Copy", id=f"history-copy-{index}", classes="history-btn"
        )
        delete_btn = Button(
            "Delete", id=f"history-delete-{index}", classes="history-btn"
        )
        return Horizontal(
            label, send_btn, copy_btn, delete_btn, classes="history-row"
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if not button_id or not button_id.startswith("history-"):
            return
        rest = button_id[len("history-") :]
        action, _, idx_str = rest.partition("-")
        try:
            index = int(idx_str)
        except ValueError:
            return
        if not (0 <= index < len(self._captures)):
            return
        capture = self._captures[index]
        if action == "send":
            self.post_message(self.SendRequested(capture))
        elif action == "copy":
            self.post_message(self.CopyRequested(capture))
        elif action == "delete":
            self.post_message(self.DeleteRequested(index))
