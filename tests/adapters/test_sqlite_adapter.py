"""Tests for SqliteStorageAdapter — every method, happy + failure path.

Lazy init: each method calls ``_ensure_connected()`` so tests don't need to
call any setup hook explicitly.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from universalcode.adapters.storage.sqlite_adapter import SqliteStorageAdapter
from universalcode.domain.chat import Message, Role, Session
from universalcode.domain.diff import DiffProposal, DiffStatus
from universalcode.domain.terminal import CommandCapture


def _session(id_: str = "s1") -> Session:
    return Session(
        id=id_,
        created_at="2026-01-01T00:00:00+00:00",
        title="t",
        system_prompt="sp",
        model="deepseek-v4-pro",
        cwd="F:\\proyectosprog",
    )


@pytest.fixture
def tmp_db(tmp_path: Path) -> str:
    return str(tmp_path / "uc.db")


# ============================================================== sessions


@pytest.mark.asyncio
async def test_add_and_get_session_round_trip(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        await adapter.add_session(_session("s1"))
        loaded = await adapter.get_session("s1")
        assert loaded is not None
        assert loaded.id == "s1"
        assert loaded.model == "deepseek-v4-pro"
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_get_session_returns_none_for_unknown_id(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        assert await adapter.get_session("nope") is None
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_get_latest_session_orders_by_created_at_desc(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        older = Session(
            id="old",
            created_at="2025-01-01T00:00:00+00:00",
            title=None,
            system_prompt="",
            model="m",
            cwd="c",
        )
        newer = Session(
            id="new",
            created_at="2026-04-29T00:00:00+00:00",
            title=None,
            system_prompt="",
            model="m",
            cwd="c",
        )
        await adapter.add_session(older)
        await adapter.add_session(newer)
        latest = await adapter.get_latest_session()
        assert latest is not None
        assert latest.id == "new"
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_get_latest_session_returns_none_when_empty(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        assert await adapter.get_latest_session() is None
    finally:
        await adapter.close()


# ============================================================== messages


@pytest.mark.asyncio
async def test_add_and_get_messages_in_chronological_order(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        await adapter.add_session(_session("s1"))
        await adapter.set_active_session("s1")

        m1 = Message(id="m1", role=Role.USER, content="first")
        m2 = Message(
            id="m2",
            role=Role.ASSISTANT,
            content="second",
            metadata={"tool_call_id": "tc1"},
        )
        await adapter.add_message(m1)
        await adapter.add_message(m2)

        loaded = await adapter.get_messages("s1")
        assert [m.id for m in loaded] == ["m1", "m2"]
        assert loaded[1].metadata == {"tool_call_id": "tc1"}
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_add_message_without_active_session_raises(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        await adapter.add_session(_session("s1"))
        # Deliberately skip set_active_session.
        with pytest.raises(RuntimeError, match="Active session"):
            await adapter.add_message(
                Message(id="m1", role=Role.USER, content="x")
            )
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_get_messages_returns_empty_for_unknown_session(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        assert await adapter.get_messages("nope") == []
    finally:
        await adapter.close()


# ============================================================== commands


@pytest.mark.asyncio
async def test_add_and_get_commands_round_trip(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        await adapter.add_session(_session("s1"))
        await adapter.set_active_session("s1")
        cmd = CommandCapture(
            shell="cmd",
            command="dir",
            output="a.txt\nb.txt",
            exit_code=0,
            captured_at="2026-04-29T01:00:00+00:00",
            initiated_by="user",
        )
        await adapter.add_command(cmd)
        loaded = await adapter.get_commands("s1")
        assert len(loaded) == 1
        assert loaded[0].command == "dir"
        assert loaded[0].exit_code == 0
        assert loaded[0].initiated_by == "user"
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_get_commands_filter_by_sent_to_chat(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        await adapter.add_session(_session("s1"))
        await adapter.set_active_session("s1")
        cmd = CommandCapture(
            shell="cmd",
            command="dir",
            output="",
            exit_code=None,
            captured_at="2026-04-29T01:00:00+00:00",
            initiated_by="user",
        )
        await adapter.add_command(cmd)
        # sent_to_chat defaults to 0 in the schema; filter for True returns nothing.
        assert await adapter.get_commands("s1", sent_to_chat=True) == []
        assert len(await adapter.get_commands("s1", sent_to_chat=False)) == 1
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_add_command_without_active_session_raises(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        await adapter.add_session(_session("s1"))
        with pytest.raises(RuntimeError, match="Active session"):
            await adapter.add_command(
                CommandCapture(
                    shell="cmd",
                    command="dir",
                    output="",
                    exit_code=None,
                    captured_at="2026-04-29T01:00:00+00:00",
                    initiated_by="user",
                )
            )
    finally:
        await adapter.close()


# ============================================================== diffs


@pytest.mark.asyncio
async def test_add_and_get_diffs_round_trip(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        await adapter.add_session(_session("s1"))
        await adapter.set_active_session("s1")
        diff = DiffProposal(
            file_path="a.py",
            unified_diff="--- a.py\n+++ a.py\n@@ -1 +1 @@\n-old\n+new\n",
            status=DiffStatus.PENDING,
            proposed_at="2026-04-29T02:00:00+00:00",
        )
        await adapter.add_diff(diff)
        loaded = await adapter.get_diffs("s1")
        assert len(loaded) == 1
        assert loaded[0].file_path == "a.py"
        assert loaded[0].status == DiffStatus.PENDING
        # Adapter populates id when caller leaves it empty.
        assert loaded[0].id != ""
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_update_diff_status_changes_row(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        await adapter.add_session(_session("s1"))
        await adapter.set_active_session("s1")
        diff = DiffProposal(
            file_path="a.py",
            unified_diff="diff",
            proposed_at="2026-04-29T02:00:00+00:00",
            id="d1",
        )
        await adapter.add_diff(diff)

        await adapter.update_diff_status(
            "d1", status="applied", resolved_at="2026-04-29T02:05:00+00:00"
        )
        loaded = await adapter.get_diffs("s1")
        assert loaded[0].status == DiffStatus.APPLIED
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_update_diff_status_unknown_id_is_silent_noop(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        await adapter.add_session(_session("s1"))
        await adapter.set_active_session("s1")
        # Should not raise even if the id does not exist.
        await adapter.update_diff_status(
            "nope",
            status="applied",
            resolved_at=datetime.now(timezone.utc).isoformat(),
        )
    finally:
        await adapter.close()


@pytest.mark.asyncio
async def test_add_diff_without_active_session_raises(tmp_db: str) -> None:
    adapter = SqliteStorageAdapter(tmp_db)
    try:
        await adapter.add_session(_session("s1"))
        with pytest.raises(RuntimeError, match="Active session"):
            await adapter.add_diff(
                DiffProposal(file_path="a.py", unified_diff="d")
            )
    finally:
        await adapter.close()


# ============================================================== misc


@pytest.mark.asyncio
async def test_lazy_init_creates_db_file_on_first_use(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "uc.db"
    adapter = SqliteStorageAdapter(str(db_path))
    try:
        await adapter.add_session(_session("s1"))
        assert db_path.exists()
        assert db_path.parent.exists()
    finally:
        await adapter.close()
