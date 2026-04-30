# UniversalCode — Ports Reference

## filesystem_port.py

The `FileSystemPort` abstracts filesystem access restricted to the project root, decoupling the application core from the underlying OS. In hexagonal architecture, it acts as a secondary port so that use cases can read files, apply diffs, and list directory contents without knowing about the concrete filesystem adapter (e.g., local, stub).

```python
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
```

## llm_port.py

Defines the contract for streaming responses from an LLM provider. It lets the domain layer request completions, tool-calling, and thinking mode without being tied to a specific vendor (Claude, DeepSeek, etc.), supporting hexagonal separation between core logic and infrastructure adapters.

```python
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from universalcode.domain.chat import Message, StreamEvent
from universalcode.domain.tool import Tool


class LLMPort(ABC):
    """Interface for streaming responses from an LLM provider."""

    @abstractmethod
    def stream(
        self,
        messages: list[Message],
        *,
        tools: list[Tool] | None = None,
        system: str | None = None,
        thinking: bool = False,
        reasoning_effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Yield StreamEvent instances token by token (or tool-call by tool-call)."""
        ...
```

## secrets_port.py

Provides an abstraction over the OS credential store for reading, writing, and deleting secrets. This isolates the application from platform-specific key storage (e.g., Windows Credential Manager) and allows swapping the secret backend for testing or different environments without changing core code.

```python
from __future__ import annotations

from abc import ABC, abstractmethod


class SecretsPort(ABC):
    """Interface for reading and writing secrets via the OS credential store."""

    @abstractmethod
    async def get_secret(self, service: str, username: str) -> str | None:
        ...

    @abstractmethod
    async def set_secret(self, service: str, username: str, value: str) -> None:
        ...

    @abstractmethod
    async def delete_secret(self, service: str, username: str) -> None:
        ...
```

## storage_port.py

Encapsulates persistent storage for sessions, messages, commands, and diffs. It follows the hexagonal principle of depending on interfaces: the domain defines persistence needs, while adapters (e.g., SQLite, in-memory stubs) fulfill the contract. This enables easy swapping of storage implementations and simplifies testing.

```python
from __future__ import annotations

from abc import ABC, abstractmethod

from universalcode.domain.chat import Message, Session
from universalcode.domain.diff import DiffProposal
from universalcode.domain.terminal import CommandCapture


class StoragePort(ABC):
    """Interface for persistent storage of sessions, messages, commands, and diffs."""

    # ---- sessions -----------------------------------------------------------

    @abstractmethod
    async def add_session(self, session: Session) -> None:
        ...

    @abstractmethod
    async def get_session(self, session_id: str) -> Session | None:
        ...

    @abstractmethod
    async def get_latest_session(self) -> Session | None:
        """Return the most recently created session, or None if storage is empty."""
        ...

    @abstractmethod
    async def set_active_session(self, session_id: str) -> None:
        """Make *session_id* the active session for subsequent inserts.

        Implementations that scope inserts by session (the SQLite adapter
        does) MUST honour this. Stub adapters may no-op.
        """
        ...

    # ---- messages -----------------------------------------------------------

    @abstractmethod
    async def add_message(self, message: Message) -> None:
        ...

    @abstractmethod
    async def get_messages(self, session_id: str) -> list[Message]:
        ...

    # ---- commands -----------------------------------------------------------

    @abstractmethod
    async def add_command(self, command: CommandCapture) -> None:
        ...

    @abstractmethod
    async def get_commands(
        self, session_id: str, *, sent_to_chat: bool | None = None
    ) -> list[CommandCapture]:
        ...

    # ---- diffs ---------------------------------------------------------------

    @abstractmethod
    async def add_diff(self, diff: DiffProposal) -> None:
        ...

    @abstractmethod
    async def update_diff_status(self, diff_id: str, *, status: str, resolved_at: str) -> None:
        ...

    @abstractmethod
    async def get_diffs(self, session_id: str) -> list[DiffProposal]:
        ...
```

## terminal_port.py

Specifies the interface for an interactive embedded terminal (PowerShell or CMD) using a pseudo-terminal backend. It shields the application from the details of the underlying pty implementation (e.g., ConPTY, simulation) and adheres to the hexagonal pattern of separating UI concerns from infrastructure adapters.

```python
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
```
