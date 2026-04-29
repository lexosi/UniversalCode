from __future__ import annotations

import pytest

from universalcode.adapters.storage.sqlite_adapter import SqliteStorageAdapter
from universalcode.domain.chat import Session


@pytest.mark.asyncio
async def test_adapter_roundtrips_session(tmp_path) -> None:
    db_path = tmp_path / "universalcode_test.db"
    adapter = SqliteStorageAdapter(str(db_path))
    await adapter._init_db()

    sess = Session(
        id="s42",
        created_at="2026-01-01T00:00:00Z",
        title="test",
        system_prompt="be helpful",
        model="deepseek-v4-pro",
        cwd="F:\\proyectosprog",
    )
    await adapter.add_session(sess)

    loaded = await adapter.get_session("s42")
    assert loaded is not None
    assert loaded.id == sess.id
    assert loaded.title == sess.title
    assert loaded.model == sess.model
    assert loaded.cwd == sess.cwd

    await adapter.close()
