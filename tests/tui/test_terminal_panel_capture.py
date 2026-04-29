"""Tests for TerminalPanel's §7.5 capture algorithm.

Uses a scripted ``TerminalPort`` stand-in (no real ConPTY / no UAC) so the
tests run on any machine. Two cases:

* Happy path — user types a command, scripted output ends with a prompt
  match, ``last_capture`` is populated.
* Timeout — output never includes a prompt match; capture is abandoned
  within ``capture_timeout_s`` and ``last_capture`` stays ``None``.
"""

from __future__ import annotations

import asyncio
from typing import Literal

import pytest
from textual.app import App, ComposeResult

from universalcode.ports.terminal_port import TerminalPort
from universalcode.tui.widgets.terminal_panel import TerminalPanel

CMD_PROMPT_RE = r"^[A-Za-z]:\\.*?>$"


class _ScriptedTerminal(TerminalPort):
    """Returns queued chunks from read; records writes."""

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

    def queue(self, data: bytes) -> None:
        self._queue.append(data)


class _Host(App[None]):
    def __init__(self, panel: TerminalPanel) -> None:
        super().__init__()
        self._panel = panel

    def compose(self) -> ComposeResult:
        yield self._panel


@pytest.mark.asyncio
async def test_capture_happy_path_extracts_command_and_output() -> None:
    """User types `echo hello` + Enter; scripted output contains a prompt match."""
    term = _ScriptedTerminal()
    panel = TerminalPanel(
        terminal=term,
        shell="cmd",
        cwd=".",
        prompt_regex=CMD_PROMPT_RE,
        capture_timeout_s=2.0,
    )
    app = _Host(panel)
    async with app.run_test() as pilot:
        panel.focus()
        await pilot.pause()

        for ch in "echo hello":
            await pilot.press(ch)
        await pilot.press("enter")
        await pilot.pause()

        # Feed the scripted output: echoed cmd, output, then a fresh prompt
        # on a new line. Use LF-only line endings — the spec's CMD prompt
        # regex (^[A-Za-z]:\\.*?>$) is line-anchored and `$` matches before
        # `\n`, not before `\r\n`. Production pty output handling of CR is
        # tracked separately in docs/security_model.md.
        term.queue(b"echo hello\nhello\n")
        term.queue(b"C:\\>\n")

        deadline = asyncio.get_running_loop().time() + 3.0
        while asyncio.get_running_loop().time() < deadline:
            if panel.last_capture is not None:
                break
            await pilot.pause()
            await asyncio.sleep(0.05)

        assert panel.last_capture is not None
        assert panel.last_capture.shell == "cmd"
        assert panel.last_capture.command == "echo hello"
        assert "hello" in panel.last_capture.output
        # Echoed-command line was stripped; the cleaned output should not
        # repeat the command on the first line.
        assert not panel.last_capture.output.startswith("echo hello")
        assert panel.last_capture.initiated_by == "user"


@pytest.mark.asyncio
async def test_capture_handles_crlf_line_endings() -> None:
    """CRLF-terminated output must satisfy the LF-anchored prompt regex.

    Real ConPTY emits \\r\\n; without normalisation the trailing \\r before \\n
    pushes the line content past the regex's `>$` anchor and capture hangs.
    """
    term = _ScriptedTerminal()
    panel = TerminalPanel(
        terminal=term,
        shell="cmd",
        cwd=".",
        prompt_regex=CMD_PROMPT_RE,
        capture_timeout_s=2.0,
    )
    app = _Host(panel)
    async with app.run_test() as pilot:
        panel.focus()
        await pilot.pause()

        for ch in "echo crlf":
            await pilot.press(ch)
        await pilot.press("enter")
        await pilot.pause()

        # Real ConPTY emits CRLF.
        term.queue(b"echo crlf\r\ncrlf\r\n")
        term.queue(b"C:\\>\r\n")

        deadline = asyncio.get_running_loop().time() + 3.0
        while asyncio.get_running_loop().time() < deadline:
            if panel.last_capture is not None:
                break
            await pilot.pause()
            await asyncio.sleep(0.05)

        assert panel.last_capture is not None
        assert panel.last_capture.command == "echo crlf"
        assert "crlf" in panel.last_capture.output
        assert not panel.last_capture.output.startswith("echo crlf")


@pytest.mark.asyncio
async def test_capture_strips_ansi_decorated_command_echo() -> None:
    """ANSI-coloured echo of the command line must not leak into the output."""
    term = _ScriptedTerminal()
    panel = TerminalPanel(
        terminal=term,
        shell="cmd",
        cwd=".",
        prompt_regex=CMD_PROMPT_RE,
        capture_timeout_s=2.0,
    )
    app = _Host(panel)
    async with app.run_test() as pilot:
        panel.focus()
        await pilot.pause()

        for ch in "echo color":
            await pilot.press(ch)
        await pilot.press("enter")
        await pilot.pause()

        # Echoed command line wrapped in green-fg / reset CSI codes.
        term.queue(b"\x1b[32mecho color\x1b[0m\ncolor\n")
        term.queue(b"C:\\>\n")

        deadline = asyncio.get_running_loop().time() + 3.0
        while asyncio.get_running_loop().time() < deadline:
            if panel.last_capture is not None:
                break
            await pilot.pause()
            await asyncio.sleep(0.05)

        assert panel.last_capture is not None
        assert panel.last_capture.command == "echo color"
        # The plain-text "color" must remain; the echoed command line must
        # be stripped, and no escape bytes may survive.
        out = panel.last_capture.output
        assert "color" in out
        assert "echo color" not in out
        assert "\x1b" not in out


@pytest.mark.asyncio
async def test_capture_timeout_when_prompt_never_matches() -> None:
    """If no prompt match arrives, capture must abandon within capture_timeout_s."""
    term = _ScriptedTerminal()
    panel = TerminalPanel(
        terminal=term,
        shell="cmd",
        cwd=".",
        prompt_regex=CMD_PROMPT_RE,
        capture_timeout_s=0.3,
    )
    app = _Host(panel)
    async with app.run_test() as pilot:
        panel.focus()
        await pilot.pause()

        for ch in "frozen":
            await pilot.press(ch)
        await pilot.press("enter")
        await pilot.pause()

        # Output that never satisfies the prompt regex.
        term.queue(b"frozen\r\nstill running...\r\n")
        # Wait past the timeout window plus a small grace.
        await asyncio.sleep(0.6)
        await pilot.pause()

        assert panel.last_capture is None
        # And the panel must not still be in capturing state; the next
        # Enter would otherwise dovetail with the abandoned buffer.
        assert panel._capturing is False
