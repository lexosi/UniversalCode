from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime
from typing import Literal

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.events import Key, Resize
from textual.message import Message

from universalcode.domain.terminal import CommandCapture
from universalcode.ports.terminal_port import TerminalPort
from universalcode.tui.widgets.selectable_rich_log import SelectableRichLog

logger = logging.getLogger(__name__)

# CSI escapes (\x1b[...) and OSC sequences (\x1b]...\x07). Strips colours and
# cursor-movement codes so prompt regexes and command-echo stripping run on
# plain text, regardless of how the shell decorated its output.
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")


def _normalise_for_capture(text: str) -> str:
    """Strip ANSI escapes and normalise CRLF/CR line endings to LF.

    Used on every chunk that feeds the capture buffer so the prompt regex
    (line-anchored, LF-aware) matches reliably and ``_clean_output`` can
    compare the echoed-command line against the stored command without
    interference from colour codes or Windows line endings.
    """
    plain = _ANSI_RE.sub("", text)
    return plain.replace("\r\n", "\n").replace("\r", "\n")


class TerminalPanel(Vertical):
    """Widget that embeds an interactive shell via an injected TerminalPort.

    Forwards keystrokes to the pty, renders pty output in a RichLog, and
    captures user-issued commands + their output per spec §7.5 so the Mode A
    bridge hotkey (Ctrl+Shift+L) can pull the latest capture.

    Capture is enabled only when ``prompt_regex`` is non-empty. Without a
    prompt regex the algorithm cannot detect the end of a command's output
    and is therefore disabled (the panel still renders pty IO).
    """

    can_focus = True

    class OutputUpdated(Message):
        """Fired when the terminal output changes."""

    class CommandCaptured(Message):
        """Posted when a user-typed command + its output is captured."""

        def __init__(self, capture: CommandCapture) -> None:
            super().__init__()
            self.capture = capture

    def __init__(
        self,
        terminal: TerminalPort,
        shell: Literal["powershell", "cmd"],
        cwd: str,
        prompt_regex: str = "",
        capture_timeout_s: float = 30.0,
    ) -> None:
        super().__init__()
        self._shell: Literal["powershell", "cmd"] = shell
        self._cwd = cwd
        self._pty: TerminalPort = terminal
        self._prompt_pattern: re.Pattern[str] | None = (
            re.compile(prompt_regex, re.MULTILINE) if prompt_regex else None
        )
        self._capture_timeout_s = capture_timeout_s

        # Capture state.
        self._command_buffer = bytearray()
        self._capturing = False
        self._pending_command = ""
        self._output_buffer = ""
        self._last_capture: CommandCapture | None = None
        self._capture_timeout_task: asyncio.Task[None] | None = None
        self._resize_task: asyncio.Task[None] | None = None
        self._pending_size: tuple[int, int] | None = None

    @property
    def shell(self) -> Literal["powershell", "cmd"]:
        return self._shell

    @property
    def last_capture(self) -> CommandCapture | None:
        return self._last_capture

    @property
    def selection_text(self) -> str:
        """Plain text of the current mouse selection in the terminal output."""
        if not hasattr(self, "_log"):
            return ""
        return self._log.selection_text

    def compose(self) -> ComposeResult:
        self._log = SelectableRichLog(highlight=False, markup=False, wrap=True)
        yield self._log

    async def on_mount(self) -> None:
        await self._pty.start(shell_type=self._shell, cwd=self._cwd)
        self._reader_task = asyncio.create_task(self._read_pty())

    async def _read_pty(self) -> None:
        try:
            while True:
                data = await self._pty.read(4096)
                if not data:
                    await asyncio.sleep(0.05)
                    continue
                text = data.decode("utf-8", errors="replace")
                # Render the original (with ANSI / CR) so colours survive in
                # the visual log; capture sees a plain-text + LF-only copy.
                self._log.write(text)
                if self._capturing:
                    self._output_buffer += _normalise_for_capture(text)
                    self._check_for_prompt_match()
                self.post_message(self.OutputUpdated())
        except asyncio.CancelledError:
            pass
        except Exception:
            # Reader loop crashed. Log with traceback but do not propagate:
            # a failed pty reader must not tear down the whole App.
            logger.exception("terminal read loop failed")

    async def on_unmount(self) -> None:
        if hasattr(self, "_reader_task"):
            self._reader_task.cancel()
        if self._capture_timeout_task is not None:
            self._capture_timeout_task.cancel()
        if self._resize_task is not None:
            self._resize_task.cancel()
        await self._pty.stop()

    async def on_resize(self, event: Resize) -> None:
        size = self.content_size
        if size.height <= 0 or size.width <= 0:
            return
        self._pending_size = (size.height, size.width)
        if self._resize_task is not None and not self._resize_task.done():
            self._resize_task.cancel()
        self._resize_task = asyncio.create_task(self._apply_resize_debounced())

    async def _apply_resize_debounced(self) -> None:
        try:
            await asyncio.sleep(0.15)
            if self._pending_size is None:
                return
            rows, cols = self._pending_size
            try:
                await self._pty.set_winsize(rows, cols)
            except Exception:
                pass
        except asyncio.CancelledError:
            pass

    async def on_key(self, event: Key) -> None:
        data: bytes | None = None
        if event.key == "enter":
            data = b"\r"
            command = self._command_buffer.decode("utf-8", errors="replace")
            self._command_buffer = bytearray()
            self._start_capture(command)
        elif event.key == "backspace":
            data = b"\x7f"
            if self._command_buffer:
                self._command_buffer.pop()
        elif event.key == "space":
            data = b" "
            self._command_buffer.append(0x20)
        elif event.character:
            data = event.character.encode("utf-8")
            self._command_buffer.extend(data)
        if data is not None:
            await self._pty.write(data)
            # Only consume keys we actually forwarded to the pty. Modifier
            # combos (Ctrl+Shift+L, etc.) must bubble up so app-level BINDINGS
            # can fire while a terminal pane has focus.
            event.stop()

    # ---------------------------------------------------------- capture state

    def _start_capture(self, command: str) -> None:
        if self._prompt_pattern is None:
            return  # capture disabled (no prompt regex configured)
        if self._capture_timeout_task is not None:
            self._capture_timeout_task.cancel()
        self._capturing = True
        self._pending_command = command
        self._output_buffer = ""
        self._capture_timeout_task = asyncio.create_task(
            self._capture_timeout_watcher()
        )

    async def _capture_timeout_watcher(self) -> None:
        try:
            await asyncio.sleep(self._capture_timeout_s)
            if self._capturing:
                self._abandon_capture()
        except asyncio.CancelledError:
            pass

    def _abandon_capture(self) -> None:
        self._capturing = False
        self._pending_command = ""
        self._output_buffer = ""
        self._capture_timeout_task = None

    def _check_for_prompt_match(self) -> None:
        if not self._capturing or self._prompt_pattern is None:
            return
        matches = list(self._prompt_pattern.finditer(self._output_buffer))
        if not matches:
            return
        match = matches[-1]
        raw = self._output_buffer[: match.start()]
        output = self._clean_output(raw, self._pending_command)
        captured = CommandCapture(
            shell=self._shell,
            command=self._pending_command,
            output=output,
            exit_code=None,
            captured_at=datetime.now(UTC).isoformat(),
            initiated_by="user",
        )
        self._last_capture = captured
        self._capturing = False
        self._pending_command = ""
        self._output_buffer = ""
        if self._capture_timeout_task is not None:
            self._capture_timeout_task.cancel()
            self._capture_timeout_task = None
        self.post_message(self.CommandCaptured(captured))

    @staticmethod
    def _clean_output(raw: str, command: str) -> str:
        """Drop a leading echoed-command line from *raw*, if present."""
        lines = raw.splitlines()
        while lines and lines[0].strip() == "":
            lines.pop(0)
        if lines and command and lines[0].strip() == command.strip():
            lines.pop(0)
        return "\n".join(lines).rstrip("\r\n ")
