"""Tests for HistoryPanel widget — spec §5.6 mode C.

Asserts add/remove/order semantics in isolation. Integration with the App
(Ctrl+H toggle, send/copy/delete handlers) is covered separately in
``tests/tui/test_history_hotkey.py``.
"""

from __future__ import annotations

from typing import Literal

import pytest
from textual.app import App, ComposeResult

from universalcode.domain.terminal import CommandCapture
from universalcode.tui.widgets.history_panel import HistoryPanel


class _Host(App[None]):
    def __init__(self, panel: HistoryPanel) -> None:
        super().__init__()
        self._panel = panel

    def compose(self) -> ComposeResult:
        # The panel hides itself by default; force display on so children
        # are rendered for the assertion of row count.
        self._panel.display = True
        yield self._panel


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
async def test_starts_hidden_by_default() -> None:
    panel = HistoryPanel()
    assert panel.display is False


@pytest.mark.asyncio
async def test_add_capture_appends_in_reverse_chronological_order() -> None:
    panel = HistoryPanel()
    app = _Host(panel)
    async with app.run_test() as pilot:
        await pilot.pause()
        await panel.add_capture(_capture("cmd", "first"))
        await panel.add_capture(_capture("cmd", "second"))
        await panel.add_capture(_capture("powershell", "third"))
        await pilot.pause()

        commands = [c.command for c in panel.captures]
        assert commands == ["third", "second", "first"]


@pytest.mark.asyncio
async def test_remove_capture_drops_row_at_index() -> None:
    panel = HistoryPanel()
    app = _Host(panel)
    async with app.run_test() as pilot:
        await pilot.pause()
        await panel.add_capture(_capture("cmd", "alpha"))
        await panel.add_capture(_capture("cmd", "beta"))
        await panel.add_capture(_capture("cmd", "gamma"))
        await pilot.pause()

        # captures are reverse-chrono: ["gamma", "beta", "alpha"].
        await panel.remove_capture(1)  # drop "beta"
        await pilot.pause()

        commands = [c.command for c in panel.captures]
        assert commands == ["gamma", "alpha"]


@pytest.mark.asyncio
async def test_remove_out_of_range_index_is_noop() -> None:
    panel = HistoryPanel()
    app = _Host(panel)
    async with app.run_test() as pilot:
        await pilot.pause()
        await panel.add_capture(_capture("cmd", "only"))
        await panel.remove_capture(99)
        await pilot.pause()
        assert [c.command for c in panel.captures] == ["only"]
