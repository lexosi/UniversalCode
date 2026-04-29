"""Tests for SelectableRichLog mouse-driven selection (spec §5.6 mode B).

Drives the selection via the synchronous ``_handle_mouse_*`` helpers rather
than constructing Textual ``MouseDown``/``MouseMove``/``MouseUp`` events
directly — those types are private API and brittle across Textual versions.
The async ``on_mouse_*`` handlers delegate straight to these helpers, so the
behaviour is the same.
"""

from __future__ import annotations

import pytest
from textual.app import App, ComposeResult

from universalcode.tui.widgets.selectable_rich_log import SelectableRichLog


class _Host(App[None]):
    def __init__(self, log: SelectableRichLog) -> None:
        super().__init__()
        self._log = log

    def compose(self) -> ComposeResult:
        yield self._log


@pytest.mark.asyncio
async def test_selection_text_is_empty_when_no_selection_made() -> None:
    log = SelectableRichLog()
    app = _Host(log)
    async with app.run_test() as pilot:
        log.write("hello")
        await pilot.pause()
        assert log.selection_text == ""


@pytest.mark.asyncio
async def test_single_line_selection_returns_substring() -> None:
    log = SelectableRichLog()
    app = _Host(log)
    async with app.run_test() as pilot:
        log.write("echo hello")
        await pilot.pause()

        log._handle_mouse_down(0, 5)
        log._handle_mouse_drag(0, 10)
        log._handle_mouse_up(0, 10)

        # "echo hello"[5:10] == "hello"
        assert log.selection_text == "hello"


@pytest.mark.asyncio
async def test_multi_line_selection_joins_with_newlines() -> None:
    log = SelectableRichLog()
    app = _Host(log)
    async with app.run_test() as pilot:
        log.write("echo hello")
        log.write("hello")
        log.write("C:\\>")
        await pilot.pause()

        # mouse down at line 0 col 5, drag through line 1, up at line 2 col 0.
        log._handle_mouse_down(0, 5)
        log._handle_mouse_drag(1, 5)
        log._handle_mouse_up(2, 0)

        # First line tail "hello", whole middle line "hello", empty last line
        # (col 0). Joined with "\n".
        assert log.selection_text == "hello\nhello\n"


@pytest.mark.asyncio
async def test_selection_normalises_when_dragged_backwards() -> None:
    """Down at (1,5), up at (0,0) — selection should still be ordered forward."""
    log = SelectableRichLog()
    app = _Host(log)
    async with app.run_test() as pilot:
        log.write("first line")
        log.write("second line")
        await pilot.pause()

        log._handle_mouse_down(1, 5)
        log._handle_mouse_drag(0, 0)
        log._handle_mouse_up(0, 0)

        # Forward-normalised: from (0,0) to (1,5) → "first line\nsecon"
        assert log.selection_text == "first line\nsecon"


@pytest.mark.asyncio
async def test_move_without_button_held_does_not_extend_selection() -> None:
    """on_mouse_move with button=0 must not change the stored selection."""
    log = SelectableRichLog()
    app = _Host(log)
    async with app.run_test() as pilot:
        log.write("echo hello")
        await pilot.pause()

        # Mouse down → selection anchored.
        log._handle_mouse_down(0, 0)
        # A drag (button held) extends.
        log._handle_mouse_drag(0, 4)
        log._handle_mouse_up(0, 4)
        assert log.selection_text == "echo"

        # A bare move event after release — same code path as button=0 — must
        # be a no-op via _handle_mouse_drag's selecting-flag guard.
        log._handle_mouse_drag(0, 10)
        assert log.selection_text == "echo"


@pytest.mark.asyncio
async def test_clear_selection_resets_state() -> None:
    log = SelectableRichLog()
    app = _Host(log)
    async with app.run_test() as pilot:
        log.write("echo hello")
        await pilot.pause()
        log._handle_mouse_down(0, 0)
        log._handle_mouse_up(0, 4)
        assert log.selection_text == "echo"
        log.clear_selection()
        assert log.selection_text == ""
