r"""Elevated shell host – spawned via ShellExecuteW(runas) to bridge a ConPTY over TCP.

Usage:
    elevated_shell_host.py --port <PORT> --pid <TUI_PID> --token-file <PATH>

The TUI writes a random token to the file and fsync's before spawning this helper.
The helper reads the token, deletes the file immediately, starts a ConPTY shell,
connects to 127.0.0.1:<PORT>, authenticates with the token, and then proxies
pty data bidirectionally using binary framing (see docs/elevated_shells.md).

The helper monitors the parent TUI process via WaitForSingleObject so it
terminates cleanly when the TUI exits, regardless of integrity level.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import socket
import threading
import time

from winpty import PtyProcess


def _open_parent_handle(pid: int) -> int:
    """Obtain a synchronizable handle to the parent process."""
    kernel32 = ctypes.windll.kernel32
    SYNCHRONIZE = 0x00100000
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        raise OSError(f"OpenProcess({pid}) failed")
    return handle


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--shell", choices=("cmd", "powershell"), default="cmd")
    parser.add_argument("--cwd", default=os.getcwd())
    args = parser.parse_args()

    shell_exe = "cmd.exe" if args.shell == "cmd" else "powershell.exe"

    # 1. Authenticate
    expected_token = _apply_token_file(args.token_file)

    # 2. Connect to TUI listener and perform token handshake
    sock = socket.create_connection(("127.0.0.1", args.port), timeout=4)
    sock.sendall((expected_token + "\n").encode())

    # 3. Start ConPTY (only after successful authentication)
    pty = PtyProcess.spawn([shell_exe], cwd=args.cwd, dimensions=(24, 80))
    time.sleep(0.5)  # Give the shell time to initialize

    pid_path = _write_pid_file(args.port)

    # 4. Watchdog: terminate everything when the TUI parent dies
    stop_event = threading.Event()

    def _watchdog() -> None:
        try:
            h = _open_parent_handle(args.pid)
        except OSError:
            stop_event.set()
            return
        kernel32 = ctypes.windll.kernel32
        kernel32.WaitForSingleObject(h, 0xFFFFFFFF)  # INFINITE
        kernel32.CloseHandle(h)
        stop_event.set()

    threading.Thread(target=_watchdog, daemon=True).start()

    # 5. Framing helpers
    def _send_frame(conn: socket.socket, data: bytes) -> None:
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

    # 6. Proxy threads

    def _pty_to_socket() -> None:
        try:
            while not stop_event.is_set():
                data = pty.read(4096)
                if data:
                    if isinstance(data, str):
                        data = data.encode("utf-8")
                    _send_frame(sock, data)
                else:
                    time.sleep(0.05)
        except Exception:
            pass
        finally:
            stop_event.set()

    def _socket_to_pty() -> None:
        MAX_FRAME_SIZE = 1024 * 1024  # 1 MB
        try:
            while not stop_event.is_set():
                header = _read_exact(sock, 5)
                frame_type = header[0]
                length = int.from_bytes(header[1:5], "big")
                if length > MAX_FRAME_SIZE:
                    stop_event.set()
                    return
                payload = _read_exact(sock, length)
                if frame_type == 0x01:
                    pty.write(payload.decode("utf-8"))
                elif frame_type == 0x02 and len(payload) >= 4:
                    rows = int.from_bytes(payload[0:2], "big")
                    cols = int.from_bytes(payload[2:4], "big")
                    pty.setwinsize(rows, cols)
                elif frame_type == 0x03:
                    stop_event.set()
                    return
        except (ConnectionError, OSError):
            pass
        finally:
            stop_event.set()

    t_in = threading.Thread(target=_pty_to_socket, daemon=True)
    t_out = threading.Thread(target=_socket_to_pty, daemon=True)
    t_in.start()
    t_out.start()

    # 7. Wait for shutdown (signalled either by a 0x03 frame or the watchdog)
    while not stop_event.is_set():
        time.sleep(0.1)

    # 8. Cleanup sequence
    try:
        pty.close()
    except Exception:
        pass
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()
    t_in.join(timeout=2)
    t_out.join(timeout=2)
    _delete_pid_file(pid_path)


if __name__ == "__main__":
    main()
