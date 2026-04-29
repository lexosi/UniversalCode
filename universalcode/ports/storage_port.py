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
