from __future__ import annotations

from pathlib import Path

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
        """Apply a unified diff to *original_text* using a thin custom parser."""
        diff_lines = unified_diff.splitlines(keepends=False)
        original_lines = original_text.splitlines(keepends=False)
        had_eol = original_text.endswith("\n")
        new_lines: list[str] = []

        orig_idx = 0
        total_orig = len(original_lines)

        i = 0
        diff_len = len(diff_lines)

        # Skip header lines (--- and +++)
        while i < diff_len and (diff_lines[i].startswith("---") or diff_lines[i].startswith("+++")):
            i += 1

        while i < diff_len:
            line = diff_lines[i]
            if line.startswith("@@"):
                # Parse "@@ -start,len +start,len @@"
                parts = line.split(" ")
                # parts[0] = '@@', parts[1] = '-start,len', parts[2] = '+start,len', parts[3] = '@@'
                left_field = parts[1]  # e.g., '-1,2'
                left_field = left_field[1:]
                if "," in left_field:
                    start = int(left_field.split(",")[0])
                else:
                    start = int(left_field)

                # Copy lines before the hunk
                while orig_idx < start - 1:
                    if orig_idx < total_orig:
                        new_lines.append(original_lines[orig_idx])
                        orig_idx += 1
                    else:
                        raise ValueError("Original text too short before hunk")

                i += 1
                # Process hunk lines until the next @@ or end of diff
                while i < diff_len:
                    h_line = diff_lines[i]
                    if h_line.startswith("@@"):
                        break
                    if h_line.startswith(" "):
                        ctx = h_line[1:]
                        if orig_idx >= total_orig or original_lines[orig_idx] != ctx:
                            raise ValueError(f"Context mismatch at line {orig_idx+1}")
                        new_lines.append(original_lines[orig_idx])
                        orig_idx += 1
                    elif h_line.startswith("-"):
                        rm = h_line[1:]
                        if orig_idx >= total_orig or original_lines[orig_idx] != rm:
                            raise ValueError(f"Remove mismatch at line {orig_idx+1}")
                        orig_idx += 1
                    elif h_line.startswith("+"):
                        new_lines.append(h_line[1:])
                    # Ignore other lines (e.g. "\ No newline...")
                    i += 1
            else:
                i += 1

        # Append remaining original lines after last hunk
        while orig_idx < total_orig:
            new_lines.append(original_lines[orig_idx])
            orig_idx += 1

        result = "\n".join(new_lines)
        if new_lines:
            result += "\n"
        return result
