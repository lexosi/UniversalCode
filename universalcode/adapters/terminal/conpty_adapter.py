"""ConPTY adapter for embedded terminals.

Two modes:

* Non-elevated (default): direct ``winpty.PtyProcess`` in-process. This is the
  smoke-test path covered by ``tests/adapters/test_conpty_adapter.py`` and must
  remain functionally unchanged.

* Elevated: TCP loopback bridge to ``elevated_shell_host.py`` (spec §7.2 Option
  A). The adapter binds ``127.0.0.1:<random_port>``, generates a one-time token
  with ``secrets.token_urlsafe(32)``, writes it to a single-use file under
  ``%APPDATA%\\UniversalCode\\``, invokes the helper launcher, accepts the
  helper's connection, verifies the token within ``HANDSHAKE_TIMEOUT_S``, and
  enters the framing protocol described in ``docs/elevated_shells.md``.

The helper launcher is injected so tests can stand in a non-elevated subprocess
in place of ``ShellExecuteW(verb='runas')``.
"""

from __future__ import annotations

import asyncio
import ctypes
import os
import secrets
import socket
import sys
import threading
from collections.abc import Callable
from typing import Any, Literal

from universalcode.ports.terminal_port import TerminalPort

MAX_FRAME_SIZE = 1024 * 1024  # 1 MB hard cap on payload length
HANDSHAKE_TIMEOUT_S = 4.0
TOKEN_LINE_MAX_BYTES = 256

HelperLauncher = Callable[[int, str, int, str, str], Any]


# ─────────────────────────────────────── helpers ─────────────────────────────
def _read_exact(sock: socket.socket, count: int) -> bytes:
    buf = b""
    while len(buf) < count:
        chunk = sock.recv(count - len(buf))
        if not chunk:
            raise ConnectionError("TCP read EOF")
        buf += chunk
    return buf


class _ByteStream:
    """Thread-safe byte buffer with EOF, used to deliver pty bytes to async readers."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._cond = threading.Condition()
        self._eof = False

    def feed(self, data: bytes) -> None:
        with self._cond:
            self._buf.extend(data)
            self._cond.notify_all()

    def close(self) -> None:
        with self._cond:
            self._eof = True
            self._cond.notify_all()

    def read(self, size: int, timeout: float | None = None) -> bytes:
        with self._cond:
            self._cond.wait_for(lambda: bool(self._buf) or self._eof, timeout=timeout)
            if not self._buf:
                return b""
            n = min(size, len(self._buf))
            out = bytes(self._buf[:n])
            del self._buf[:n]
            return out


def _default_helper_launcher(
    port: int,
    token_file: str,
    parent_pid: int,
    shell_type: str,
    cwd: str,
) -> None:
    """Production launcher: ShellExecuteW with verb 'runas' to trigger UAC.

    Tests must inject their own launcher; this path requires UAC and is
    therefore excluded from the automated test suite (see manual QA in phase 5).
    """
    helper_path = os.path.join(os.path.dirname(__file__), "elevated_shell_host.py")
    python_exe = sys.executable

    args = (
        f'"{helper_path}" '
        f"--port {port} "
        f"--pid {parent_pid} "
        f'--token-file "{token_file}" '
        f"--shell {shell_type} "
        f'--cwd "{cwd}"'
    )

    SW_HIDE = 0
    result = ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        python_exe,
        args,
        None,
        SW_HIDE,
    )
    if int(result) <= 32:
        raise OSError(f"ShellExecuteW failed: {int(result)}")


# ─────────────────────────────────────── adapter ─────────────────────────────
class ConPTYAdapter(TerminalPort):
    """ConPTY adapter for non-elevated and elevated (TCP bridge) shells."""

    def __init__(
        self,
        elevated: bool = False,
        helper_launcher: HelperLauncher | None = None,
    ) -> None:
        self._elevated = elevated
        self._helper_launcher = helper_launcher or _default_helper_launcher

        # Non-elevated state
        self._pty: object = None  # winpty.PtyProcess (lazy import)

        # Elevated state
        self._listener: socket.socket | None = None
        self._sock: socket.socket | None = None
        self._stream: _ByteStream | None = None
        self._reader_thread: threading.Thread | None = None
        self._reader_stop = threading.Event()
        self._token_file: str | None = None
        self._port: int | None = None

        self._loop: asyncio.AbstractEventLoop | None = None

    # ───────────────────────────────────── TerminalPort ──────────────────────
    async def start(self, shell_type: Literal["powershell", "cmd"], cwd: str) -> None:
        if shell_type not in ("cmd", "powershell"):
            raise ValueError(f"Unsupported shell: {shell_type}")
        self._loop = asyncio.get_running_loop()
        if self._elevated:
            await self._start_elevated(shell_type, cwd)
        else:
            await self._start_local(shell_type, cwd)

    async def stop(self) -> None:
        if self._elevated:
            await self._stop_elevated()
        else:
            await self._stop_local()

    async def write(self, data: bytes) -> None:
        if self._elevated:
            await self._write_elevated(data)
        else:
            await self._write_local(data)

    async def read(self, size: int) -> bytes:
        if self._elevated:
            return await self._read_elevated(size)
        return await self._read_local(size)

    async def set_winsize(self, rows: int, cols: int) -> None:
        if self._elevated:
            await self._setwinsize_elevated(rows, cols)
        else:
            await self._setwinsize_local(rows, cols)

    # ───────────────────────────────────── non-elevated path ─────────────────
    async def _start_local(self, shell_type: str, cwd: str) -> None:
        from winpty import PtyProcess  # type: ignore[import-untyped]

        exe = "cmd.exe" if shell_type == "cmd" else "powershell.exe"
        self._pty = PtyProcess.spawn([exe], cwd=cwd, dimensions=(24, 80))
        await asyncio.sleep(0.5)

    async def _stop_local(self) -> None:
        if self._pty is not None:
            self._pty.close(force=True)  # type: ignore[attr-defined]
            self._pty = None

    async def _write_local(self, data: bytes) -> None:
        if self._pty is not None:
            text = data.decode("utf-8")
            self._pty.write(text)  # type: ignore[attr-defined]

    async def _read_local(self, size: int) -> bytes:
        if self._pty is None or self._loop is None:
            return b""
        result = await self._loop.run_in_executor(
            None,
            self._pty.read,  # type: ignore[attr-defined]
            size,
        )
        if isinstance(result, str):
            return result.encode("utf-8")
        return result  # type: ignore[no-any-return]

    async def _setwinsize_local(self, rows: int, cols: int) -> None:
        if self._pty is not None:
            self._pty.setwinsize(rows, cols)  # type: ignore[attr-defined]

    # ───────────────────────────────────── elevated path ─────────────────────
    async def _start_elevated(self, shell_type: str, cwd: str) -> None:
        assert self._loop is not None

        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(HANDSHAKE_TIMEOUT_S)
        port = listener.getsockname()[1]
        self._listener = listener
        self._port = port

        token = secrets.token_urlsafe(32)

        appdata = os.path.join(os.environ["APPDATA"], "UniversalCode")
        os.makedirs(appdata, exist_ok=True)
        token_file = os.path.join(appdata, f"token_{port}.tmp")
        with open(token_file, "w", encoding="utf-8") as fh:
            fh.write(token)
            fh.flush()
            os.fsync(fh.fileno())
        self._token_file = token_file

        parent_pid = os.getpid()

        def _accept_and_authenticate() -> socket.socket:
            try:
                self._helper_launcher(port, token_file, parent_pid, shell_type, cwd)
            except Exception:
                self._cleanup_token_file()
                raise

            try:
                conn, _addr = listener.accept()
            except TimeoutError as exc:
                self._cleanup_token_file()
                raise TimeoutError(
                    f"Helper did not connect within {HANDSHAKE_TIMEOUT_S}s"
                ) from exc

            conn.settimeout(HANDSHAKE_TIMEOUT_S)
            try:
                # Read 1 byte at a time so we never consume past the trailing
                # newline into the post-auth framing stream.
                received = b""
                while not received.endswith(b"\n"):
                    chunk = conn.recv(1)
                    if not chunk:
                        conn.close()
                        raise ConnectionError("Helper closed before sending token")
                    received += chunk
                    if len(received) > TOKEN_LINE_MAX_BYTES:
                        conn.close()
                        raise PermissionError("Token line exceeded maximum length")
                received_token = received.rstrip(b"\n").decode("ascii", errors="replace")
                if not secrets.compare_digest(received_token, token):
                    conn.close()
                    raise PermissionError("Token mismatch")
            except Exception:
                self._cleanup_token_file()
                raise

            conn.settimeout(None)
            return conn

        try:
            sock = await self._loop.run_in_executor(None, _accept_and_authenticate)
        except Exception:
            try:
                listener.close()
            except OSError:
                pass
            self._listener = None
            raise

        self._sock = sock
        self._stream = _ByteStream()
        self._reader_stop.clear()
        self._reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._reader_thread.start()

        # Token file is single-use; the helper deletes it. Best-effort second pass.
        self._cleanup_token_file()

    def _cleanup_token_file(self) -> None:
        if self._token_file is None:
            return
        try:
            os.remove(self._token_file)
        except OSError:
            pass
        self._token_file = None

    def _reader_loop(self) -> None:
        sock = self._sock
        stream = self._stream
        if sock is None or stream is None:
            return
        try:
            while not self._reader_stop.is_set():
                try:
                    header = _read_exact(sock, 5)
                except (ConnectionError, OSError):
                    break
                frame_type = header[0]
                length = int.from_bytes(header[1:5], "big")
                if length > MAX_FRAME_SIZE:
                    break
                try:
                    payload = _read_exact(sock, length)
                except (ConnectionError, OSError):
                    break
                if frame_type == 0x01:
                    stream.feed(payload)
                elif frame_type == 0x03:
                    break
                # other frame types from the helper are ignored
        finally:
            stream.close()

    async def _stop_elevated(self) -> None:
        assert self._loop is not None
        if self._sock is not None:
            shutdown_frame = b"\x03" + (0).to_bytes(4, "big")
            try:
                await self._loop.run_in_executor(
                    None, self._sock.sendall, shutdown_frame
                )
            except OSError:
                pass
            self._reader_stop.set()
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._stream is not None:
            self._stream.close()
        if self._reader_thread is not None:
            await self._loop.run_in_executor(None, self._reader_thread.join, 2.0)
            self._reader_thread = None
        if self._listener is not None:
            try:
                self._listener.close()
            except OSError:
                pass
            self._listener = None
        self._stream = None
        self._cleanup_token_file()

    async def _write_elevated(self, data: bytes) -> None:
        assert self._loop is not None
        if self._sock is None:
            return
        if len(data) > MAX_FRAME_SIZE:
            raise ValueError(f"Frame payload exceeds {MAX_FRAME_SIZE} bytes")
        frame = b"\x01" + len(data).to_bytes(4, "big") + data
        await self._loop.run_in_executor(None, self._sock.sendall, frame)

    async def _read_elevated(self, size: int) -> bytes:
        assert self._loop is not None
        if self._stream is None:
            return b""
        return await self._loop.run_in_executor(None, self._stream.read, size, 1.0)

    async def _setwinsize_elevated(self, rows: int, cols: int) -> None:
        assert self._loop is not None
        if self._sock is None:
            return
        if not (0 <= rows <= 0xFFFF and 0 <= cols <= 0xFFFF):
            raise ValueError("rows and cols must fit in uint16")
        payload = rows.to_bytes(2, "big") + cols.to_bytes(2, "big")
        frame = b"\x02" + len(payload).to_bytes(4, "big") + payload
        await self._loop.run_in_executor(None, self._sock.sendall, frame)

    # ───────────────────────────────────── introspection (test helpers) ──────
    @property
    def port(self) -> int | None:
        return self._port
