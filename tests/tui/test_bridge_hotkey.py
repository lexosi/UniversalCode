"""Integration tests for Ctrl+Shift+L (bridge mode A) inside UniversalCodeApp.

Asserts:
* When a TerminalPanel has focus and ``last_capture`` is populated, pressing
  Ctrl+Shift+L appends the formatted block to the chat ``Input``.
* When no capture exists, the hotkey is a no-op (the chat input stays empty).
* When a capture exists for the focused panel and the chat input already
  has content, the block is appended (preceded by a newline), not replaced.
"""

from __future__ import annotations

import pytest
from textual.widgets import Input

from tests._app_helpers import make_stub_dependencies
from universalcode.domain.terminal import CommandCapture
from universalcode.tui.app import UniversalCodeApp
from universalcode.tui.widgets.terminal_panel import TerminalPanel


def _fake_capture(shell: str, command: str, output: str) -> CommandCapture:
    return CommandCapture(
        shell=shell,  # type: ignore[arg-type]
        command=command,
        output=output,
        exit_code=None,
        captured_at="2026-04-29T00:00:00+00:00",
        initiated_by="user",
    )


@pytest.mark.asyncio
async def test_ctrl_shift_l_pulls_capture_into_chat_input() -> None:
    """Hotkey copies the formatted block from the focused panel to Input.value."""
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()

        panel = next(
            p for p in app.query(TerminalPanel) if p.shell == "powershell"
        )
        panel._last_capture = _fake_capture("powershell", "Get-Date", "Wednesday")
        panel.focus()
        await pilot.pause()

        await pilot.press("ctrl+shift+l")
        await pilot.pause()

        inp = app.query_one(Input)
        assert "[Captured from PowerShell]" in inp.value
        assert "$ Get-Date" in inp.value
        assert "Wednesday" in inp.value


@pytest.mark.asyncio
async def test_ctrl_shift_l_noop_when_no_capture() -> None:
    """No capture on focused panel → hotkey leaves chat input empty."""
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()
        panel = next(iter(app.query(TerminalPanel)))
        panel.focus()
        await pilot.pause()

        await pilot.press("ctrl+shift+l")
        await pilot.pause()

        inp = app.query_one(Input)
        assert inp.value == ""


@pytest.mark.asyncio
async def test_ctrl_shift_l_appends_when_input_already_has_content() -> None:
    """Existing input text is preserved; the block is appended after a newline."""
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()

        inp = app.query_one(Input)
        inp.value = "Please review:"

        panel = next(p for p in app.query(TerminalPanel) if p.shell == "cmd")
        panel._last_capture = _fake_capture("cmd", "dir", "a.txt\nb.txt")
        panel.focus()
        await pilot.pause()

        await pilot.press("ctrl+shift+l")
        await pilot.pause()

        assert inp.value.startswith("Please review:\n[Captured from CMD]")
        assert inp.value.endswith("a.txt\nb.txt")
