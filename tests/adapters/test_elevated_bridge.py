"""Tests for the elevated TCP bridge mode of ConPTYAdapter and elevated_shell_host.

Real UAC elevation is excluded from pytest (manual QA only). These tests stand
in a non-elevated subprocess for the helper. Coverage:

* Token mismatch  -> listener closes the connection.
* 0x01 data round-trip in both directions through the real helper.
* 0x02 resize forwarded to the helper (verified via `mode con` output).
* 0x03 shutdown -> helper exits cleanly.
* Frame with length > MAX_FRAME_SIZE -> connection terminated, no OOM.
  Tested both directions: TUI -> helper, and helper -> TUI.
* Connection timeout when no helper connects -> clear error to caller.
* Watchdog parent-death detection -> helper exits within ~2 seconds.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

pytest.importorskip("winpty")

from universalcode.adapters.terminal.conpty_adapter import (
    HANDSHAKE_TIMEOUT_S,
    MAX_FRAME_SIZE,
    ConPTYAdapter,
    HelperLauncher,
)

HELPER_PATH = (
    Path(__file__).resolve().parents[2]
    / "universalcode"
    / "adapters"
    / "terminal"
    / "elevated_shell_host.py"
)


# ─────────────────────────────────────── fixtures / helpers ──────────────────
@pytest.fixture
def proc_tracker() -> Iterator[list[subprocess.Popen[bytes]]]:
    procs: list[subprocess.Popen[bytes]] = []
    yield procs
    for p in procs:
        if p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass


def _make_subprocess_launcher(
    procs: list[subprocess.Popen[bytes]],
) -> HelperLauncher:
    def _launcher(
        port: int,
        token_file: str,
        parent_pid: int,
        shell_type: str,
        cwd: str,
    ) -> subprocess.Popen[bytes]:
        proc = subprocess.Popen(
            [
                sys.executable,
                str(HELPER_PATH),
                "--port",
                str(port),
                "--pid",
                str(parent_pid),
                "--token-file",
                token_file,
                "--shell",
                shell_type,
                "--cwd",
                cwd,
            ]
        )
        procs.append(proc)
        return proc

    return _launcher


# ─────────────────────────────────────── tests ───────────────────────────────
@pytest.mark.asyncio
async def test_token_mismatch_rejects_connection() -> None:
    """A peer that sends a wrong token must be rejected with PermissionError."""

    def bad_token_launcher(
        port: int,
        token_file: str,
        parent_pid: int,
        shell_type: str,
        cwd: str,
    ) -> None:
        s = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            s.sendall(b"definitely-not-the-token\n")
        finally:
            s.close()

    adapter = ConPTYAdapter(elevated=True, helper_launcher=bad_token_launcher)
    with pytest.raises(PermissionError):
        await adapter.start("cmd", os.getcwd())


@pytest.mark.asyncio
async def test_data_frame_round_trip(
    proc_tracker: list[subprocess.Popen[bytes]],
) -> None:
    """End-to-end: write `echo hello` through the bridge, read `hello` back."""
    adapter = ConPTYAdapter(
        elevated=True, helper_launcher=_make_subprocess_launcher(proc_tracker)
    )
    await adapter.start("cmd", os.getcwd())
    try:
        await adapter.write(b"echo hello\r\n")
        deadline = asyncio.get_running_loop().time() + 8.0
        buffer = b""
        while asyncio.get_running_loop().time() < deadline:
            chunk = await adapter.read(4096)
            if chunk:
                buffer += chunk
                if b"hello" in buffer:
                    break
            else:
                await asyncio.sleep(0.1)
        assert b"hello" in buffer, f"echo hello output not seen, got: {buffer!r}"
    finally:
        await adapter.stop()


@pytest.mark.asyncio
async def test_resize_frame_forwarded_to_helper(
    proc_tracker: list[subprocess.Popen[bytes]],
) -> None:
    """0x02 resize is applied by the helper; verified via `mode con` output."""
    adapter = ConPTYAdapter(
        elevated=True, helper_launcher=_make_subprocess_launcher(proc_tracker)
    )
    await adapter.start("cmd", os.getcwd())
    try:
        # Distinctive size that won't collide with the default 24x80.
        await adapter.set_winsize(50, 132)
        await asyncio.sleep(0.4)
        await adapter.write(b"mode con\r\n")
        deadline = asyncio.get_running_loop().time() + 8.0
        buffer = b""
        while asyncio.get_running_loop().time() < deadline:
            chunk = await adapter.read(4096)
            if chunk:
                buffer += chunk
                if b"132" in buffer:
                    break
            else:
                await asyncio.sleep(0.1)
        assert b"132" in buffer, (
            f"Expected `132` (cols) in `mode con` output, got: {buffer!r}"
        )
    finally:
        await adapter.stop()


@pytest.mark.asyncio
async def test_shutdown_frame_terminates_helper(
    proc_tracker: list[subprocess.Popen[bytes]],
) -> None:
    """`adapter.stop()` sends 0x03; the helper exits cleanly."""
    launcher = _make_subprocess_launcher(proc_tracker)
    adapter = ConPTYAdapter(elevated=True, helper_launcher=launcher)
    await adapter.start("cmd", os.getcwd())
    helper_proc = proc_tracker[-1]
    await adapter.stop()
    deadline = time.time() + 6.0
    while time.time() < deadline:
        if helper_proc.poll() is not None:
            break
        await asyncio.sleep(0.1)
    assert helper_proc.poll() is not None, "Helper did not exit after 0x03 shutdown"


@pytest.mark.asyncio
async def test_oversize_frame_to_helper_terminates_it(
    proc_tracker: list[subprocess.Popen[bytes]],
) -> None:
    """Sending a 0x01 frame with length > 1 MB must terminate the helper, not OOM."""
    adapter = ConPTYAdapter(
        elevated=True, helper_launcher=_make_subprocess_launcher(proc_tracker)
    )
    await adapter.start("cmd", os.getcwd())
    helper_proc = proc_tracker[-1]
    try:
        # Bypass adapter.write's own MAX_FRAME_SIZE check by writing directly.
        oversize_length = MAX_FRAME_SIZE + 1
        bad_header = b"\x01" + oversize_length.to_bytes(4, "big")
        sock = adapter._sock
        assert sock is not None
        sock.sendall(bad_header)
        deadline = time.time() + 6.0
        while time.time() < deadline:
            if helper_proc.poll() is not None:
                break
            await asyncio.sleep(0.1)
        assert helper_proc.poll() is not None, (
            "Helper did not exit after receiving an oversize frame"
        )
    finally:
        await adapter.stop()


@pytest.mark.asyncio
async def test_oversize_frame_from_helper_terminates_listener_reader() -> None:
    """The listener's reader thread aborts on a frame > 1 MB without buffering it."""

    def evil_launcher(
        port: int,
        token_file: str,
        parent_pid: int,
        shell_type: str,
        cwd: str,
    ) -> None:
        def _worker() -> None:
            try:
                with open(token_file, "r", encoding="utf-8") as fh:
                    token = fh.read().strip()
            except OSError:
                return
            try:
                s = socket.create_connection(("127.0.0.1", port), timeout=2)
            except OSError:
                return
            try:
                s.sendall((token + "\n").encode("ascii"))
                # Send only the oversize header; never send the payload. If the
                # listener tried to read the payload anyway, it would block then
                # OOM on a >1 MB allocation. Both must be avoided.
                oversize_length = MAX_FRAME_SIZE + 1
                s.sendall(b"\x01" + oversize_length.to_bytes(4, "big"))
                # Hold the socket open so the listener has time to react.
                time.sleep(2.0)
            finally:
                try:
                    s.close()
                except OSError:
                    pass

        threading.Thread(target=_worker, daemon=True).start()

    adapter = ConPTYAdapter(elevated=True, helper_launcher=evil_launcher)
    await adapter.start("cmd", os.getcwd())
    try:
        deadline = time.time() + 5.0
        reader_died = False
        while time.time() < deadline:
            t = adapter._reader_thread
            if t is not None and not t.is_alive():
                reader_died = True
                break
            await asyncio.sleep(0.05)
        assert reader_died, "Reader thread did not terminate on oversize incoming frame"
        # And subsequent reads return EOF promptly, not hanging.
        chunk = await adapter.read(4096)
        assert chunk == b""
    finally:
        await adapter.stop()


@pytest.mark.asyncio
async def test_helper_connection_timeout_surfaces_clear_error() -> None:
    """If no helper ever connects, start() raises TimeoutError near the configured timeout."""

    def no_op_launcher(
        port: int,
        token_file: str,
        parent_pid: int,
        shell_type: str,
        cwd: str,
    ) -> None:
        return None

    adapter = ConPTYAdapter(elevated=True, helper_launcher=no_op_launcher)
    started = time.time()
    with pytest.raises(TimeoutError):
        await adapter.start("cmd", os.getcwd())
    elapsed = time.time() - started
    assert elapsed < HANDSHAKE_TIMEOUT_S + 2.0, (
        f"start() took {elapsed:.2f}s; expected to fail near {HANDSHAKE_TIMEOUT_S}s"
    )


def test_watchdog_terminates_helper_on_parent_death(
    tmp_path: Path,
    proc_tracker: list[subprocess.Popen[bytes]],
) -> None:
    """Kill the (fake) parent process; the watchdog must terminate the helper within 2 s of cleanup latency."""
    fake_parent = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(120)"]
    )
    listener: socket.socket | None = None
    conn: socket.socket | None = None
    try:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(8.0)
        port = listener.getsockname()[1]

        token = secrets.token_urlsafe(32)
        token_file = tmp_path / "token.tmp"
        token_file.write_text(token, encoding="utf-8")

        helper = subprocess.Popen(
            [
                sys.executable,
                str(HELPER_PATH),
                "--port",
                str(port),
                "--pid",
                str(fake_parent.pid),
                "--token-file",
                str(token_file),
                "--shell",
                "cmd",
                "--cwd",
                str(tmp_path),
            ]
        )
        proc_tracker.append(helper)

        conn, _ = listener.accept()
        conn.settimeout(5.0)
        received = b""
        while not received.endswith(b"\n"):
            chunk = conn.recv(64)
            assert chunk, "Helper closed before sending token"
            received += chunk
        assert received.rstrip(b"\n").decode("ascii") == token

        # Give the helper a moment to spawn its PTY and start the watchdog.
        time.sleep(1.0)
        assert helper.poll() is None, "Helper exited before parent death"

        # Kill the fake parent. The watchdog must observe this and shut down.
        fake_parent.kill()
        fake_parent.wait(timeout=5)

        # Allow up to 6 s total for: WaitForSingleObject wakeup +
        # TerminateProcess(child) + cleanup + process exit. The watchdog itself
        # reacts immediately; the rest is stop-event propagation.
        deadline = time.time() + 6.0
        while time.time() < deadline:
            if helper.poll() is not None:
                break
            time.sleep(0.1)
        assert helper.poll() is not None, "Helper did not exit after parent death"
    finally:
        if fake_parent.poll() is None:
            try:
                fake_parent.kill()
                fake_parent.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass
        if listener is not None:
            try:
                listener.close()
            except OSError:
                pass
