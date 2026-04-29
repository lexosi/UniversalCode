from __future__ import annotations

from abc import ABC, abstractmethod

from universalcode.domain.file_tree import FileNode


class FileSystemPort(ABC):
    """Interface for filesystem access restricted to the project root."""

    @abstractmethod
    async def read_file(self, path: str) -> str:
        """Read the contents of a text file identified by a relative path."""
        ...

    @abstractmethod
    async def apply_diff(self, path: str, unified_diff: str) -> None:
        """Apply the supplied unified diff to a file."""
        ...

    @abstractmethod
    async def list_directory(self, path: str) -> list[FileNode]:
        """Recursively list the contents of a directory."""
        ...
