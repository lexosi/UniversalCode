"""Tests for the ``?`` help modal and footer-binding declarations."""

from __future__ import annotations

import pytest
from textual.app import App, ComposeResult
from textual.widgets import DataTable

from tests._app_helpers import make_stub_dependencies
from universalcode.tui.app import UniversalCodeApp
from universalcode.tui.screens.help_modal import HelpModal


@pytest.mark.asyncio
async def test_question_mark_pushes_help_modal() -> None:
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()
        # Take the focus off the chat Input so '?' isn't consumed as text.
        first_terminal = next(iter(app.query("TerminalPanel")))
        first_terminal.focus()
        await pilot.pause()

        await pilot.press("?")
        await pilot.pause()

        assert isinstance(app.screen, HelpModal)


@pytest.mark.asyncio
async def test_help_modal_dismisses_on_escape() -> None:
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()
        first_terminal = next(iter(app.query("TerminalPanel")))
        first_terminal.focus()
        await pilot.pause()

        await pilot.press("?")
        await pilot.pause()
        assert isinstance(app.screen, HelpModal)

        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, HelpModal)


@pytest.mark.asyncio
async def test_app_declares_all_polish_bindings() -> None:
    """The footer reads from BINDINGS — verify each polish-step binding is present."""
    from textual.binding import Binding

    expected = {
        "escape",
        "ctrl+q",
        "ctrl+shift+l",
        "ctrl+shift+s",
        "ctrl+h",
        "?",
    }
    keys: set[str] = set()
    for b in UniversalCodeApp.BINDINGS:
        if isinstance(b, Binding):
            keys.add(b.key)
        else:
            keys.add(b[0])
    assert expected <= keys, f"Missing bindings: {expected - keys}"


@pytest.mark.asyncio
async def test_question_mark_typed_into_chat_input_does_not_open_help() -> None:
    """check_action must let `?` fall through to text input when Input has focus."""
    from textual.widgets import Input

    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()
        inp = app.query_one(Input)
        inp.focus()
        await pilot.pause()

        await pilot.press("?")
        await pilot.pause()

        assert not isinstance(app.screen, HelpModal)
        assert "?" in inp.value


@pytest.mark.asyncio
async def test_header_status_includes_model_and_cwd() -> None:
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    # Title and sub-title are set in __init__; no need to mount.
    assert app.title == "UniversalCode"
    assert "cwd:" in app.sub_title
    # Header reflects the WIRED llm adapter, not config. make_stub_dependencies
    # injects StubLLMPort (no MODEL) → header shows "offline". This guards the
    # CRITICAL fix: the header must never claim a model the port isn't running.
    assert "offline" in app.sub_title


@pytest.mark.asyncio
async def test_help_modal_closes_on_enter_key() -> None:
    """Pressing Enter while a row is focused dismisses the help modal."""

    class _EnterApp(App[None]):
        def compose(self) -> ComposeResult:
            yield from ()

        async def on_mount(self) -> None:
            self.push_screen(HelpModal())

    app = _EnterApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.screen, HelpModal)
        await pilot.press("enter")
        await pilot.pause()
        assert not isinstance(app.screen, HelpModal)


@pytest.mark.asyncio
async def test_help_modal_closes_on_escape_with_table_focused() -> None:
    """Pressing Escape while the DataTable is focused dismisses the modal."""

    class _EscapeApp(App[None]):
        def compose(self) -> ComposeResult:
            yield from ()

        async def on_mount(self) -> None:
            self.push_screen(HelpModal())

    app = _EscapeApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.screen, HelpModal)
        await pilot.pause()
        table = app.screen.query_one(DataTable)
        table.focus()
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, HelpModal)


@pytest.mark.asyncio
async def test_help_modal_cursor_type_is_row() -> None:
    """After mount the DataTable must have cursor_type='row'."""

    class _TypeApp(App[None]):
        def compose(self) -> ComposeResult:
            yield from ()

        async def on_mount(self) -> None:
            self.push_screen(HelpModal())

    app = _TypeApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.screen, HelpModal)
        await pilot.pause()
        table = app.screen.query_one(DataTable)
        assert table.cursor_type == "row"
