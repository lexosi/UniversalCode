from __future__ import annotations

import asyncio

import pytest
from textual.app import App, ComposeResult

from universalcode.tui.widgets.confirmation_modal import ConfirmationModal


class _ModalHostApp(App[None]):
    def __init__(self, shell: str, command: str, is_dangerous: bool) -> None:
        super().__init__()
        self._shell = shell
        self._command = command
        self._is_dangerous = is_dangerous
        self.modal: ConfirmationModal | None = None

    def compose(self) -> ComposeResult:
        yield from ()

    async def on_mount(self) -> None:
        self.modal = ConfirmationModal(
            shell=self._shell,
            command=self._command,
            is_dangerous=self._is_dangerous,
        )
        self.push_screen(self.modal)


async def _await_decision(modal: ConfirmationModal | None) -> bool:
    assert modal is not None
    return await asyncio.wait_for(modal.decision_future, timeout=2.0)


@pytest.mark.asyncio
async def test_normal_mode_a_keypress_allows() -> None:
    app = _ModalHostApp("cmd", "dir", is_dangerous=False)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("a")
        await pilot.pause()
        accepted = await _await_decision(app.modal)
    assert accepted is True


@pytest.mark.asyncio
async def test_normal_mode_r_keypress_rejects() -> None:
    app = _ModalHostApp("cmd", "dir", is_dangerous=False)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        accepted = await _await_decision(app.modal)
    assert accepted is False


@pytest.mark.asyncio
async def test_normal_mode_escape_rejects() -> None:
    app = _ModalHostApp("powershell", "Get-ChildItem", is_dangerous=False)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        accepted = await _await_decision(app.modal)
    assert accepted is False


@pytest.mark.asyncio
async def test_dangerous_mode_typed_yes_allows() -> None:
    app = _ModalHostApp("powershell", "Remove-Item -Recurse C:\\foo", is_dangerous=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        # The input is auto-focused on mount; type the literal.
        await pilot.press("y", "e", "s", "enter")
        await pilot.pause()
        accepted = await _await_decision(app.modal)
    assert accepted is True


@pytest.mark.asyncio
async def test_dangerous_mode_a_keypress_does_not_allow() -> None:
    """In dangerous mode the `A` keybinding must not bypass the type-confirm gate."""
    app = _ModalHostApp("powershell", "Remove-Item -Recurse C:\\foo", is_dangerous=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("a")  # would allow in normal mode; must NOT in dangerous
        await pilot.pause()
        assert app.modal is not None
        assert not app.modal.decision_future.done()
        # Now reject via Esc to clean up.
        await pilot.press("escape")
        await pilot.pause()
        accepted = await _await_decision(app.modal)
    assert accepted is False


@pytest.mark.asyncio
async def test_dangerous_mode_wrong_text_does_not_decide() -> None:
    app = _ModalHostApp("cmd", "format C:", is_dangerous=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("n", "o", "enter")
        await pilot.pause()
        assert app.modal is not None
        assert not app.modal.decision_future.done()
        await pilot.press("escape")
        await pilot.pause()
        accepted = await _await_decision(app.modal)
    assert accepted is False


@pytest.mark.asyncio
async def test_dangerous_mode_escape_rejects() -> None:
    app = _ModalHostApp("cmd", "shutdown /s /t 0", is_dangerous=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        accepted = await _await_decision(app.modal)
    assert accepted is False
