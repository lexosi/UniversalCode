from __future__ import annotations

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Tree

from universalcode.tui.widgets.file_tree_panel import FileTreePanel
from universalcode.domain.file_tree import FileNode
from universalcode.ports.filesystem_port import FileSystemPort


class _MockFileSystem(FileSystemPort):
    """Returns a small project tree for testing."""

    def __init__(self) -> None:
        self._tree: dict[str, list[FileNode]] = {
            ".": [
                FileNode(name="readme.md", relative_path="readme.md", is_dir=False),
                FileNode(name="src", relative_path="src", is_dir=True),
            ],
            "src": [
                FileNode(name="main.py", relative_path="src/main.py", is_dir=False),
            ],
        }

    async def read_file(self, path: str) -> str:
        return ""

    async def apply_diff(self, path: str, unified_diff: str) -> None:
        pass

    async def list_directory(self, path: str) -> list[FileNode]:
        return self._tree.get(path, [])


class _TestApp(App[None]):
    def __init__(self, fs: FileSystemPort) -> None:
        super().__init__()
        self._fs = fs

    def compose(self) -> ComposeResult:
        yield FileTreePanel(self._fs)


@pytest.mark.asyncio
async def test_tree_populates_root_children() -> None:
    """After mount the Tree widget has the expected root children."""
    fs = _MockFileSystem()
    app = _TestApp(fs)

    async with app.run_test() as pilot:
        tree = app.query_one(Tree)
        root = tree.root

        # Wait for tree to be populated (recursive calls)
        await pilot.pause()

        # Root should have two direct children: readme.md and src
        assert root.children is not None
        names = {child.label for child in root.children}
        assert names == {"readme.md", "src"}


@pytest.mark.asyncio
async def test_attach_emits_message_for_file_node() -> None:
    """When 'a' is pressed while a file node is selected, AttachmentRequested is posted."""
    fs = _MockFileSystem()
    app = _TestApp(fs)

    async with app.run_test() as pilot:
        tree = app.query_one(Tree)
        await pilot.pause()

        # Focus the tree and select the first file node (“readme.md”)
        tree.focus()
        # Cursor line set to first child
        tree.highlight_line = 0  # Actually need to set cursor_line maybe
        # Instead let's navigate with up/down
        # Simpler: directly invoke the action after manually moving cursor?
        # We'll navigate down to the file node
        # root children index: readme.md (index 0), src (index 1)
        # Starting cursor at root? The cursor_line initially is at root (0)
        # Pressing down once will move to readme.md
        await pilot.press("down")
        messages: list[FileTreePanel.AttachmentRequested] = []

        with app.collect_messages(FileTreePanel.AttachmentRequested) as catcher:
            await pilot.press("a")
            messages = catcher.results

        assert len(messages) == 1
        assert messages[0].path == "readme.md"
