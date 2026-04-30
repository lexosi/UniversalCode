from __future__ import annotations

import asyncio
import time
from unittest.mock import PropertyMock, patch

import pytest
from textual.app import App, ComposeResult
from textual.events import Resize
from textual.geometry import Size

from universalcode.tui.widgets.terminal_panel import TerminalPanel
from universalcode.ports.terminal_port import TerminalPort


class _RecordingTerminal(TerminalPort):
    """Stub TerminalPort that records resize calls."""

    def __init__(self) -> None:
        self.resize_calls: list[tuple[int, int, float]] = []
        self._should_fail = False

    async def start(self, shell_type: str, cwd: str) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def write(self, data: bytes) -> None:
        pass

    async def read(self, size: int) -> bytes:
        return b""

    async def set_winsize(self, rows: int, cols: int) -> None:
        if self._should_fail:
            raise RuntimeError("simulated failure")
        self.resize_calls.append((rows, cols, time.monotonic()))


class _Host(App[None]):
    def __init__(self, panel: TerminalPanel) -> None:
        super().__init__()
        self._panel = panel

    def compose(self) -> ComposeResult:
        yield self._panel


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
        # Simulate rapid resizes by mocking content_size
        sizes = [
            (24, 80),
            (25, 81),
            (26, 82),
            (27, 83),
            (28, 84),
            (29, 85),
            (30, 86),
            (31, 87),
            (32, 88),
            (33, 89),
        ]
        for rows, cols in sizes:
            with patch.object(
                panel,
                "content_size",
                new_callable=PropertyMock,
                return_value=Size(cols, rows),
            ):
                await panel.on_resize(
                    Resize(size=Size(cols, rows), virtual_size=Size(cols, rows))
                )
        # Wait longer than the debounce window
        await asyncio.sleep(0.25)
        assert len(term.resize_calls) == 1, (
            f"Expected 1 call, got {len(term.resize_calls)}"
        )
        assert term.resize_calls[0][0] == sizes[-1][0]
        assert term.resize_calls[0][1] == sizes[-1][1]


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
        with patch.object(
            panel,
            "content_size",
            new_callable=PropertyMock,
            return_value=Size(0, 0),
        ):
            await panel.on_resize(
                Resize(size=Size(0, 0), virtual_size=Size(0, 0))
            )
        await asyncio.sleep(0.25)
        assert len(term.resize_calls) == 0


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
        with patch.object(
            panel,
            "content_size",
            new_callable=PropertyMock,
            return_value=Size(80, 24),
        ):
            await panel.on_resize(
                Resize(size=Size(80, 24), virtual_size=Size(80, 24))
            )
        await asyncio.sleep(0.25)
        assert panel.is_mounted
