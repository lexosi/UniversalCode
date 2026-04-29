from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("winpty")

from textual.app import App, ComposeResult
from textual.widgets import RichLog

from universalcode.adapters.terminal.conpty_adapter import ConPTYAdapter
from universalcode.tui.widgets.terminal_panel import TerminalPanel


class _TermApp(App[None]):
    def compose(self) -> ComposeResult:
        yield TerminalPanel(terminal=ConPTYAdapter(), shell="cmd", cwd=".")


@pytest.mark.asyncio
async def test_terminal_output() -> None:
    """Start a cmd terminal, type echo hello, and verify the output appears."""
    app = _TermApp()
    async with app.run_test() as pilot:
        panel = app.query_one(TerminalPanel)
        panel.focus()

        # give the shell time to start and show its prompt
        await asyncio.sleep(1)

        for ch in "echo hello":
            await pilot.press(ch)
        await pilot.press("enter")

        # let the command execute and output to propagate
        await asyncio.sleep(2)

        log = app.query_one(RichLog)
        lines = [str(ll) for ll in log.lines]
        output = " ".join(lines)

        assert "hello" in output.lower()
