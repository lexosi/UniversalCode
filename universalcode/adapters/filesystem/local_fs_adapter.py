from __future__ import annotations

from pathlib import Path

from universalcode.application.apply_diff import compute_patched_text
from universalcode.domain.file_tree import FileNode
from universalcode.ports.filesystem_port import FileSystemPort


class LocalFileSystemAdapter(FileSystemPort):
    """Real filesystem adapter restricted to a configurable CWD.

    All paths are canonicalised via `pathlib.Path.resolve(strict=False)`.
    Access outside the project root raises `PermissionError`, including
    symlinks that resolve to a location outside the root.
    """

    def __init__(self, cwd: str) -> None:
        self._cwd = Path(cwd).resolve(strict=False)

    # ------------------------------------------------------------------ FileSystemPort

    async def read_file(self, path: str) -> str:
        target = self._resolve(path)
        if not target.exists():
            raise FileNotFoundError(target)
        return target.read_text(encoding="utf-8")

    async def apply_diff(self, path: str, unified_diff: str) -> None:
        target = self._resolve(path)
        original = target.read_text(encoding="utf-8") if target.exists() else ""
        new_text = self._apply_unified_diff(original, unified_diff)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(new_text, encoding="utf-8")

    async def list_directory(self, path: str) -> list[FileNode]:
        self._resolve(path)  # permission check
        root = self._cwd / path
        return self._walk(root)

    # ------------------------------------------------------------------ helpers

    def _resolve(self, relative_path: str) -> Path:
        candidate = (self._cwd / relative_path).resolve(strict=False)
        if not candidate.is_relative_to(self._cwd):
            raise PermissionError(
                f"Access outside project root: {relative_path} -> {candidate}"
            )
        return candidate

    def _walk(self, dir_path: Path) -> list[FileNode]:
        nodes: list[FileNode] = []
        try:
            entries = sorted(dir_path.iterdir(), key=lambda p: p.name)
        except PermissionError:
            return []

        for entry in entries:
            try:
                rel = str(entry.relative_to(self._cwd))
            except ValueError:
                continue  # shouldn't happen after _resolve, but be safe
            if entry.is_dir():
                children = self._walk(entry)
                nodes.append(FileNode(name=entry.name, relative_path=rel, is_dir=True, children=children))
            else:
                nodes.append(FileNode(name=entry.name, relative_path=rel, is_dir=False))
        return nodes

    @staticmethod
    def _apply_unified_diff(original_text: str, unified_diff: str) -> str:
        return compute_patched_text(original_text, unified_diff)
