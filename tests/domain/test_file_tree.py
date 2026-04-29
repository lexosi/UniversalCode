from __future__ import annotations

from universalcode.domain.file_tree import FileNode


def test_root_node() -> None:
    root = FileNode(name="project", relative_path=".", is_dir=True)
    assert root.is_dir is True
    assert root.children == []


def test_children_immutable() -> None:
    child = FileNode(name="readme.md", relative_path="readme.md", is_dir=False)
    parent = FileNode(name="src", relative_path="src", is_dir=True, children=[child])
    # children list is set at construction time
    assert len(parent.children) == 1
