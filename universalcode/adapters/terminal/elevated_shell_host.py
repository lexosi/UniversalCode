r"""Elevated shell host – spawned via ShellExecuteW(runas) to bridge a ConPTY over TCP.

Usage:
    elevated_shell_host.py --port <PORT> --pid <TUI_PID> --token-file <PATH>
                           [--shell cmd|powershell] [--cwd <PATH>]

The TUI writes a random token to the file and fsync's before spawning this helper.
The helper reads the token, deletes the file immediately, connects to
127.0.0.1:<PORT>, sends the token, spawns a ConPTY shell, then proxies pty
data bidirectionally using binary framing (see docs/elevated_shells.md).

The helper monitors the parent TUI process via WaitForSingleObject so it
terminates cleanly when the TUI exits, regardless of integrity level. On
parent death (or 0x03 shutdown) the helper terminates the shell child via
TerminateProcess before closing the PTY, removes its PID file, and exits.

JSON-line events are written to %APPDATA%\UniversalCode\logs\helper_<port>.log
covering: boot, auth, pty spawn, parent death, frame violations, shutdown.
The token is never logged.
"""

from __future__ import annotations

import argparse
import ctypes
import datetime
import json
import os
import socket
import threading
import time
from typing import Any, TextIO

from winpty import PtyProcess  # type: ignore[import-untyped]

# ─────────────────────────────────────── Win32 constants ─────────────────────
SYNCHRONIZE = 0x00100000
PROCESS_TERMINATE = 0x0001
INFINITE = 0xFFFFFFFF

MAX_FRAME_SIZE = 1024 * 1024  # 1 MB hard cap on payload length
HANDSHAKE_TIMEOUT_S = 4.0
SHELL_INIT_DELAY_S = 0.5

# ─────────────────────────────────────── Logging (JSON lines) ────────────────
_log_fh: TextIO | None = None
_log_lock = threading.Lock()


def _log_init(port: int) -> None:
    """Open the helper's per-port JSON-lines log file. Best-effort: failures swallowed."""
    global _log_fh
    try:
        log_dir = os.path.join(os.environ["APPDATA"], "UniversalCode", "logs")
        os.makedirs(log_dir, exist_ok=True)
        path = os.path.join(log_dir, f"helper_{port}.log")
        _log_fh = open(path, "a", encoding="utf-8", buffering=1)  # line-buffered
    except OSError:
        _log_fh = None


def _log(level: str, event: str, **extra: Any) -> None:
    """Emit a single JSON line. Never raises. The token must never be passed in."""
    if _log_fh is None:
        return
    record: dict[str, Any] = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "level": level,
        "event": event,
    }
    record.update(extra)
    try:
        with _log_lock:
            _log_fh.write(json.dumps(record, default=str) + "\n")
    except (OSError, ValueError):
        pass


def _log_close() -> None:
    global _log_fh
    if _log_fh is not None:
        try:
            _log_fh.close()
        except OSError:
            pass
        _log_fh = None


# ─────────────────────────────────────── Win32 helpers ───────────────────────
def _open_parent_handle(pid: int) -> int:
    """Obtain a synchronizable handle to the parent process."""
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        raise OSError(f"OpenProcess({pid}) failed")
    return int(handle)


def _terminate_process_by_pid(pid: int) -> bool:
    """Open the target process with PROCESS_TERMINATE rights and call TerminateProcess.

    Returns True on success. Best-effort: returns False (and logs) if the handle cannot
    be opened or termination fails. Used on parent-death and on 0x03 shutdown to
    guarantee the elevated shell child does not outlive the helper.
    """
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
    if not handle:
        _log("WARNING", "terminate_open_failed", target_pid=pid)
        return False
    try:
        ok = bool(kernel32.TerminateProcess(handle, 1))
        if not ok:
            _log("WARNING", "terminate_failed", target_pid=pid)
        return ok
    finally:
        kernel32.CloseHandle(handle)


# ─────────────────────────────────────── Token / PID file plumbing ───────────
def _apply_token_file(token_file: str) -> str:
    """Read and delete the token file, returning its content (without trailing newline)."""
    with open(token_file, "r", encoding="utf-8") as fh:
        token = fh.read().strip()
    try:
        os.remove(token_file)
    except OSError:
        pass  # TUI may have already removed it; not fatal
    return token


def _write_pid_file(port: int) -> str:
    dir_ = os.path.join(os.environ["APPDATA"], "UniversalCode")
    os.makedirs(dir_, exist_ok=True)
    pid_path = os.path.join(dir_, f"helper_{port}.pid")
    with open(pid_path, "w") as fh:
        fh.write(str(os.getpid()))
    return pid_path


def _delete_pid_file(pid_path: str) -> None:
    try:
        os.remove(pid_path)
    except OSError:
        pass


# ─────────────────────────────────────── Framing helpers ─────────────────────
def _send_data_frame(conn: socket.socket, data: bytes) -> None:
    frame = b"\x01" + len(data).to_bytes(4, "big") + data
    conn.sendall(frame)


def _read_exact(conn: socket.socket, count: int) -> bytes:
    buf = b""
    while len(buf) < count:
        chunk = conn.recv(count - len(buf))
        if not chunk:
            raise ConnectionError("TCP read EOF")
        buf += chunk
    return buf


# ─────────────────────────────────────── Main ─────────────────────────────────
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--shell", choices=("cmd", "powershell"), default="cmd")
    parser.add_argument("--cwd", default=os.getcwd())
    args = parser.parse_args()

    _log_init(args.port)
    _log(
        "INFO",
        "boot",
        helper_pid=os.getpid(),
        parent_pid=args.pid,
        port=args.port,
        shell=args.shell,
        cwd=args.cwd,
    )

    shell_exe = "cmd.exe" if args.shell == "cmd" else "powershell.exe"

    pty: PtyProcess | None = None
    sock: socket.socket | None = None
    pid_path: str | None = None
    stop_event = threading.Event()

    try:
        # 1. Read & delete the token file (file is single-use; never logged).
        try:
            expected_token = _apply_token_file(args.token_file)
        except OSError as exc:
            _log("ERROR", "token_read_failed", message=str(exc))
            return
        _log("INFO", "token_consumed")

        # 2. Connect to the TUI listener and send the token.
        try:
            sock = socket.create_connection(
                ("127.0.0.1", args.port), timeout=HANDSHAKE_TIMEOUT_S
            )
        except OSError as exc:
            _log("ERROR", "connect_failed", message=str(exc))
            return
        try:
            sock.sendall((expected_token + "\n").encode("ascii"))
        except OSError as exc:
            _log("ERROR", "auth_send_failed", message=str(exc))
            return
        _log("INFO", "auth_sent")
        sock.settimeout(None)  # blocking I/O for proxy phase

        # 3. Spawn the elevated PTY (only after auth was sent).
        try:
            pty = PtyProcess.spawn([shell_exe], cwd=args.cwd, dimensions=(24, 80))
        except Exception as exc:  # pywinpty raises a variety of types
            _log("ERROR", "pty_spawn_failed", message=str(exc))
            return
        time.sleep(SHELL_INIT_DELAY_S)
        shell_pid = int(pty.pid)
        _log("INFO", "pty_spawned", shell_pid=shell_pid)

        # 4. Write the PID file.
        try:
            pid_path = _write_pid_file(args.port)
        except OSError as exc:
            _log("WARNING", "pid_file_write_failed", message=str(exc))

        # 5. Watchdog: parent death → terminate shell child, signal stop.
        def _watchdog() -> None:
            try:
                h = _open_parent_handle(args.pid)
            except OSError as exc:
                _log("ERROR", "watchdog_open_failed", message=str(exc))
                stop_event.set()
                return
            kernel32 = ctypes.windll.kernel32
            kernel32.WaitForSingleObject(h, INFINITE)
            kernel32.CloseHandle(h)
            _log("INFO", "parent_death", target_pid=shell_pid)
            _terminate_process_by_pid(shell_pid)
            stop_event.set()

        threading.Thread(target=_watchdog, daemon=True).start()

        # 6. Proxy threads.
        # `pty` and `sock` are guaranteed non-None here (we returned on failure).
        local_pty: PtyProcess = pty
        local_sock: socket.socket = sock

        def _pty_to_socket() -> None:
            try:
                while not stop_event.is_set():
                    try:
                        data = local_pty.read(4096)
                    except EOFError:
                        break
                    except Exception as exc:
                        _log("WARNING", "pty_read_error", message=str(exc))
                        break
                    if data:
                        if isinstance(data, str):
                            data = data.encode("utf-8", errors="replace")
                        try:
                            _send_data_frame(local_sock, data)
                        except OSError as exc:
                            _log("WARNING", "socket_send_error", message=str(exc))
                            break
                    else:
                        time.sleep(0.05)
            except Exception as exc:
                _log("ERROR", "pty_to_socket_crash", message=str(exc))
            finally:
                stop_event.set()

        def _socket_to_pty() -> None:
            try:
                while not stop_event.is_set():
                    try:
                        header = _read_exact(local_sock, 5)
                    except (ConnectionError, OSError):
                        break
                    frame_type = header[0]
                    length = int.from_bytes(header[1:5], "big")
                    if length > MAX_FRAME_SIZE:
                        _log(
                            "WARNING",
                            "frame_too_large",
                            length=length,
                            limit=MAX_FRAME_SIZE,
                        )
                        return
                    try:
                        payload = _read_exact(local_sock, length)
                    except (ConnectionError, OSError):
                        break
                    if frame_type == 0x01:
                        text = payload.decode("utf-8", errors="replace")
                        try:
                            local_pty.write(text)
                        except Exception as exc:
                            _log("WARNING", "pty_write_error", message=str(exc))
                            break
                    elif frame_type == 0x02 and len(payload) >= 4:
                        rows = int.from_bytes(payload[0:2], "big")
                        cols = int.from_bytes(payload[2:4], "big")
                        try:
                            local_pty.setwinsize(rows, cols)
                        except Exception as exc:
                            _log("WARNING", "pty_resize_error", message=str(exc))
                    elif frame_type == 0x03:
                        _log("INFO", "shutdown_frame")
                        return
                    else:
                        _log(
                            "WARNING",
                            "unknown_frame_type",
                            frame_type=frame_type,
                            length=length,
                        )
            except Exception as exc:
                _log("ERROR", "socket_to_pty_crash", message=str(exc))
            finally:
                stop_event.set()

        t_in = threading.Thread(target=_pty_to_socket, daemon=True)
        t_out = threading.Thread(target=_socket_to_pty, daemon=True)
        t_in.start()
        t_out.start()

        # 7. Wait for shutdown (signalled by 0x03, watchdog, or proxy failure).
        while not stop_event.is_set():
            time.sleep(0.1)

        # 8. Cleanup. TerminateProcess is the spec-mandated guarantee that the
        # elevated shell child does not outlive the helper, regardless of why
        # we got here (parent death, 0x03, proxy crash).
        if pty is not None:
            try:
                _terminate_process_by_pid(int(pty.pid))
            except Exception as exc:
                _log("WARNING", "terminate_call_failed", message=str(exc))
            try:
                pty.close(force=True)
            except Exception as exc:
                _log("WARNING", "pty_close_failed", message=str(exc))
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        try:
            t_in.join(timeout=2)
            t_out.join(timeout=2)
        except RuntimeError:
            pass
    finally:
        if pid_path is not None:
            _delete_pid_file(pid_path)
        _log("INFO", "shutdown_complete")
        _log_close()


if __name__ == "__main__":
    main()
