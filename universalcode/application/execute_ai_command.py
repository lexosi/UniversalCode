from __future__ import annotations

from typing import Any

from universalcode.domain.tool import ToolCall
from universalcode.ports.terminal_port import TerminalPort


class ExecuteAICommandUseCase:
    """Orchestrate executing an AI‑requested shell command and returning a tool result.

    In v0.1 this is a minimal implementation: it writes the command to the
    terminal port and returns a stub `stdout` / `exit_code`.  Real prompt‑based
    output capture and the confirmation gate will be added in a later step.
    """

    def __init__(self, terminal: TerminalPort) -> None:
        self._terminal = terminal

    async def execute(self, tool_call: ToolCall) -> dict[str, Any]:
        args = tool_call.args
        shell: str = args["shell"]            # "powershell" | "cmd"
        command: str = args["command"]

        # 1. Write the command (including a trailing newline) to the pty stdin
        await self._terminal.write(command.encode("utf-8") + b"\r")

        # 2. For now return a dummy result; actual capture will be added later.
        return {"stdout": "executed", "exit_code": 0}
