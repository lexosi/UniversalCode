from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Literal


class TerminalPort(ABC):
    """Interface for an embedded interactive terminal (PowerShell or CMD)."""

    @abstractmethod
    async def start(self, shell_type: Literal["powershell", "cmd"], cwd: str) -> None:
        """Spawn the shell process and allocate a pty."""
        ...

    @abstractmethod
    async def stop(self) -> None:
        """Gracefully shut down the pty and the shell process."""
        ...

    @abstractmethod
    async def write(self, data: bytes) -> None:
        """Write bytes to the pty's stdin."""
        ...

    @abstractmethod
    async def read(self, size: int) -> bytes:
        """Read up to *size* bytes from the pty's stdout."""
        ...

    @abstractmethod
    async def set_winsize(self, rows: int, cols: int) -> None:
        """Resize the underlying pty."""
        ...
