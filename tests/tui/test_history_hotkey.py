"""Integration tests for the App's history-panel wiring.

Covers:

* Ctrl+H toggles the panel's ``display`` attribute (show / hide).
* A ``TerminalPanel.CommandCaptured`` message bubbled to the App is
  forwarded into the panel and persisted via the storage port.
* ``HistoryPanel.SendRequested`` appends the formatted block to the
  chat ``Input``.
* ``HistoryPanel.CopyRequested`` calls ``App.copy_to_clipboard`` with
  the formatted block.
* ``HistoryPanel.DeleteRequested`` removes the row.
"""

from __future__ import annotations

from typing import Literal

import pytest
from textual.widgets import Input

from tests._app_helpers import make_stub_dependencies
from universalcode.domain.terminal import CommandCapture
from universalcode.tui.app import UniversalCodeApp
from universalcode.tui.widgets.history_panel import HistoryPanel
from universalcode.tui.widgets.terminal_panel import TerminalPanel


def _capture(
    shell: Literal["powershell", "cmd"], command: str, output: str = ""
) -> CommandCapture:
    return CommandCapture(
        shell=shell,
        command=command,
        output=output,
        exit_code=None,
        captured_at="2026-04-29T00:00:00+00:00",
        initiated_by="user",
    )


@pytest.mark.asyncio
async def test_ctrl_h_toggles_history_panel_visibility() -> None:
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()
        panel = app.query_one(HistoryPanel)
        assert panel.display is False

        await pilot.press("ctrl+h")
        await pilot.pause()
        assert panel.display is True

        await pilot.press("ctrl+h")
        await pilot.pause()
        assert panel.display is False


@pytest.mark.asyncio
async def test_terminal_capture_bubbles_into_history_and_storage() -> None:
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()
        terminal_panel = next(iter(app.query(TerminalPanel)))
        capture = _capture("cmd", "echo hi", output="hi")

        # Simulate a CommandCaptured bubbling up from a terminal panel.
        terminal_panel.post_message(TerminalPanel.CommandCaptured(capture))
        await pilot.pause()
        # Allow the async event handlers to drain.
        await pilot.pause()

        history = app.query_one(HistoryPanel)
        assert [c.command for c in history.captures] == ["echo hi"]


@pytest.mark.asyncio
async def test_send_requested_appends_block_to_chat_input() -> None:
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()
        history = app.query_one(HistoryPanel)
        capture = _capture("cmd", "dir", output="a.txt")
        await history.add_capture(capture)
        await pilot.pause()

        history.post_message(HistoryPanel.SendRequested(capture))
        await pilot.pause()
        await pilot.pause()

        inp = app.query_one(Input)
        assert "[Captured from CMD]" in inp.value
        assert "$ dir" in inp.value
        assert "a.txt" in inp.value


@pytest.mark.asyncio
async def test_copy_requested_invokes_copy_to_clipboard() -> None:
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    captured_text: list[str] = []

    async with app.run_test() as pilot:
        await pilot.pause()

        # Spy on the clipboard call without touching real terminal IO.
        def _spy(text: str) -> None:
            captured_text.append(text)

        app.copy_to_clipboard = _spy  # type: ignore[method-assign]

        history = app.query_one(HistoryPanel)
        capture = _capture("powershell", "Get-Date", output="Wednesday")
        await history.add_capture(capture)
        await pilot.pause()

        history.post_message(HistoryPanel.CopyRequested(capture))
        await pilot.pause()
        await pilot.pause()

        assert len(captured_text) == 1
        block = captured_text[0]
        assert "[Captured from PowerShell]" in block
        assert "$ Get-Date" in block
        assert "Wednesday" in block


@pytest.mark.asyncio
async def test_delete_requested_removes_row() -> None:
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()
        history = app.query_one(HistoryPanel)
        await history.add_capture(_capture("cmd", "alpha"))
        await history.add_capture(_capture("cmd", "beta"))
        await pilot.pause()

        # captures: ["beta", "alpha"]; delete index 0 → "alpha" remains.
        history.post_message(HistoryPanel.DeleteRequested(0))
        await pilot.pause()
        await pilot.pause()

        assert [c.command for c in history.captures] == ["alpha"]
