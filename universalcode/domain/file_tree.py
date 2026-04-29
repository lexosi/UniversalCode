from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FileNode:
    name: str
    relative_path: str
    is_dir: bool
    children: list[FileNode] = field(default_factory=list)
