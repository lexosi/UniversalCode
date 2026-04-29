from __future__ import annotations

import asyncio

from textual.containers import Vertical
from textual.events import Key, Resize
from textual.message import Message
from textual.widgets import RichLog

from universalcode.adapters.terminal.conpty_adapter import ConPTYAdapter


class TerminalPanel(Vertical):
    """Widget that embeds an interactive shell via ConPTY.

    Forwards keystrokes to the pty and renders pty output in a RichLog.
    """

    can_focus = True

    class OutputUpdated(Message):
        """Fired when the terminal output changes."""

    def __init__(self, shell: str, cwd: str) -> None:
        super().__init__()
        self._shell = shell
        self._cwd = cwd
        self._pty = ConPTYAdapter()

    def compose(self) -> ...:
        from textual.widgets import RichLog
        self._log = RichLog(highlight=False, markup=False, wrap=True)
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
                self._log.write(text)
                self.post_message(self.OutputUpdated())
        except asyncio.CancelledError:
            pass
        except Exception:
            # log
            pass

    async def on_unmount(self) -> None:
        if hasattr(self, "_reader_task"):
            self._reader_task.cancel()
        await self._pty.stop()

    async def on_resize(self, event: Resize) -> None:
        rows = self._log.size.height or 24
        cols = self._log.size.width or 80
        await self._pty.set_winsize(rows, cols)

    async def on_key(self, event: Key) -> None:
        data: bytes | None = None
        if event.key == "enter":
            data = b"\r"
        elif event.key == "backspace":
            data = b"\x7f"
        elif event.key == "space":
            data = b" "
        elif event.character:
            data = event.character.encode("utf-8")
        if data is not None:
            await self._pty.write(data)
        event.stop()
