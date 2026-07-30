"""Keyboard shortcuts modal — triggered by the App-level ``?`` binding.

Shows every public keybinding declared on ``UniversalCodeApp`` in a single
table. Dismissed by ``Esc`` or by pressing ``?`` again.
"""

from __future__ import annotations

from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

_ROWS: tuple[tuple[str, str], ...] = (
    ("Esc", "Cancel in-flight LLM stream"),
    ("Ctrl+Q", "Quit"),
    ("Ctrl+Shift+L", "Send last terminal capture to chat"),
    ("Ctrl+Shift+S", "Send terminal selection to chat"),
    ("Ctrl+H", "Toggle capture-history panel"),
    ("?", "Show / hide this help"),
)


class HelpModal(ModalScreen[None]):
    """Modal listing all keyboard shortcuts."""

    DEFAULT_CSS = """
    HelpModal {
        align: center middle;
    }

    HelpModal > Vertical {
        width: 60;
        max-height: 90%;
        background: $panel;
        border: solid $accent;
        padding: 1 2;
    }

    HelpModal #help-title {
        height: 1;
        text-style: bold;
        color: $text;
        margin-bottom: 1;
    }

    HelpModal DataTable {
        height: 1fr;
    }
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "close", "Close", priority=True),
        Binding("question_mark", "close", "Close", priority=True),
    ]

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static("Keyboard shortcuts", id="help-title")
            table: DataTable[str] = DataTable(zebra_stripes=True, cursor_type="row")
            table.add_columns("Key", "Action")
            for key, description in _ROWS:
                table.add_row(key, description)
            yield table

    def action_close(self) -> None:
        self.dismiss()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        # Enter or double‑click on a row closes the modal
        self.dismiss()

    def on_mount(self) -> None:
        self.focus()

    def on_data_table_cell_selected(self, event: DataTable.CellSelected) -> None:
        self.dismiss()
