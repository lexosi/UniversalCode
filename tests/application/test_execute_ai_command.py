from __future__ import annotations

import pytest

from universalcode.application.execute_ai_command import ExecuteAICommandUseCase
from universalcode.domain.tool import ToolCall
from universalcode.ports.terminal_port import TerminalPort


class _RecordingTerminal(TerminalPort):
    """Terminal stub that records writes so we can assert the command was sent."""

    def __init__(self) -> None:
        self.writes: list[bytes] = []

    async def start(self, shell_type: str, cwd: str) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def write(self, data: bytes) -> None:
        self.writes.append(data)

    async def read(self, size: int) -> bytes:
        return b""

    async def set_winsize(self, rows: int, cols: int) -> None:
        pass


@pytest.mark.asyncio
async def test_execute_command_writes_to_terminal() -> None:
    terminal = _RecordingTerminal()
    use_case = ExecuteAICommandUseCase(terminal)

    call = ToolCall(id="c1", name="run_command", args={"shell": "powershell", "command": "dir"})
    result = await use_case.execute(call)

    assert result["exit_code"] == 0
    assert any(b"dir\r" in chunk for chunk in terminal.writes)
    assert result["stdout"] == "executed"
