"""SQLite-backed StoragePort implementation.

Single connection per adapter instance. Lazy-init on first use:
``_ensure_connected`` opens the DB, configures ``Row`` row factory, and runs
``MigrationRunner`` so callers do not have to remember to call any setup hook.

Inserts that are scoped to a session (messages, commands, diffs) require the
caller to have invoked :meth:`set_active_session` first; otherwise a
``RuntimeError`` is raised. The ``LoadProjectContextUseCase`` is responsible
for setting the active session at app startup.

Domain types do not carry every SQL column; the adapter generates internal
ids (``uuid.uuid4()``) and ``created_at`` / ``proposed_at`` timestamps when
the domain object does not provide them. ``DiffProposal`` does carry an
``id`` field; if the caller leaves it empty, a UUID is allocated and the
returned rows from :meth:`get_diffs` carry the persisted id so callers can
later :meth:`update_diff_status`.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, cast

import aiosqlite

from universalcode.domain.chat import Message, Role, Session
from universalcode.domain.diff import DiffProposal, DiffStatus
from universalcode.domain.terminal import CommandCapture
from universalcode.ports.storage_port import StoragePort

from .migrations import MigrationRunner


class SqliteStorageAdapter(StoragePort):
    """Persistent storage backed by a single SQLite database file."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._conn: aiosqlite.Connection | None = None
        self._active_session_id: str | None = None

    # ------------------------------------------------------------------ lifecycle

    async def _ensure_connected(self) -> aiosqlite.Connection:
        if self._conn is None:
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = await aiosqlite.connect(self._db_path)
            self._conn.row_factory = aiosqlite.Row
            await MigrationRunner().run(self._conn)
        return self._conn

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    # ------------------------------------------------------------------ sessions

    async def add_session(self, session: Session) -> None:
        conn = await self._ensure_connected()
        await conn.execute(
            "INSERT INTO sessions (id, created_at, title, system_prompt, model, cwd) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                session.id,
                session.created_at,
                session.title,
                session.system_prompt,
                session.model,
                session.cwd,
            ),
        )
        await conn.commit()

    async def get_session(self, session_id: str) -> Session | None:
        conn = await self._ensure_connected()
        cur = await conn.execute(
            "SELECT id, created_at, title, system_prompt, model, cwd "
            "FROM sessions WHERE id = ?",
            (session_id,),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        return self._row_to_session(row)

    async def get_latest_session(self) -> Session | None:
        conn = await self._ensure_connected()
        cur = await conn.execute(
            "SELECT id, created_at, title, system_prompt, model, cwd "
            "FROM sessions ORDER BY created_at DESC LIMIT 1"
        )
        row = await cur.fetchone()
        if row is None:
            return None
        return self._row_to_session(row)

    async def set_active_session(self, session_id: str) -> None:
        self._active_session_id = session_id

    @staticmethod
    def _row_to_session(row: aiosqlite.Row) -> Session:
        return Session(
            id=row["id"],
            created_at=row["created_at"],
            title=row["title"],
            system_prompt=row["system_prompt"],
            model=row["model"],
            cwd=row["cwd"],
        )

    # ------------------------------------------------------------------ messages

    async def add_message(self, message: Message) -> None:
        conn = await self._ensure_connected()
        session_id = self._require_active_session()
        metadata_json = (
            json.dumps(message.metadata) if message.metadata else None
        )
        created_at = datetime.now(timezone.utc).isoformat()
        await conn.execute(
            "INSERT INTO messages "
            "(id, session_id, role, content, created_at, metadata_json) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                message.id,
                session_id,
                message.role.value,
                message.content,
                created_at,
                metadata_json,
            ),
        )
        await conn.commit()

    async def get_messages(self, session_id: str) -> list[Message]:
        conn = await self._ensure_connected()
        cur = await conn.execute(
            "SELECT id, role, content, metadata_json FROM messages "
            "WHERE session_id = ? ORDER BY created_at",
            (session_id,),
        )
        rows = await cur.fetchall()
        result: list[Message] = []
        for row in rows:
            metadata = (
                json.loads(row["metadata_json"]) if row["metadata_json"] else {}
            )
            result.append(
                Message(
                    id=row["id"],
                    role=Role(row["role"]),
                    content=row["content"],
                    metadata=metadata,
                )
            )
        return result

    # ------------------------------------------------------------------ commands

    async def add_command(self, command: CommandCapture) -> None:
        conn = await self._ensure_connected()
        session_id = self._require_active_session()
        cmd_id = str(uuid.uuid4())
        await conn.execute(
            "INSERT INTO commands "
            "(id, session_id, shell, command, output, exit_code, "
            "captured_at, sent_to_chat, initiated_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                cmd_id,
                session_id,
                command.shell,
                command.command,
                command.output,
                command.exit_code,
                command.captured_at,
                0,
                command.initiated_by,
            ),
        )
        await conn.commit()

    async def get_commands(
        self, session_id: str, *, sent_to_chat: bool | None = None
    ) -> list[CommandCapture]:
        conn = await self._ensure_connected()
        if sent_to_chat is None:
            cur = await conn.execute(
                "SELECT shell, command, output, exit_code, captured_at, "
                "initiated_by FROM commands WHERE session_id = ? "
                "ORDER BY captured_at",
                (session_id,),
            )
        else:
            cur = await conn.execute(
                "SELECT shell, command, output, exit_code, captured_at, "
                "initiated_by FROM commands "
                "WHERE session_id = ? AND sent_to_chat = ? "
                "ORDER BY captured_at",
                (session_id, 1 if sent_to_chat else 0),
            )
        rows = await cur.fetchall()
        return [
            CommandCapture(
                shell=cast(Literal["powershell", "cmd"], row["shell"]),
                command=row["command"],
                output=row["output"] or "",
                exit_code=row["exit_code"],
                captured_at=row["captured_at"],
                initiated_by=cast(Literal["user", "ai"], row["initiated_by"]),
            )
            for row in rows
        ]

    # ------------------------------------------------------------------ diffs

    async def add_diff(self, diff: DiffProposal) -> None:
        conn = await self._ensure_connected()
        session_id = self._require_active_session()
        diff_id = diff.id or str(uuid.uuid4())
        proposed_at = (
            diff.proposed_at or datetime.now(timezone.utc).isoformat()
        )
        await conn.execute(
            "INSERT INTO diffs "
            "(id, session_id, file_path, unified_diff, status, "
            "proposed_at, resolved_at) "
            "VALUES (?, ?, ?, ?, ?, ?, NULL)",
            (
                diff_id,
                session_id,
                diff.file_path,
                diff.unified_diff,
                diff.status.value,
                proposed_at,
            ),
        )
        await conn.commit()

    async def update_diff_status(
        self, diff_id: str, *, status: str, resolved_at: str
    ) -> None:
        conn = await self._ensure_connected()
        await conn.execute(
            "UPDATE diffs SET status = ?, resolved_at = ? WHERE id = ?",
            (status, resolved_at, diff_id),
        )
        await conn.commit()

    async def get_diffs(self, session_id: str) -> list[DiffProposal]:
        conn = await self._ensure_connected()
        cur = await conn.execute(
            "SELECT id, file_path, unified_diff, status, proposed_at "
            "FROM diffs WHERE session_id = ? ORDER BY proposed_at",
            (session_id,),
        )
        rows = await cur.fetchall()
        return [
            DiffProposal(
                file_path=row["file_path"],
                unified_diff=row["unified_diff"],
                status=DiffStatus(row["status"]),
                proposed_at=row["proposed_at"],
                id=row["id"],
            )
            for row in rows
        ]

    # ------------------------------------------------------------------ helpers

    def _require_active_session(self) -> str:
        if self._active_session_id is None:
            raise RuntimeError(
                "Active session not set. Call set_active_session(...) before "
                "inserting messages/commands/diffs."
            )
        return self._active_session_id
