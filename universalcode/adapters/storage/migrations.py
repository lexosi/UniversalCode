from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite


class MigrationRunner:
    _INIT_SQL: str = (
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL);"
    )

    def __init__(self, migrations_dir: Path | None = None) -> None:
        self._migrations_dir = migrations_dir or (Path(__file__).parent / "migrations")

    async def run(self, conn: aiosqlite.Connection) -> None:
        """Apply pending migrations in order inside their own transaction.

        Idempotent: if all migrations are already recorded, does nothing.
        """
        # 1. Ensure tracking table exists (NOT part of any migration file)
        await conn.execute(self._INIT_SQL)
        await conn.commit()

        # 2. Discover migration files
        files = sorted(self._migrations_dir.glob("*.sql"))
        applied: set[int] = await self._applied_versions(conn)

        for file_path in files:
            match = re.match(r"^(\d+)_.*\.sql$", file_path.name)
            if not match:
                continue
            version = int(match.group(1))
            if version in applied:
                continue  # already applied, skip

            sql = file_path.read_text(encoding="utf-8")
            try:
                await conn.execute("BEGIN")
                # split on semicolons may be fragile; use executescript
                await conn.executescript(sql)
                await conn.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                    (version, file_path.name, datetime.now(timezone.utc).isoformat()),
                )
                await conn.commit()
            except BaseException:
                await conn.rollback()
                raise

    async def _applied_versions(self, conn: aiosqlite.Connection) -> set[int]:
        try:
            cur = await conn.execute("SELECT version FROM schema_migrations ORDER BY version")
            rows = await cur.fetchall()
            return {row[0] for row in rows}
        except aiosqlite.OperationalError:
            # The table may not exist yet (before _INIT_SQL is executed). Return empty.
            return set()
