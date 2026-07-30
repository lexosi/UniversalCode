from __future__ import annotations

from typing import ClassVar, Self

from textual.app import ComposeResult
from textual.binding import BindingType
from textual.containers import Vertical
from textual.message import Message
from textual.widgets import Static, Tree
from textual.widgets.tree import TreeNode

from universalcode.ports.filesystem_port import FileSystemPort


class FileTreePanel(Vertical):
    """File tree widget with “attach to next message” via keybinding ``a``."""

    BINDINGS: ClassVar[list[BindingType]] = [
        ("a", "attach_file", "Attach"),
    ]

    class AttachmentRequested(Message):
        """Fired when the user requests attaching a file."""

        def __init__(self, path: str) -> None:
            self.path = path
            super().__init__()

    def __init__(self, filesystem: FileSystemPort) -> None:
        super().__init__()
        self._fs = filesystem

    def focus(self, scroll_visible: bool = True) -> Self:
        """Delegate focus to the inner Tree so key navigation works."""
        self.query_one(Tree).focus(scroll_visible)
        return self

    def compose(self) -> ComposeResult:
        yield Static("[bold]Files[/]", classes="pane-title")
        yield Tree("Project")

    async def on_mount(self) -> None:
        tree = self.query_one(Tree)
        await self._populate_full(tree, tree.root)
        tree.root.expand()

    async def _populate_full(
        self, tree: Tree[str], parent: TreeNode[str]
    ) -> None:
        path: str = str(parent.data) if parent.data is not None else "."
        try:
            nodes = await self._fs.list_directory(path)
        except Exception:
            return

        for child_node in nodes:
            child = parent.add(
                child_node.name,
                data=child_node.relative_path,
                allow_expand=True,
            )
            if child_node.is_dir:
                await self._populate_full(tree, child)

    def action_attach_file(self) -> None:
        tree = self.query_one(Tree)
        node = tree.cursor_node
        if node is not None and node.data is not None:
            self.post_message(self.AttachmentRequested(str(node.data)))
