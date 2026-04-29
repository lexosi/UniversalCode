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
        self.attached_paths: list[str] = []

    def compose(self) -> ComposeResult:
        yield FileTreePanel(self._fs)

    def on_file_tree_panel_attachment_requested(
        self, message: FileTreePanel.AttachmentRequested
    ) -> None:
        self.attached_paths.append(message.path)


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
        names = {child.label.plain for child in root.children}
        assert names == {"readme.md", "src"}


@pytest.mark.asyncio
async def test_attach_emits_message_for_file_node() -> None:
    """When 'a' is pressed while a file node is selected, AttachmentRequested is posted."""
    fs = _MockFileSystem()
    app = _TestApp(fs)

    async with app.run_test() as pilot:
        tree = app.query_one(Tree)
        await pilot.pause()

        # Focus the tree panel and select the first file node ("readme.md")
        panel = app.query_one(FileTreePanel)
        panel.focus()
        # Navigate to the first child node
        await pilot.press("down")

        # Press "a" to attach
        await pilot.press("a")

        # Wait for the message handler to process
        await pilot.pause()

        assert len(app.attached_paths) == 1
        assert app.attached_paths[0] == "readme.md"
