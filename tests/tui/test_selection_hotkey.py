"""Integration tests for Ctrl+Shift+S (bridge mode B) inside UniversalCodeApp."""

from __future__ import annotations

import pytest
from textual.widgets import Input

from tests._app_helpers import make_stub_dependencies
from universalcode.tui.app import UniversalCodeApp
from universalcode.tui.widgets.terminal_panel import TerminalPanel


@pytest.mark.asyncio
async def test_ctrl_shift_s_pushes_selection_to_chat_input() -> None:
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()

        panel = next(
            p for p in app.query(TerminalPanel) if p.shell == "powershell"
        )
        # Inject some output and make a selection on the panel's log.
        panel._log.write("PS C:\\> Get-Date")
        panel._log.write("Wednesday, April 29, 2026")
        panel._log._handle_mouse_down(1, 0)
        panel._log._handle_mouse_up(1, 9)

        panel.focus()
        await pilot.pause()

        await pilot.press("ctrl+shift+s")
        await pilot.pause()

        inp = app.query_one(Input)
        assert inp.value == "Wednesday"


@pytest.mark.asyncio
async def test_ctrl_shift_s_noop_when_no_selection() -> None:
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()
        panel = next(iter(app.query(TerminalPanel)))
        panel.focus()
        await pilot.pause()

        await pilot.press("ctrl+shift+s")
        await pilot.pause()

        inp = app.query_one(Input)
        assert inp.value == ""


@pytest.mark.asyncio
async def test_ctrl_shift_s_appends_when_input_already_has_content() -> None:
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()

        inp = app.query_one(Input)
        inp.value = "Look at this:"

        panel = next(p for p in app.query(TerminalPanel) if p.shell == "cmd")
        panel._log.write("file_a.txt")
        panel._log._handle_mouse_down(0, 0)
        panel._log._handle_mouse_up(0, 10)
        panel.focus()
        await pilot.pause()

        await pilot.press("ctrl+shift+s")
        await pilot.pause()

        assert inp.value == "Look at this:\nfile_a.txt"
