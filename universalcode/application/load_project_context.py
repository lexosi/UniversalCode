"""Use case: load (or create) the active session and return its history.

Called from ``UniversalCodeApp.on_mount``. If the storage has at least one
session, the most recent one is selected and its messages, commands, and
diffs are returned. If storage is empty, a new session is created with the
configured defaults, persisted, and an empty context is returned.

The returned :class:`ProjectContext` is consumed by the App to:
* Re-render messages into the chat log (in chronological order).
* Populate the history panel with captured commands.
* Keep diffs queryable (no dedicated UI in v0.1).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from universalcode.domain.chat import Message, Session
from universalcode.domain.diff import DiffProposal
from universalcode.domain.terminal import CommandCapture
from universalcode.ports.storage_port import StoragePort


@dataclass(frozen=True)
class ProjectContext:
    session: Session
    messages: list[Message]
    commands: list[CommandCapture]
    diffs: list[DiffProposal]


class LoadProjectContextUseCase:
    """Restore the most recent session, or create a fresh one on first run."""

    def __init__(
        self,
        storage: StoragePort,
        *,
        default_model: str,
        default_system_prompt: str,
        default_cwd: str,
    ) -> None:
        self._storage = storage
        self._default_model = default_model
        self._default_system_prompt = default_system_prompt
        self._default_cwd = default_cwd

    async def execute(self) -> ProjectContext:
        session = await self._storage.get_latest_session()
        if session is None:
            session = await self._create_session()
        await self._storage.set_active_session(session.id)
        messages = await self._storage.get_messages(session.id)
        commands = await self._storage.get_commands(session.id)
        diffs = await self._storage.get_diffs(session.id)
        return ProjectContext(
            session=session,
            messages=messages,
            commands=commands,
            diffs=diffs,
        )

    async def _create_session(self) -> Session:
        session = Session(
            id=str(uuid.uuid4()),
            created_at=datetime.now(timezone.utc).isoformat(),
            title=None,
            system_prompt=self._default_system_prompt,
            model=self._default_model,
            cwd=self._default_cwd,
        )
        await self._storage.add_session(session)
        return session
