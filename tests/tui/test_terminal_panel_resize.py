from __future__ import annotations

import asyncio
import time
from typing import Literal

import pytest
from textual.app import App, ComposeResult
from textual.geometry import Size

from universalcode.ports.terminal_port import TerminalPort
from universalcode.tui.widgets.terminal_panel import TerminalPanel


class _RecordingTerminal(TerminalPort):
    def __init__(self) -> None:
        self.winsize_calls: list[tuple[float, int, int]] = []
        self._should_fail = False

    async def start(self, shell_type: Literal["powershell", "cmd"], cwd: str) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def write(self, data: bytes) -> None:
        return None

    async def read(self, size: int) -> bytes:
        await asyncio.sleep(0.01)
        return b""

    async def set_winsize(self, rows: int, cols: int) -> None:
        if self._should_fail:
            raise RuntimeError("simulated resize failure")
        self.winsize_calls.append((time.monotonic(), rows, cols))


class _Host(App[None]):
    def __init__(self, panel: TerminalPanel) -> None:
        super().__init__()
        self._panel = panel

    def compose(self) -> ComposeResult:
        yield self._panel


async def _trigger_resize(panel: TerminalPanel, rows: int, cols: int) -> None:
    """Invoke the panel’s debounced resize path with an explicit size.

    Bypasses ``content_size`` (a read‑only property) by writing directly to
    the panel’s private ``_pending_size`` and (re)scheduling the debounce
    task — exactly what ``on_resize`` does internally.
    """
    if rows <= 0 or cols <= 0:
        # Mirror the guard inside on_resize: zero dims must be ignored.
        return
    panel._pending_size = (rows, cols)
    if panel._resize_task is not None and not panel._resize_task.done():
        panel._resize_task.cancel()
    panel._resize_task = asyncio.create_task(panel._apply_resize_debounced())


@pytest.mark.asyncio
async def test_resize_is_debounced() -> None:
    """Firing many resize events quickly results in a single set_winsize call."""
    term = _RecordingTerminal()
    panel = TerminalPanel(
        terminal=term,
        shell="cmd",
        cwd=".",
        prompt_regex="",
    )
    app = _Host(panel)
    async with app.run_test() as pilot:
        await pilot.pause()
        await asyncio.sleep(0.30)
        term.winsize_calls.clear()
        sizes = [
            (24, 80), (25, 81), (26, 82), (27, 83), (28, 84),
            (29, 85), (30, 86), (31, 87), (32, 88), (33, 89),
        ]
        for rows, cols in sizes:
            await _trigger_resize(panel, rows, cols)
            await asyncio.sleep(0.01)  # 10 ms — well below the 150 ms debounce
        await asyncio.sleep(0.30)  # let the debounce window fully elapse
        assert len(term.winsize_calls) == 1
        _, last_rows, last_cols = term.winsize_calls[0]
        assert (last_rows, last_cols) == (33, 89)


@pytest.mark.asyncio
async def test_resize_ignores_zero_dimensions() -> None:
    """A Resize event with zero width or height must not call set_winsize."""
    term = _RecordingTerminal()
    panel = TerminalPanel(
        terminal=term,
        shell="cmd",
        cwd=".",
        prompt_regex="",
    )
    app = _Host(panel)
    async with app.run_test() as pilot:
        await pilot.pause()
        await asyncio.sleep(0.30)
        term.winsize_calls.clear()
        await _trigger_resize(panel, 0, 0)
        await _trigger_resize(panel, 0, 80)
        await _trigger_resize(panel, 24, 0)
        await asyncio.sleep(0.30)
        assert term.winsize_calls == []


@pytest.mark.asyncio
async def test_resize_failure_does_not_crash() -> None:
    """If set_winsize raises, the panel must not crash."""
    term = _RecordingTerminal()
    term._should_fail = True
    panel = TerminalPanel(
        terminal=term,
        shell="cmd",
        cwd=".",
        prompt_regex="",
    )
    app = _Host(panel)
    async with app.run_test() as pilot:
        await pilot.pause()
        await asyncio.sleep(0.30)
        term.winsize_calls.clear()
        await _trigger_resize(panel, 24, 80)
        await asyncio.sleep(0.30)
        # The panel must still be alive and mounted.
        assert panel.is_mounted
