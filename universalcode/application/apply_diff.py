from __future__ import annotations

from universalcode.ports.filesystem_port import FileSystemPort


class ApplyDiffUseCase:
    """Receive a unified diff string and forward it to the filesystem adapter."""

    def __init__(self, filesystem: FileSystemPort) -> None:
        self._filesystem = filesystem

    async def execute(self, *, path: str, unified_diff: str) -> None:
        """Apply the provided unified diff to the file at *path*."""
        await self._filesystem.apply_diff(path, unified_diff)
