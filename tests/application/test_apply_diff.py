from __future__ import annotations

import pytest

from universalcode.application.apply_diff import ApplyDiffUseCase
from universalcode.domain.file_tree import FileNode
from universalcode.ports.filesystem_port import FileSystemPort


class _RecordingFilesystem(FileSystemPort):
    """Stub that records the arguments of apply_diff."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def read_file(self, path: str) -> str:
        return ""

    async def apply_diff(self, path: str, unified_diff: str) -> None:
        self.calls.append((path, unified_diff))

    async def list_directory(self, path: str) -> list[FileNode]:
        return []


@pytest.mark.asyncio
async def test_apply_diff_forwards_arguments() -> None:
    fs = _RecordingFilesystem()
    use_case = ApplyDiffUseCase(fs)

    diff = "\n".join((
        "--- test.txt",
        "+++ test.txt",
        "@@ -1 +1 @@",
        "-old",
        "+new",
    ))

    await use_case.execute(path="test.txt", unified_diff=diff)

    assert len(fs.calls) == 1
    assert fs.calls[0] == ("test.txt", diff)
