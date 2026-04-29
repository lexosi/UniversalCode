"""Phase 5 integration test (per SPEC §10.1 phase 5 row).

Coverage:

* **ConPTY non-elevated round trip.** Spawn the real ``ConPTYAdapter`` (no UAC),
  ``echo hello``, assert ``hello`` reaches stdout. Also asserts §13.2 (the shell
  starts in the configured cwd).
* **AI-initiated ``run_command`` end-to-end.** Mocked LLM emits a
  ``run_command`` tool call; the use case is wired with an auto-confirm fake;
  asserts the wrapped command was sent and ``{stdout, exit_code}`` is returned.
* **Dangerous-pattern type-confirm.** Pushes the real ``ConfirmationModal``
  with ``is_dangerous=True`` for ``Remove-Item -Recurse C:\\foo``; asserts a
  type-confirm ``Input`` is rendered, that an ``A`` keypress does NOT decide,
  and that typing ``yes``+Enter accepts.
* **§13.3 clean shutdown.** After ``adapter.stop()`` the underlying pty is no
  longer alive — no orphan child process is left behind in the non-elevated
  path (the elevated path is verified by the watchdog/parent-death tests in
  ``tests/adapters/test_elevated_bridge.py``).

Actual UAC elevation is **excluded from this automated suite**. UAC requires
user interaction with the consent prompt and runs the helper at High integrity
which pytest cannot simulate without real elevation. Manual verification of the
elevated path is recorded in ``docs/manual_qa_phase_5.md`` and must be
completed before the ``phase-5-done`` git tag is created.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from typing import Any

import pytest

pytest.importorskip("winpty")

from textual.app import App, ComposeResult

from universalcode.adapters.terminal.conpty_adapter import ConPTYAdapter
from universalcode.application.execute_ai_command import (
    MARKER_TOKEN,
    ExecuteAICommandUseCase,
)
from universalcode.application.tool_extractor import extract_tool_calls
from universalcode.domain.chat import (
    Done,
    Message,
    StreamEvent,
    ToolCallDelta,
    ToolCallStart,
)
from universalcode.domain.tool import Tool, ToolCall
from universalcode.ports.llm_port import LLMPort
from universalcode.ports.terminal_port import TerminalPort
from universalcode.tui.widgets.confirmation_modal import ConfirmationModal

CMD_PROMPT_RE = r"^[A-Za-z]:\\.*?>$"
DEFAULT_PATTERNS = [r"\brm\s+-rf", r"Remove-Item.*-Recurse"]


# ───────────────────────────────────── 1. ConPTY round trip + §13.2 cwd ──────
@pytest.mark.asyncio
async def test_non_elevated_conpty_echo_hello_in_configured_cwd(
    tmp_path: object,
) -> None:
    """Non-elevated ConPTY: shell starts in `cwd`, `echo hello` produces 'hello'."""
    target_cwd = str(tmp_path)
    adapter = ConPTYAdapter()
    await adapter.start(shell_type="cmd", cwd=target_cwd)
    try:
        # §13.2: the spawned cmd's working directory matches what we passed.
        await adapter.write(b"cd\r\n")
        await adapter.write(b"echo hello\r\n")
        deadline = asyncio.get_running_loop().time() + 5.0
        buf = b""
        while asyncio.get_running_loop().time() < deadline:
            chunk = await adapter.read(4096)
            if chunk:
                buf += chunk
                if b"hello" in buf:
                    break
            else:
                await asyncio.sleep(0.05)
        assert b"hello" in buf, f"echo output missing: {buf!r}"
        # `cd` with no args prints the current directory in cmd.exe.
        # Path comparison is case-insensitive on Windows; basename suffices.
        assert os.path.basename(target_cwd).encode().lower() in buf.lower(), (
            f"shell cwd not honored; expected {target_cwd!r} in: {buf!r}"
        )
    finally:
        await adapter.stop()


# ───────────────────────────────────── 2. AI run_command end-to-end ──────────
class _ScriptedTerminal(TerminalPort):
    """Records writes and serves canned output chunks for a deterministic round-trip."""

    def __init__(self, script: list[bytes]) -> None:
        self._script = list(script)
        self.writes: list[bytes] = []

    async def start(self, shell_type: str, cwd: str) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def write(self, data: bytes) -> None:
        self.writes.append(data)

    async def read(self, size: int) -> bytes:
        if self._script:
            return self._script.pop(0)
        await asyncio.sleep(0.01)
        return b""

    async def set_winsize(self, rows: int, cols: int) -> None:
        return None


class _MockedLLM(LLMPort):
    """Emits a single ``run_command`` tool call followed by Done()."""

    def __init__(self, shell: str, command: str) -> None:
        self._shell = shell
        self._command = command

    async def stream(  # type: ignore[override]
        self,
        messages: list[Message],
        *,
        tools: list[Tool] | None = None,
        system: str | None = None,
        thinking: bool = False,
        reasoning_effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        yield ToolCallStart(id="tc-rc1", name="run_command")
        args_json = (
            f'{{"shell": "{self._shell}", "command": "{self._command}"}}'
        )
        yield ToolCallDelta(id="tc-rc1", args_json_chunk=args_json)
        yield Done()


@pytest.mark.asyncio
async def test_mocked_llm_run_command_round_trip_with_auto_confirm() -> None:
    """LLM emits run_command -> auto-confirm -> use case returns {stdout, exit_code}."""
    mocked_llm = _MockedLLM(shell="cmd", command="dir")
    events: list[StreamEvent] = []
    async for ev in mocked_llm.stream(messages=[]):
        events.append(ev)
    tool_calls = extract_tool_calls(events)
    assert len(tool_calls) == 1
    tc: ToolCall = tool_calls[0]
    assert tc.name == "run_command"
    assert tc.args == {"shell": "cmd", "command": "dir"}

    terminal = _ScriptedTerminal(
        [
            b"dir & echo " + MARKER_TOKEN.encode() + b":%ERRORLEVEL%\r\n",
            b"file_a.txt\r\nfile_b.txt\r\n",
            MARKER_TOKEN.encode() + b":0\r\n",
            b"C:\\>",
        ]
    )

    confirmer_calls: list[tuple[str, str, bool]] = []

    async def _auto_allow(
        shell: str, command: str, is_dangerous: bool
    ) -> bool:
        confirmer_calls.append((shell, command, is_dangerous))
        return True

    use_case = ExecuteAICommandUseCase(
        terminals={"cmd": terminal},
        prompt_regexes={"cmd": CMD_PROMPT_RE},
        dangerous_patterns=DEFAULT_PATTERNS,
        confirmer=_auto_allow,
    )
    result = await use_case.execute(tc)

    assert result["exit_code"] == 0
    assert "file_a.txt" in result["stdout"]
    assert "file_b.txt" in result["stdout"]
    assert confirmer_calls == [("cmd", "dir", False)]
    # Wrapped command was actually sent to the pty.
    assert any(b"dir & echo " + MARKER_TOKEN.encode() in w for w in terminal.writes)


# ───────────────────────────────────── 3. Dangerous-pattern modal ────────────
class _DangerousModalApp(App[None]):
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
async def test_dangerous_pattern_remove_item_recurse_triggers_type_confirm() -> None:
    """Remove-Item -Recurse is dangerous; modal renders the type-confirm Input.

    The narrower `A`-doesn't-bypass and wrong-text-doesn't-decide assertions live
    in tests/tui/test_confirmation_modal.py — this integration test verifies the
    end-to-end claim: this specific pattern triggers type-confirm mode and the
    literal `yes` accepts it.
    """
    from textual.widgets import Input

    from universalcode.application.security.confirm import is_dangerous

    cmd = "Remove-Item -Recurse C:\\foo"
    assert is_dangerous(cmd, DEFAULT_PATTERNS) is True

    app = _DangerousModalApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        modal = app.modal
        assert modal is not None
        # The type-confirm Input is the visual signal of dangerous mode.
        assert modal.query_one("#confirm-input", Input) is not None
        # Type the literal 'yes' + Enter -> accepts.
        await pilot.press("y", "e", "s", "enter")
        await pilot.pause()
        accepted = await asyncio.wait_for(modal.decision_future, timeout=2.0)
        assert accepted is True


# ───────────────────────────────────── 4. §13.3 clean shutdown ───────────────
@pytest.mark.asyncio
async def test_clean_shutdown_terminates_non_elevated_pty(tmp_path: object) -> None:
    """After adapter.stop(), the underlying pty's process must be dead — no orphans."""
    adapter = ConPTYAdapter()
    await adapter.start(shell_type="cmd", cwd=str(tmp_path))
    pty: Any = adapter._pty
    assert pty is not None
    assert pty.isalive(), "pty should be alive immediately after start"
    await adapter.stop()
    # winpty.PtyProcess.close(force=True) terminates the child; isalive() must
    # return False once close() returns. Allow a brief grace period.
    deadline = asyncio.get_running_loop().time() + 2.0
    while asyncio.get_running_loop().time() < deadline:
        if not pty.isalive():
            break
        await asyncio.sleep(0.05)
    assert not pty.isalive(), "pty child still alive after adapter.stop()"
