from __future__ import annotations

from universalcode.ports.filesystem_port import FileSystemPort


def compute_patched_text(original_text: str, unified_diff: str) -> str:
    """Return the text that results from applying *unified_diff* to *original_text*."""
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


class ApplyDiffUseCase:
    """Receive a unified diff string and forward it to the filesystem adapter."""

    def __init__(self, filesystem: FileSystemPort) -> None:
        self._filesystem = filesystem

    async def execute(self, *, path: str, unified_diff: str) -> None:
        """Apply the provided unified diff to the file at *path*."""
        await self._filesystem.apply_diff(path, unified_diff)
