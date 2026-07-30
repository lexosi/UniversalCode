from __future__ import annotations

import asyncio
from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Static

from universalcode.application.apply_diff import compute_patched_text
from universalcode.ports.filesystem_port import FileSystemPort


class DiffViewModal(ModalScreen[bool]):
    """Left/right diff preview with A to accept, R to reject."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("a", "accept_diff", "Accept"),
        ("r", "reject_diff", "Reject"),
    ]

    class DecisionMade(Message):
        def __init__(self, accepted: bool) -> None:
            self.accepted = accepted
            super().__init__()

    def __init__(
        self, filesystem: FileSystemPort, file_path: str, unified_diff: str
    ) -> None:
        super().__init__()
        self._fs = filesystem
        self._file_path = file_path
        self._unified_diff = unified_diff
        self.decision_future: asyncio.Future[bool] = asyncio.Future()

    async def on_mount(self) -> None:
        try:
            original = await self._fs.read_file(self._file_path)
        except FileNotFoundError:
            original = "(new file)"
        patched = compute_patched_text(original, self._unified_diff)

        left_vert = self.query_one("#original-pane", Vertical)
        left_vert.mount(Static(original, id="orig-content"))
        right_vert = self.query_one("#patched-pane", Vertical)
        right_vert.mount(Static(patched, id="patched-content"))

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static("DiffView — A: accept  R: reject", classes="title")
            with Horizontal():
                with Vertical(id="original-pane"):
                    yield Static("[bold]Original[/]", classes="label")
                with Vertical(id="patched-pane"):
                    yield Static("[bold]Patched[/]", classes="label")

    def action_accept_diff(self) -> None:
        self.decision_future.set_result(True)
        self.post_message(self.DecisionMade(accepted=True))
        self.dismiss(True)

    def action_reject_diff(self) -> None:
        self.decision_future.set_result(False)
        self.post_message(self.DecisionMade(accepted=False))
        self.dismiss(False)
