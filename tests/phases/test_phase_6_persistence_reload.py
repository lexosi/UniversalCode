"""Phase 6 startup-reload integration: pre-seed a SQLite DB, boot the app,
assert the persisted messages render in the chat log on mount.

Uses a real ``SqliteStorageAdapter`` pointed at ``tmp_path`` so no real
``%APPDATA%`` IO happens. Terminals are stubbed so no UAC.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import RichLog

from universalcode.adapters.storage.sqlite_adapter import SqliteStorageAdapter
from universalcode.adapters.stub_adapters import (
    StubFileSystemPort,
    StubLLMPort,
    StubSecretsPort,
    StubTerminalPort,
)
from universalcode.domain.chat import Message, Role, Session
from universalcode.infrastructure.config import Config
from universalcode.infrastructure.di import build_dependencies
from universalcode.ports.storage_port import StoragePort
from universalcode.ports.terminal_port import TerminalPort
from universalcode.tui.app import UniversalCodeApp
from universalcode.tui.widgets.history_panel import HistoryPanel


def _stub_terminal_factory() -> TerminalPort:
    return StubTerminalPort()


@pytest.mark.asyncio
async def test_app_reload_renders_persisted_messages_and_history(
    tmp_path: Path,
) -> None:
    db_path = str(tmp_path / "uc.db")

    # ---- Seed: persist a session + two messages + one captured command.
    seeder = SqliteStorageAdapter(db_path)
    session = Session(
        id="seed-session",
        created_at="2026-04-29T00:00:00+00:00",
        title=None,
        system_prompt="seeded",
        model="deepseek-v4-pro",
        cwd=str(tmp_path),
    )
    await seeder.add_session(session)
    await seeder.set_active_session("seed-session")
    await seeder.add_message(Message(id="u1", role=Role.USER, content="ping"))
    await seeder.add_message(
        Message(id="a1", role=Role.ASSISTANT, content="pong")
    )
    from universalcode.domain.terminal import CommandCapture

    await seeder.add_command(
        CommandCapture(
            shell="cmd",
            command="echo hi",
            output="hi",
            exit_code=0,
            captured_at="2026-04-29T01:00:00+00:00",
            initiated_by="user",
        )
    )
    await seeder.close()

    # ---- Boot the app pointing at the same DB.
    def _storage_factory(_config: Config) -> StoragePort:
        return SqliteStorageAdapter(db_path)

    deps = build_dependencies(
        terminal_factory=_stub_terminal_factory,
        storage_factory=_storage_factory,
        llm_factory=lambda config, secrets: StubLLMPort(),
        filesystem_factory=lambda config: StubFileSystemPort(),
        secrets_factory=lambda: StubSecretsPort(),
    )
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()  # let on_mount finish populating

        # Active session id was reloaded.
        assert app._session_id == "seed-session"

        # Messages re-rendered into the chat log (search every line).
        chat_log = app.query_one(RichLog)
        rendered = " ".join(str(line) for line in chat_log.lines)
        assert "ping" in rendered
        assert "pong" in rendered

        # Commands surfaced in the history panel.
        history = app.query_one(HistoryPanel)
        cmds = [c.command for c in history.captures]
        assert cmds == ["echo hi"]

    # ---- Cleanup: close the live adapter the App is holding.
    await deps.storage.close()  # type: ignore[attr-defined]
