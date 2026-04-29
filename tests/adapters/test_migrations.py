from __future__ import annotations

import asyncio
import shutil
import sqlite3
from pathlib import Path

import aiosqlite
import pytest

from universalcode.adapters.storage.migrations import MigrationRunner


@pytest.fixture
def tmp_migrations_dir(tmp_path: Path) -> Path:
    """Create a temporary directory containing only the real 0001_initial.sql."""
    src = Path(__file__).parents[2] / "universalcode/adapters/storage/migrations/0001_initial.sql"
    dest = tmp_path / "0001_initial.sql"
    shutil.copy(src, dest)
    return tmp_path


@pytest.mark.asyncio
async def test_fresh_db_applies_0001(tmp_migrations_dir: Path) -> None:
    db_path = tmp_migrations_dir / "test_fresh.db"
    async with aiosqlite.connect(db_path) as conn:
        await MigrationRunner(migrations_dir=tmp_migrations_dir).run(conn)

    # Re‑open to check schema
    async with aiosqlite.connect(db_path) as conn:
        cur = await conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        tables = [row[0] async for row in cur]
        assert "sessions" in tables
        assert "messages" in tables
        assert "commands" in tables
        assert "diffs" in tables
        assert "schema_migrations" in tables

        cur2 = await conn.execute("SELECT version, name FROM schema_migrations ORDER BY version")
        rows = await cur2.fetchall()
        assert rows == [(1, "0001_initial.sql")]


@pytest.mark.asyncio
async def test_idempotent(tmp_migrations_dir: Path) -> None:
    db_path = tmp_migrations_dir / "test_idempotent.db"
    async with aiosqlite.connect(db_path) as conn:
        runner = MigrationRunner(migrations_dir=tmp_migrations_dir)
        await runner.run(conn)
        await runner.run(conn)  # second call must be a no‑op

    async with aiosqlite.connect(db_path) as conn:
        cur = await conn.execute("SELECT COUNT(*) FROM schema_migrations")
        count = (await cur.fetchone())[0]
        assert count == 1


@pytest.mark.asyncio
async def test_failure_rollback(tmp_path: Path) -> None:
    """A migration that fails leaves the DB in its previous state."""
    # Create a custom migrations dir with a good and a broken file
    migrations_dir = tmp_path / "bad_migrations"
    migrations_dir.mkdir()
    # copy good 0001
    src = Path(__file__).parents[2] / "universalcode/adapters/storage/migrations/0001_initial.sql"
    shutil.copy(src, migrations_dir / "0001_initial.sql")
    # create broken file
    (migrations_dir / "0002_broken.sql").write_text("INVALID SQL;")

    db_path = tmp_path / "rollback_test.db"

    async with aiosqlite.connect(db_path) as conn:
        runner = MigrationRunner(migrations_dir=migrations_dir)
        with pytest.raises(sqlite3.OperationalError):
            await runner.run(conn)
        # 0001 was already committed inside its own transaction;
        # 0002 should NOT appear anywhere.

    async with aiosqlite.connect(db_path) as conn:
        # 0001 should be present
        cur = await conn.execute("SELECT COUNT(*) FROM schema_migrations")
        assert (await cur.fetchone())[0] == 1
        # ensure sessions table exists
        await conn.execute("SELECT 1 FROM sessions")
