from __future__ import annotations

import asyncio

from universalcode.ports.terminal_port import TerminalPort


class ConPTYAdapter(TerminalPort):
    """ConPTY adapter for non‑elevated shells (winpty)."""

    def __init__(self) -> None:
        self._pty: object = None  # winpty.PtyProcess (lazy import)
        self._loop: asyncio.AbstractEventLoop | None = None

    # ───────────────────────────────────── TerminalPort ──────────────────

    async def start(self, shell_type: str, cwd: str) -> None:
        if shell_type not in ("cmd", "powershell"):
            raise ValueError(f"Unsupported shell: {shell_type}")

        # Lazy import so smoke test can be collected even if winpty is missing;
        # the test will use importorskip to avoid runtime failure.
        from winpty import PtyProcess

        exe = "cmd.exe" if shell_type == "cmd" else "powershell.exe"

        self._loop = asyncio.get_running_loop()
        self._pty = PtyProcess.spawn(
            [exe],
            cwd=cwd,
            dimensions=(24, 80),
        )
        # Give the shell time to fully initialize before accepting input.
        await asyncio.sleep(0.5)

    async def stop(self) -> None:
        if self._pty is not None:
            self._pty.close()
            self._pty = None

    async def write(self, data: bytes) -> None:
        if self._pty is not None:
            text = data.decode("utf-8")
            self._pty.write(text)

    async def read(self, size: int) -> bytes:
        if self._pty is None or self._loop is None:
            return b""
        # PtyProcess.read() is synchronous and blocks until at least one byte
        # is available – run it in a thread executor.
        result = await self._loop.run_in_executor(
            None,
            self._pty.read,
            size,
        )
        if isinstance(result, str):
            return result.encode("utf-8")
        return result

    async def set_winsize(self, rows: int, cols: int) -> None:
        if self._pty is not None:
            self._pty.setwinsize(rows, cols)
