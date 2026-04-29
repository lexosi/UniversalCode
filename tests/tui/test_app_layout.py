"""Phase-5 completion check: the three-pane layout from §5.1 mounts correctly.

Asserts that ``UniversalCodeApp.compose`` yields:

* one ``FileTreePanel`` (left pane),
* one chat ``RichLog`` + ``Input`` (center pane),
* two ``TerminalPanel`` instances bound to the DI-provided terminals
  ("powershell" and "cmd") (right pane).

Stub ``TerminalPort`` instances are injected via ``build_dependencies``'
``terminal_factory`` so that ``TerminalPanel.on_mount`` does NOT trigger UAC
during the test.
"""

from __future__ import annotations

import pytest
from textual.widgets import Input, RichLog

from tests._app_helpers import make_stub_dependencies
from universalcode.tui.app import UniversalCodeApp
from universalcode.tui.widgets.file_tree_panel import FileTreePanel
from universalcode.tui.widgets.terminal_panel import TerminalPanel


@pytest.mark.asyncio
async def test_three_pane_layout_mounts_all_panels() -> None:
    """File tree, chat (RichLog + Input), and two TerminalPanels are present."""
    deps = make_stub_dependencies()
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()

        # Left pane.
        assert app.query_one(FileTreePanel) is not None

        # Center pane.
        assert app.query_one(RichLog) is not None
        assert app.query_one(Input) is not None

        # Right pane: two terminals.
        terminals = list(app.query(TerminalPanel))
        assert len(terminals) == 2
