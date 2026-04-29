"""SelectableRichLog — RichLog subclass with mouse-driven text selection.

Implements spec §5.6 mode B: mouse-drag selection inside a terminal pane,
read by the app via ``selection_text`` and pushed to the chat input on
Ctrl+Shift+S.

**v0.1 limitation:** selection is functional (text is captured correctly)
but has no visual highlight rendering. Visual selection highlight is
deferred to v0.2.
"""

from __future__ import annotations

from typing import Any

from textual.events import MouseDown, MouseMove, MouseUp
from textual.widgets import RichLog


class SelectableRichLog(RichLog):
    """RichLog with mouse-down/drag/up selection tracking.

    Selection is stored as a normalized-on-read tuple
    ``(start_line, start_col, end_line, end_col)`` where line indices are
    document-absolute (i.e. ``scroll_y + event.y``). The text is extracted
    via the public ``selection_text`` property by walking
    ``self.lines[i].text`` (plain text — no ANSI / styling).

    **v0.1 limitation:** selection is functional (text is captured
    correctly) but has no visual highlight rendering. Visual selection
    highlight is deferred to v0.2.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._selection: tuple[int, int, int, int] | None = None
        self._selecting = False

    # ------------------------------------------------------------- handlers

    def _handle_mouse_down(self, line: int, col: int) -> None:
        self._selection = (line, col, line, col)
        self._selecting = True

    def _handle_mouse_drag(self, line: int, col: int) -> None:
        if not self._selecting or self._selection is None:
            return
        sl, sc, _, _ = self._selection
        self._selection = (sl, sc, line, col)

    def _handle_mouse_up(self, line: int, col: int) -> None:
        if self._selecting and self._selection is not None:
            sl, sc, _, _ = self._selection
            self._selection = (sl, sc, line, col)
        self._selecting = False

    async def on_mouse_down(self, event: MouseDown) -> None:
        self._handle_mouse_down(int(self.scroll_y) + event.y, event.x)

    async def on_mouse_move(self, event: MouseMove) -> None:
        # Only treat as a drag while a button is held. event.button is 0
        # for plain hover/move events.
        if event.button != 0:
            self._handle_mouse_drag(int(self.scroll_y) + event.y, event.x)

    async def on_mouse_up(self, event: MouseUp) -> None:
        self._handle_mouse_up(int(self.scroll_y) + event.y, event.x)

    # --------------------------------------------------------------- public

    @property
    def selection_text(self) -> str:
        """Plain text of the current selection, or ``""`` if none."""
        if self._selection is None:
            return ""
        sl, sc, el, ec = self._selection
        # Normalise forward.
        if (sl, sc) > (el, ec):
            sl, sc, el, ec = el, ec, sl, sc

        if sl == el:
            return self._line_text(sl)[sc:ec]

        first = self._line_text(sl)[sc:]
        middle = [self._line_text(i) for i in range(sl + 1, el)]
        last = self._line_text(el)[:ec]
        return "\n".join([first, *middle, last])

    def clear_selection(self) -> None:
        self._selection = None
        self._selecting = False

    # -------------------------------------------------------------- helpers

    def _line_text(self, idx: int) -> str:
        if idx < 0 or idx >= len(self.lines):
            return ""
        return self.lines[idx].text
