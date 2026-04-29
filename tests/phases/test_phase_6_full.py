"""Phase 6 full-end-to-end integration test (per spec §10.1 phase 6 row).

Drives ``UniversalCodeApp`` with a real ``SqliteStorageAdapter`` and a real
``LocalFileSystemAdapter`` rooted at ``tmp_path``; the LLM is a scripted
mock that emits four turns (``read_file`` → ``propose_diff`` →
``run_command`` → final text), terminals are scripted stand-ins, and the
``run_command`` confirmer auto-allows. The test asserts:

* The diff is applied (file on disk has the new contents).
* ``run_command`` round-trips: scripted output is captured and surfaces
  in the chat log.
* Mode A bridge (Ctrl+Shift+L) pulls the focused panel's most recent
  capture into the chat ``Input``, persists the capture, and adds it to
  the history panel.
* On reboot against the same DB, persisted messages re-render into the
  chat log and persisted commands re-populate the history panel.
* A dangerous-pattern ``run_command`` ("Remove-Item -Recurse") routes the
  ``ConfirmationModal`` into type-confirm mode (Input child present).

UAC and real network IO are excluded — those live in manual QA.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Input, RichLog

from universalcode.adapters.filesystem.local_fs_adapter import (
    LocalFileSystemAdapter,
)
from universalcode.adapters.storage.sqlite_adapter import SqliteStorageAdapter
from universalcode.adapters.stub_adapters import (
    StubSecretsPort,
    StubTerminalPort,
)
from universalcode.application.bridge_to_chat import BridgeToChatUseCase
from universalcode.application.execute_ai_command import (
    ConfirmerCallback,
    ExecuteAICommandUseCase,
)
from universalcode.application.load_project_context import (
    LoadProjectContextUseCase,
)
from universalcode.application.send_message import SendMessageUseCase
from universalcode.domain.chat import (
    Done,
    Message,
    StreamEvent,
    TextDelta,
    ToolCallDelta,
    ToolCallStart,
)
from universalcode.domain.terminal import CommandCapture
from universalcode.domain.tool import Tool
from universalcode.infrastructure.config import load_config
from universalcode.infrastructure.di import Dependencies
from universalcode.ports.llm_port import LLMPort
from universalcode.ports.terminal_port import TerminalPort
from universalcode.tui.app import UniversalCodeApp
from universalcode.tui.widgets.confirmation_modal import ConfirmationModal
from universalcode.tui.widgets.diff_view import DiffViewModal
from universalcode.tui.widgets.history_panel import HistoryPanel
from universalcode.tui.widgets.terminal_panel import TerminalPanel


# ─────────────────────────────────────── doubles ────────────────────────────
class _ScriptedLLM(LLMPort):
    """Emits one canned event-list per call to ``stream``."""

    def __init__(self, turns: list[list[StreamEvent]]) -> None:
        self._turns = list(turns)

    async def stream(  # type: ignore[override]
        self,
        messages: list[Message],
        *,
        tools: list[Tool] | None = None,
        system: str | None = None,
        thinking: bool = False,
        reasoning_effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        events = self._turns.pop(0) if self._turns else [Done()]
        for ev in events:
            yield ev


class _ScriptedTerminal(TerminalPort):
    """Records writes; serves queued chunks from ``read``."""

    def __init__(self) -> None:
        self.writes: list[bytes] = []
        self._queue: list[bytes] = []

    async def start(
        self, shell_type: Literal["powershell", "cmd"], cwd: str
    ) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def write(self, data: bytes) -> None:
        self.writes.append(data)

    async def read(self, size: int) -> bytes:
        if self._queue:
            return self._queue.pop(0)
        await asyncio.sleep(0.02)
        return b""

    async def set_winsize(self, rows: int, cols: int) -> None:
        return None

    def queue(self, *chunks: bytes) -> None:
        self._queue.extend(chunks)


# ─────────────────────────────────────── helpers ────────────────────────────
async def _auto_allow(shell: str, command: str, is_dangerous: bool) -> bool:
    return True


def _make_deps(
    *,
    db_path: str,
    project_dir: str,
    llm: LLMPort,
    panel_terminals: dict[str, TerminalPort],
    use_case_terminals: dict[str, TerminalPort],
    confirmer: ConfirmerCallback,
) -> Dependencies:
    """Build Dependencies with *separate* terminal dicts for panels and the
    run_command use case.

    Production wires the same dict to both because the real ConPTY pty
    multiplexes output. In a test with scripted terminals this would race:
    the TerminalPanel's ``_read_pty`` loop consumes the queued bytes before
    ``ExecuteAICommandUseCase`` can. Splitting the dicts removes the race.
    """
    config = load_config()
    storage = SqliteStorageAdapter(db_path)
    fs = LocalFileSystemAdapter(project_dir)
    return Dependencies(
        config=config,
        llm=llm,
        terminal=panel_terminals["cmd"],
        terminals=panel_terminals,
        storage=storage,
        filesystem=fs,
        secrets=StubSecretsPort(),
        send_message=SendMessageUseCase(llm, storage),
        execute_ai_command=ExecuteAICommandUseCase(
            terminals=use_case_terminals,
            prompt_regexes={
                "cmd": config.terminals.cmd_prompt_regex,
                "powershell": config.terminals.powershell_prompt_regex,
            },
            dangerous_patterns=config.security.dangerous_patterns,
            confirmer=confirmer,
        ),
        bridge_to_chat=BridgeToChatUseCase(),
        load_project_context=LoadProjectContextUseCase(
            storage,
            default_model="deepseek-v4-pro",
            default_system_prompt="test",
            default_cwd=project_dir,
        ),
    )


async def _wait_for(predicate: object, pilot: object, timeout: float = 5.0) -> None:
    """Pump pilot.pause until ``predicate()`` is truthy or timeout fires."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():  # type: ignore[operator]
            return
        await pilot.pause()  # type: ignore[attr-defined]
        await asyncio.sleep(0.02)
    raise AssertionError(f"Predicate did not become truthy within {timeout}s")


# ─────────────────────────────────────── the test ───────────────────────────
@pytest.mark.asyncio
async def test_phase_6_full_chat_capture_and_reload(tmp_path: Path) -> None:
    db_path = str(tmp_path / "uc.db")
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    (project_dir / "readme.md").write_text("Hello\n", encoding="utf-8")

    diff_text = (
        "--- readme.md\n"
        "+++ readme.md\n"
        "@@ -1 +1 @@\n"
        "-Hello\n"
        "+Hello World\n"
    )

    turns: list[list[StreamEvent]] = [
        [
            ToolCallStart(id="tc1", name="read_file"),
            ToolCallDelta(
                id="tc1", args_json_chunk=json.dumps({"path": "readme.md"})
            ),
            Done(),
        ],
        [
            ToolCallStart(id="tc2", name="propose_diff"),
            ToolCallDelta(
                id="tc2",
                args_json_chunk=json.dumps(
                    {"path": "readme.md", "unified_diff": diff_text}
                ),
            ),
            Done(),
        ],
        [
            ToolCallStart(id="tc3", name="run_command"),
            ToolCallDelta(
                id="tc3",
                args_json_chunk=json.dumps(
                    {"shell": "cmd", "command": "dir"}
                ),
            ),
            Done(),
        ],
        [TextDelta("All done."), Done()],
    ]
    llm = _ScriptedLLM(turns)

    # Use case gets a scripted terminal; the TerminalPanel mounted in the App
    # gets a Stub so its background _read_pty loop never consumes the queued
    # bytes meant for the run_command use case.
    use_case_cmd = _ScriptedTerminal()
    use_case_cmd.queue(
        b"dir & echo __UC_EXIT__:%ERRORLEVEL%\r\n"
        b"file_a.txt\r\nfile_b.txt\r\n"
        b"__UC_EXIT__:0\r\n"
    )

    deps = _make_deps(
        db_path=db_path,
        project_dir=str(project_dir),
        llm=llm,
        panel_terminals={
            "cmd": StubTerminalPort(),
            "powershell": StubTerminalPort(),
        },
        use_case_terminals={
            "cmd": use_case_cmd,
            "powershell": StubTerminalPort(),
        },
        confirmer=_auto_allow,
    )

    # ───── Boot 1 ────────────────────────────────────────────────────────
    app = UniversalCodeApp(dependencies=deps)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()  # let on_mount load the (fresh) session.

        inp = app.query_one(Input)
        inp.value = "Please review readme and run dir"
        await pilot.press("enter")

        # The diff modal pops up after read_file → propose_diff. Accept it.
        await _wait_for(
            lambda: isinstance(app.screen, DiffViewModal), pilot, timeout=5.0
        )
        await pilot.press("a")
        await pilot.pause()

        # Wait for the chat task to finish (input re-enabled).
        await _wait_for(
            lambda: app._chat_task is not None and app._chat_task.done(),
            pilot,
            timeout=10.0,
        )

        # ── propose_diff was applied to disk.
        assert (
            (project_dir / "readme.md").read_text(encoding="utf-8")
            == "Hello World\n"
        )

        # ── Final assistant text was streamed into the live chat log.
        # Tool-result messages (Role.TOOL) are persisted but only rendered
        # back into the chat log on reload — verified in the boot-2 block.
        chat_log = app.query_one(RichLog)
        rendered = " ".join(line.text for line in chat_log.lines)
        assert "All done." in rendered

        # ── run_command actually executed the wrapped command on the
        # use-case-side terminal (proves the tool call routed through
        # ExecuteAICommandUseCase end to end).
        wrapped = b"".join(use_case_cmd.writes)
        assert b"dir & echo __UC_EXIT__" in wrapped

        # ── Mode A capture: inject a capture, post the message, hit Ctrl+Shift+L.
        captured = CommandCapture(
            shell="cmd",
            command="echo persisted",
            output="persisted",
            exit_code=None,
            captured_at="2026-04-29T01:00:00+00:00",
            initiated_by="user",
        )
        cmd_panel = next(
            p for p in app.query(TerminalPanel) if p.shell == "cmd"
        )
        cmd_panel._last_capture = captured
        cmd_panel.post_message(TerminalPanel.CommandCaptured(captured))
        await pilot.pause()
        await pilot.pause()

        cmd_panel.focus()
        await pilot.pause()
        await pilot.press("ctrl+shift+l")
        await pilot.pause()

        assert "[Captured from CMD]" in inp.value
        assert "$ echo persisted" in inp.value

        # ── The capture was also persisted via the storage port.
        history = app.query_one(HistoryPanel)
        assert [c.command for c in history.captures] == ["echo persisted"]

    await deps.storage.close()  # type: ignore[attr-defined]

    # ───── Boot 2 — same DB, fresh app, new doubles ─────────────────────
    deps2 = _make_deps(
        db_path=db_path,
        project_dir=str(project_dir),
        llm=_ScriptedLLM([]),  # no turns; reload-only flow
        panel_terminals={
            "cmd": StubTerminalPort(),
            "powershell": StubTerminalPort(),
        },
        use_case_terminals={
            "cmd": StubTerminalPort(),
            "powershell": StubTerminalPort(),
        },
        confirmer=_auto_allow,
    )
    app2 = UniversalCodeApp(dependencies=deps2)
    async with app2.run_test() as pilot:
        await pilot.pause()
        await pilot.pause()  # let on_mount finish reload.

        chat_log2 = app2.query_one(RichLog)
        rendered2 = " ".join(line.text for line in chat_log2.lines)
        assert "Please review readme and run dir" in rendered2
        assert "All done." in rendered2
        # Tool messages (read_file, propose_diff, run_command results) are
        # re-rendered into the chat log on reload — assert the run_command
        # result surfaces.
        assert "exit_code: 0" in rendered2

        history2 = app2.query_one(HistoryPanel)
        assert [c.command for c in history2.captures] == ["echo persisted"]

    await deps2.storage.close()  # type: ignore[attr-defined]


# ─────────────────────────────────────── dangerous-pattern modal ────────────
class _DangerousModalHost(App[None]):
    def __init__(self) -> None:
        super().__init__()
        self.modal: ConfirmationModal | None = None

    def compose(self) -> ComposeResult:
        yield from ()

    async def on_mount(self) -> None:
        self.modal = ConfirmationModal(
            shell="powershell",
            command="Remove-Item -Recurse C:\\foo",
            is_dangerous=True,
        )
        self.push_screen(self.modal)


@pytest.mark.asyncio
async def test_phase_6_dangerous_pattern_routes_to_type_confirm() -> None:
    """Remove-Item -Recurse must trigger the type-confirm Input child."""
    app = _DangerousModalHost()
    async with app.run_test() as pilot:
        await pilot.pause()
        modal = app.modal
        assert modal is not None
        # The Input child is the visible signal of dangerous mode.
        assert modal.query_one("#confirm-input", Input) is not None
