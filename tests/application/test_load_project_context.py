"""Tests for LoadProjectContextUseCase."""

from __future__ import annotations

from pathlib import Path

import pytest

from universalcode.adapters.storage.sqlite_adapter import SqliteStorageAdapter
from universalcode.application.load_project_context import (
    LoadProjectContextUseCase,
)
from universalcode.domain.chat import Message, Role, Session


def _build_use_case(storage: SqliteStorageAdapter) -> LoadProjectContextUseCase:
    return LoadProjectContextUseCase(
        storage,
        default_model="deepseek-v4-pro",
        default_system_prompt="You are concise.",
        default_cwd="F:\\proyectosprog",
    )


@pytest.mark.asyncio
async def test_first_run_creates_and_persists_session(tmp_path: Path) -> None:
    """No session in storage → use case creates one and persists it."""
    db = str(tmp_path / "uc.db")
    storage = SqliteStorageAdapter(db)
    try:
        use_case = _build_use_case(storage)
        ctx = await use_case.execute()

        assert ctx.session.id != ""
        assert ctx.session.model == "deepseek-v4-pro"
        assert ctx.session.cwd == "F:\\proyectosprog"
        assert ctx.messages == []
        assert ctx.commands == []
        assert ctx.diffs == []

        # The session was actually persisted (round-trip).
        again = await storage.get_session(ctx.session.id)
        assert again is not None
    finally:
        await storage.close()


@pytest.mark.asyncio
async def test_existing_session_is_loaded_with_messages_and_commands(
    tmp_path: Path,
) -> None:
    """Storage has a session + history → use case returns the latest one."""
    db = str(tmp_path / "uc.db")
    storage = SqliteStorageAdapter(db)
    try:
        # Seed an existing session with a couple of messages.
        existing = Session(
            id="seed",
            created_at="2026-04-29T00:00:00+00:00",
            title=None,
            system_prompt="seed prompt",
            model="deepseek-v4-pro",
            cwd="F:\\proyectosprog",
        )
        await storage.add_session(existing)
        await storage.set_active_session("seed")
        await storage.add_message(
            Message(id="m1", role=Role.USER, content="hi")
        )
        await storage.add_message(
            Message(id="m2", role=Role.ASSISTANT, content="hello")
        )

        use_case = _build_use_case(storage)
        ctx = await use_case.execute()

        assert ctx.session.id == "seed"
        assert [m.id for m in ctx.messages] == ["m1", "m2"]
        # Active session is set as a side effect, so further inserts go to "seed".
        await storage.add_message(
            Message(id="m3", role=Role.USER, content="next")
        )
        loaded = await storage.get_messages("seed")
        assert [m.id for m in loaded] == ["m1", "m2", "m3"]
    finally:
        await storage.close()
