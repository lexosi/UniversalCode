from __future__ import annotations

from pathlib import Path

from unidiff import PatchSet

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
        patch = PatchSet.from_string(unified_diff)
        if not patch:
            return original_text

        # For v0.1 we assume a single file patch; for safety iterate over set
        patched_file = patch[0]

        original_lines = original_text.splitlines()
        had_eol = original_text.endswith("\n")
        new_lines: list[str] = []
        pos = 0
        total = len(original_lines)

        for hunk in patched_file.hunks:
            start = hunk.source_start  # 0 for additions before any line
            # emit lines before this hunk
            while pos < start - 1:   # start is 1‑based
                new_lines.append(original_lines[pos])
                pos += 1

            for line in hunk:
                if line.is_context:
                    if pos >= total or original_lines[pos] != line.value:
                        raise ValueError(f"Context mismatch at line {pos+1}")
                    new_lines.append(original_lines[pos])
                    pos += 1
                elif line.is_removed:
                    if pos >= total or original_lines[pos] != line.value:
                        raise ValueError(f"Remove mismatch at line {pos+1}")
                    pos += 1
                elif line.is_added:
                    new_lines.append(line.value)
                # else: skip other types (no‑newline markers, etc.)

        # emit remaining original lines
        while pos < total:
            new_lines.append(original_lines[pos])
            pos += 1

        result = "\n".join(new_lines)
        if had_eol:
            result += "\n"
        return result
