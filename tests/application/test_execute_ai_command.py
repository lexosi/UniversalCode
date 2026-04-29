from __future__ import annotations

import asyncio

import pytest

from universalcode.application.execute_ai_command import (
    MARKER_TOKEN,
    CommandCapture,
    ExecuteAICommandUseCase,
)
from universalcode.domain.tool import ToolCall
from universalcode.ports.terminal_port import TerminalPort

CMD_PROMPT_RE = r"^[A-Za-z]:\\.*?>$"
PS_PROMPT_RE = r"^PS [A-Za-z]:\\.*?> $"

DEFAULT_PATTERNS = [r"\brm\s+-rf", r"Remove-Item.*-Recurse"]


# ─────────────────────────────────────── test doubles ────────────────────────
class _ScriptedTerminal(TerminalPort):
    """Terminal that returns pre-canned chunks from a script and records writes."""

    def __init__(self, script: list[bytes] | None = None) -> None:
        self._script: list[bytes] = list(script or [])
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


def _allow_confirmer_factory() -> tuple[
    list[tuple[str, str, bool]],
    object,
]:
    seen: list[tuple[str, str, bool]] = []

    async def _confirm(shell: str, command: str, is_dangerous: bool) -> bool:
        seen.append((shell, command, is_dangerous))
        return True

    return seen, _confirm


def _reject_confirmer_factory() -> tuple[
    list[tuple[str, str, bool]],
    object,
]:
    seen: list[tuple[str, str, bool]] = []

    async def _confirm(shell: str, command: str, is_dangerous: bool) -> bool:
        seen.append((shell, command, is_dangerous))
        return False

    return seen, _confirm


# ─────────────────────────────────────── CommandCapture ──────────────────────
def test_command_capture_extracts_stdout_and_exit_code() -> None:
    cap = CommandCapture(CMD_PROMPT_RE)
    cap.feed(b"dir & echo " + MARKER_TOKEN.encode() + b":%ERRORLEVEL%\r\n")
    cap.feed(b"hello\r\n")
    cap.feed(b"" + MARKER_TOKEN.encode() + b":0\r\n")
    cap.feed(b"C:\\foo>")
    assert cap.is_complete()
    stdout, exit_code = cap.result()
    assert stdout == "hello"
    assert exit_code == 0


def test_command_capture_preserves_negative_exit_code() -> None:
    cap = CommandCapture(CMD_PROMPT_RE)
    cap.feed(b"x & echo " + MARKER_TOKEN.encode() + b":%ERRORLEVEL%\r\n")
    cap.feed(b"oops\r\n")
    cap.feed(MARKER_TOKEN.encode() + b":-1\r\n")
    cap.feed(b"C:\\foo>")
    assert cap.is_complete()
    stdout, exit_code = cap.result()
    assert stdout == "oops"
    assert exit_code == -1


def test_command_capture_template_alone_is_not_complete() -> None:
    """The echoed wrapped command (template variable) must not satisfy is_complete."""
    cap = CommandCapture(CMD_PROMPT_RE)
    cap.feed(b"dir & echo " + MARKER_TOKEN.encode() + b":%ERRORLEVEL%\r\n")
    assert not cap.is_complete()


# ─────────────────────────────────────── happy path ──────────────────────────
@pytest.mark.asyncio
async def test_happy_path_cmd_returns_stdout_and_zero_exit() -> None:
    terminal = _ScriptedTerminal(
        [
            b"dir & echo " + MARKER_TOKEN.encode() + b":%ERRORLEVEL%\r\n",
            b"hello\r\n",
            MARKER_TOKEN.encode() + b":0\r\n",
            b"C:\\foo>",
        ]
    )
    seen, confirmer = _allow_confirmer_factory()
    use_case = ExecuteAICommandUseCase(
        terminals={"cmd": terminal},
        prompt_regexes={"cmd": CMD_PROMPT_RE},
        dangerous_patterns=DEFAULT_PATTERNS,
        confirmer=confirmer,  # type: ignore[arg-type]
    )

    call = ToolCall(id="c1", name="run_command", args={"shell": "cmd", "command": "dir"})
    result = await use_case.execute(call)

    assert result == {"stdout": "hello", "exit_code": 0}
    assert seen == [("cmd", "dir", False)]
    # Wrapped command was written to the pty.
    assert any(b"dir & echo " + MARKER_TOKEN.encode() in w for w in terminal.writes)


@pytest.mark.asyncio
async def test_happy_path_powershell_uses_lastexitcode_marker() -> None:
    terminal = _ScriptedTerminal(
        [
            b"Get-ChildItem ; Write-Host \"" + MARKER_TOKEN.encode() + b":$LASTEXITCODE\"\r\n",
            b"file.txt\r\n",
            MARKER_TOKEN.encode() + b":0\r\n",
            b"PS C:\\foo> ",
        ]
    )
    _, confirmer = _allow_confirmer_factory()
    use_case = ExecuteAICommandUseCase(
        terminals={"powershell": terminal},
        prompt_regexes={"powershell": PS_PROMPT_RE},
        dangerous_patterns=DEFAULT_PATTERNS,
        confirmer=confirmer,  # type: ignore[arg-type]
    )

    call = ToolCall(
        id="c2", name="run_command", args={"shell": "powershell", "command": "Get-ChildItem"}
    )
    result = await use_case.execute(call)
    assert result["exit_code"] == 0
    assert result["stdout"] == "file.txt"


# ─────────────────────────────────────── validation failures ─────────────────
@pytest.mark.asyncio
async def test_unknown_shell_returns_clear_error_not_keyerror() -> None:
    terminal = _ScriptedTerminal()
    _, confirmer = _allow_confirmer_factory()
    use_case = ExecuteAICommandUseCase(
        terminals={"cmd": terminal},
        prompt_regexes={"cmd": CMD_PROMPT_RE},
        dangerous_patterns=DEFAULT_PATTERNS,
        confirmer=confirmer,  # type: ignore[arg-type]
    )

    call = ToolCall(id="c3", name="run_command", args={"shell": "bash", "command": "ls"})
    result = await use_case.execute(call)

    assert result["exit_code"] == -1
    assert "Unknown shell 'bash'" in result["error"]
    assert "cmd" in result["error"]
    assert terminal.writes == []  # never wrote anything


@pytest.mark.asyncio
async def test_missing_shell_arg_returns_error() -> None:
    terminal = _ScriptedTerminal()
    _, confirmer = _allow_confirmer_factory()
    use_case = ExecuteAICommandUseCase(
        terminals={"cmd": terminal},
        prompt_regexes={"cmd": CMD_PROMPT_RE},
        dangerous_patterns=DEFAULT_PATTERNS,
        confirmer=confirmer,  # type: ignore[arg-type]
    )

    call = ToolCall(id="c4", name="run_command", args={"command": "dir"})
    result = await use_case.execute(call)
    assert result["exit_code"] == -1
    assert "shell" in result["error"]
    assert terminal.writes == []


@pytest.mark.asyncio
async def test_multiline_command_rejected_with_clear_error() -> None:
    terminal = _ScriptedTerminal()
    _, confirmer = _allow_confirmer_factory()
    use_case = ExecuteAICommandUseCase(
        terminals={"cmd": terminal},
        prompt_regexes={"cmd": CMD_PROMPT_RE},
        dangerous_patterns=DEFAULT_PATTERNS,
        confirmer=confirmer,  # type: ignore[arg-type]
    )

    call = ToolCall(
        id="c5", name="run_command", args={"shell": "cmd", "command": "dir\nwhoami"}
    )
    result = await use_case.execute(call)
    assert result["exit_code"] == -1
    assert "Multi-line" in result["error"]
    assert terminal.writes == []


@pytest.mark.asyncio
async def test_unbalanced_quotes_rejected() -> None:
    terminal = _ScriptedTerminal()
    _, confirmer = _allow_confirmer_factory()
    use_case = ExecuteAICommandUseCase(
        terminals={"cmd": terminal},
        prompt_regexes={"cmd": CMD_PROMPT_RE},
        dangerous_patterns=DEFAULT_PATTERNS,
        confirmer=confirmer,  # type: ignore[arg-type]
    )

    call = ToolCall(
        id="c6", name="run_command", args={"shell": "cmd", "command": 'echo "hi'}
    )
    result = await use_case.execute(call)
    assert result["exit_code"] == -1
    assert "quotes" in result["error"]


# ─────────────────────────────────────── confirmation gate ───────────────────
@pytest.mark.asyncio
async def test_user_rejection_aborts_execution() -> None:
    terminal = _ScriptedTerminal(
        [b"hello\r\n", MARKER_TOKEN.encode() + b":0\r\n"]
    )
    seen, confirmer = _reject_confirmer_factory()
    use_case = ExecuteAICommandUseCase(
        terminals={"cmd": terminal},
        prompt_regexes={"cmd": CMD_PROMPT_RE},
        dangerous_patterns=DEFAULT_PATTERNS,
        confirmer=confirmer,  # type: ignore[arg-type]
    )

    call = ToolCall(id="c7", name="run_command", args={"shell": "cmd", "command": "dir"})
    result = await use_case.execute(call)
    assert result == {"stdout": "", "exit_code": -1, "error": "rejected_by_user"}
    assert seen == [("cmd", "dir", False)]
    assert terminal.writes == []


@pytest.mark.asyncio
async def test_dangerous_pattern_flag_passed_to_confirmer() -> None:
    terminal = _ScriptedTerminal(
        [
            b"rm -rf /tmp & echo " + MARKER_TOKEN.encode() + b":%ERRORLEVEL%\r\n",
            MARKER_TOKEN.encode() + b":0\r\n",
            b"C:\\>",
        ]
    )
    seen, confirmer = _allow_confirmer_factory()
    use_case = ExecuteAICommandUseCase(
        terminals={"cmd": terminal},
        prompt_regexes={"cmd": CMD_PROMPT_RE},
        dangerous_patterns=DEFAULT_PATTERNS,
        confirmer=confirmer,  # type: ignore[arg-type]
    )

    call = ToolCall(
        id="c8", name="run_command", args={"shell": "cmd", "command": "rm -rf /tmp"}
    )
    result = await use_case.execute(call)
    assert seen == [("cmd", "rm -rf /tmp", True)]
    assert result["exit_code"] == 0


# ─────────────────────────────────────── timeout ─────────────────────────────
@pytest.mark.asyncio
async def test_capture_timeout_returns_error_not_hang() -> None:
    """If the marker never appears, execute() returns capture_timeout, not deadlocks."""
    terminal = _ScriptedTerminal()  # always returns b"" -> no marker
    _, confirmer = _allow_confirmer_factory()
    use_case = ExecuteAICommandUseCase(
        terminals={"cmd": terminal},
        prompt_regexes={"cmd": CMD_PROMPT_RE},
        dangerous_patterns=DEFAULT_PATTERNS,
        confirmer=confirmer,  # type: ignore[arg-type]
        capture_timeout_s=0.5,
    )

    call = ToolCall(id="c9", name="run_command", args={"shell": "cmd", "command": "wait"})
    result = await asyncio.wait_for(use_case.execute(call), timeout=3.0)
    assert result["exit_code"] == -1
    assert result["error"] == "capture_timeout"
