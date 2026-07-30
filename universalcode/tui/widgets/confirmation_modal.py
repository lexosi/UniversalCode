"""Confirmation modal for AI-initiated `run_command` tool calls.

Two render branches selected at construction time via `is_dangerous`:

* Normal: shows shell + command, single keypress `A` allows, `R` (or `Esc`) rejects.
* Dangerous: shows a red banner + an Input; user must type exactly ``yes`` and
  press Enter to allow. Anything else clears the input and updates the hint.
  `Esc` rejects.

Per spec §5.5 / §5.8.
"""

from __future__ import annotations

import asyncio
from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Input, Static

CONFIRM_LITERAL = "yes"


class ConfirmationModal(ModalScreen[bool]):
    """Confirm an AI-initiated shell command."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("a", "accept", "Allow", show=True, priority=True),
        Binding("r", "reject", "Reject", show=True, priority=True),
        Binding("escape", "reject", "Reject", show=False, priority=True),
    ]

    class Decided(Message):
        def __init__(self, accepted: bool) -> None:
            self.accepted = accepted
            super().__init__()

    def __init__(self, shell: str, command: str, is_dangerous: bool) -> None:
        super().__init__()
        self._shell = shell
        self._command = command
        self._is_dangerous = is_dangerous
        self.decision_future: asyncio.Future[bool] = asyncio.Future()

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-root"):
            if self._is_dangerous:
                yield Static(
                    "[bold red]DANGEROUS COMMAND[/]",
                    classes="title",
                    id="confirm-title",
                )
            else:
                yield Static(
                    "[bold]Run command?[/]",
                    classes="title",
                    id="confirm-title",
                )
            yield Static(f"Shell: [bold]{self._shell}[/]", classes="meta")
            yield Static(f"$ {self._command}", classes="cmd", id="confirm-cmd")
            if self._is_dangerous:
                yield Static(
                    f"Type [bold]{CONFIRM_LITERAL}[/] and press Enter to allow. "
                    "Esc rejects.",
                    classes="hint",
                    id="confirm-hint",
                )
                yield Input(
                    placeholder=f"type {CONFIRM_LITERAL!r} to confirm",
                    id="confirm-input",
                )
            else:
                yield Static(
                    "[A]llow  /  [R]eject", classes="hint", id="confirm-hint"
                )

    async def on_mount(self) -> None:
        if self._is_dangerous:
            self.query_one("#confirm-input", Input).focus()

    def action_accept(self) -> None:
        # In dangerous mode the `A` keybind must NOT short-circuit the
        # type-confirm gate. Force the user to type the literal.
        if self._is_dangerous:
            return
        self._decide(True)

    def action_reject(self) -> None:
        self._decide(False)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if not self._is_dangerous:
            return
        if event.value.strip().lower() == CONFIRM_LITERAL:
            self._decide(True)
        else:
            event.input.value = ""
            hint = self.query_one("#confirm-hint", Static)
            hint.update(
                f"Wrong input. Type exactly [bold]{CONFIRM_LITERAL}[/] and press "
                "Enter, or press Esc to reject."
            )

    def _decide(self, accepted: bool) -> None:
        if not self.decision_future.done():
            self.decision_future.set_result(accepted)
        self.post_message(self.Decided(accepted=accepted))
        self.dismiss(accepted)
