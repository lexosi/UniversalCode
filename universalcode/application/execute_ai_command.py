"""Use case: execute an AI-initiated `run_command` tool call.

Pipeline:

1. Validate args (`shell` is a known terminal key, `command` is single-line + balanced quotes).
2. Run the dangerous-pattern check (`application.security.confirm.is_dangerous`).
3. Ask the injected confirmer (UI modal in production, fake in tests) to allow/reject.
4. If allowed: wrap the command with a marker echo, write to the chosen terminal,
   read pty output until the marker line is observed (or `capture_timeout_s`).
5. Extract `stdout` and `exit_code` from the captured buffer; return as a dict.

Error returns shape: `{"stdout": "", "exit_code": -1, "error": "<reason>"}`.
Success returns shape: `{"stdout": "<text>", "exit_code": <int>}`.

The use case has zero framework imports — it talks only to the injected
`TerminalPort`s and a confirmer callback.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from universalcode.application.security.confirm import is_dangerous
from universalcode.domain.tool import ToolCall
from universalcode.ports.terminal_port import TerminalPort

ConfirmerCallback = Callable[[str, str, bool], Awaitable[bool]]

MARKER_TOKEN = "__UC_EXIT__"
DEFAULT_CAPTURE_TIMEOUT_S = 30.0
READ_CHUNK_SIZE = 4096
READ_POLL_S = 0.05


class ToolArgError(ValueError):
    """Invalid args from the AI; the caller turns it into a tool-result error."""


def _wrap_command(shell: str, command: str) -> str:
    """Append a marker echo so the exit code is recoverable from stdout."""
    if shell == "powershell":
        return f'{command} ; Write-Host "{MARKER_TOKEN}:$LASTEXITCODE"'
    return f"{command} & echo {MARKER_TOKEN}:%ERRORLEVEL%"


def _quotes_balanced(command: str) -> bool:
    """Tolerant double/single quote balance with backslash escape awareness."""
    in_single = False
    in_double = False
    i = 0
    n = len(command)
    while i < n:
        c = command[i]
        if c == "\\" and i + 1 < n:
            i += 2
            continue
        if c == '"' and not in_single:
            in_double = not in_double
        elif c == "'" and not in_double:
            in_single = not in_single
        i += 1
    return not in_single and not in_double


class CommandCapture:
    """Buffer pty bytes; classify when the marker line is present; produce result."""

    def __init__(self, prompt_regex: str) -> None:
        self._prompt_pattern = re.compile(prompt_regex, re.MULTILINE) if prompt_regex else None
        self._exit_pattern = re.compile(rf"{re.escape(MARKER_TOKEN)}:(-?\d+)")
        self._template_pattern = re.compile(
            rf"{re.escape(MARKER_TOKEN)}:(?:%ERRORLEVEL%|\$LASTEXITCODE)"
        )
        self._buffer = bytearray()

    def feed(self, chunk: bytes) -> None:
        self._buffer.extend(chunk)

    @property
    def text(self) -> str:
        return self._buffer.decode("utf-8", errors="replace")

    def is_complete(self) -> bool:
        """Marker line with a literal integer is the unambiguous done-signal."""
        return self._exit_pattern.search(self.text) is not None

    def result(self) -> tuple[str, int]:
        text = self.text
        match = self._exit_pattern.search(text)
        if match is None:
            return self._clean_stdout(text), -1
        exit_code = int(match.group(1))
        # Drop everything from the start of the marker's line onward.
        before_marker = text[: match.start()]
        line_start = before_marker.rfind("\n") + 1
        body = before_marker[:line_start]
        return self._clean_stdout(body), exit_code

    def _clean_stdout(self, text: str) -> str:
        """Drop the echoed wrapped-command line that contains the marker template."""
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if self._template_pattern.search(line):
                lines = lines[i + 1 :]
                break
        return "\n".join(lines).rstrip("\r\n ")


class ExecuteAICommandUseCase:
    """Run an AI-requested shell command through the confirmation gate + terminal."""

    def __init__(
        self,
        terminals: Mapping[str, TerminalPort],
        prompt_regexes: Mapping[str, str],
        dangerous_patterns: Sequence[str],
        confirmer: ConfirmerCallback,
        capture_timeout_s: float = DEFAULT_CAPTURE_TIMEOUT_S,
    ) -> None:
        self._terminals: dict[str, TerminalPort] = dict(terminals)
        self._prompt_regexes: dict[str, str] = dict(prompt_regexes)
        self._dangerous_patterns: list[str] = list(dangerous_patterns)
        self._confirmer = confirmer
        self._capture_timeout_s = capture_timeout_s

    async def execute(self, tool_call: ToolCall) -> dict[str, Any]:
        try:
            shell, command = self._validate_args(tool_call.args)
        except ToolArgError as exc:
            return {"stdout": "", "exit_code": -1, "error": str(exc)}

        terminal = self._terminals[shell]
        dangerous = is_dangerous(command, self._dangerous_patterns)

        approved = await self._confirmer(shell, command, dangerous)
        if not approved:
            return {"stdout": "", "exit_code": -1, "error": "rejected_by_user"}

        wrapped = _wrap_command(shell, command)
        await terminal.write(wrapped.encode("utf-8") + b"\r")

        capture = CommandCapture(self._prompt_regexes.get(shell, ""))
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._capture_timeout_s
        while loop.time() < deadline:
            chunk = await terminal.read(READ_CHUNK_SIZE)
            if chunk:
                capture.feed(chunk)
                if capture.is_complete():
                    stdout, exit_code = capture.result()
                    return {"stdout": stdout, "exit_code": exit_code}
            else:
                await asyncio.sleep(READ_POLL_S)

        partial_stdout, exit_code = capture.result()
        return {
            "stdout": partial_stdout,
            "exit_code": exit_code,
            "error": "capture_timeout",
        }

    def _validate_args(self, args: dict[str, Any]) -> tuple[str, str]:
        shell = args.get("shell")
        command = args.get("command")
        if not isinstance(shell, str):
            raise ToolArgError(
                "Missing or invalid 'shell' argument; expected a string."
            )
        if not isinstance(command, str):
            raise ToolArgError(
                "Missing or invalid 'command' argument; expected a string."
            )
        if shell not in self._terminals:
            allowed = ", ".join(sorted(self._terminals.keys())) or "(none)"
            raise ToolArgError(
                f"Unknown shell {shell!r}. Allowed: {allowed}."
            )
        if "\n" in command or "\r" in command:
            raise ToolArgError(
                "Multi-line commands are not supported in v0.1; "
                "submit a single-line command."
            )
        if not _quotes_balanced(command):
            raise ToolArgError(
                "Command has unbalanced quotes; refusing to execute."
            )
        return shell, command
