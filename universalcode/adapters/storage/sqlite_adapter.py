from __future__ import annotations

from pathlib import Path

import aiosqlite

from universalcode.domain.chat import Message, Session
from universalcode.domain.diff import DiffProposal
from universalcode.domain.terminal import CommandCapture
from universalcode.ports.storage_port import StoragePort
from .migrations import MigrationRunner


class SqliteStorageAdapter(StoragePort):
    """Persistent storage backed by a single SQLite database file."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def _init_db(self) -> None:
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self._db_path)
        self._conn.row_factory = aiosqlite.Row
        await MigrationRunner().run(self._conn)

    # ------------------------------------------------------------------ sessions

    async def add_session(self, session: Session) -> None:
        await self._conn.execute(
            "INSERT INTO sessions (id, created_at, title, system_prompt, model, cwd) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (session.id, session.created_at, session.title, session.system_prompt, session.model, session.cwd),
        )
        await self._conn.commit()

    async def get_session(self, session_id: str) -> Session | None:
        cur = await self._conn.execute(
            "SELECT id, created_at, title, system_prompt, model, cwd "
            "FROM sessions WHERE id = ?",
            (session_id,),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        return Session(
            id=row["id"],
            created_at=row["created_at"],
            title=row["title"],
            system_prompt=row["system_prompt"],
            model=row["model"],
            cwd=row["cwd"],
        )

    # (remaining methods provide stub implementations for v0.1 completeness)

    async def add_message(self, message: Message) -> None:
        raise NotImplementedError

    async def get_messages(self, session_id: str) -> list[Message]:
        raise NotImplementedError

    async def add_command(self, command: CommandCapture) -> None:
        raise NotImplementedError

    async def get_commands(
        self, session_id: str, *, sent_to_chat: bool | None = None
    ) -> list[CommandCapture]:
        raise NotImplementedError

    async def add_diff(self, diff: DiffProposal) -> None:
        raise NotImplementedError

    async def update_diff_status(self, diff_id: str, *, status: str, resolved_at: str) -> None:
        raise NotImplementedError

    async def get_diffs(self, session_id: str) -> list[DiffProposal]:
        raise NotImplementedError

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
