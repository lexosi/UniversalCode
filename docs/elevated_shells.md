# Elevated Shells via TCP Loopback Bridge

This document explains how UniversalCode spawns admin‑elevated PowerShell and CMD
terminals using a TCP loopback bridge, as per SPEC §7.2 Option A.

## Sequence diagram

```mermaid
sequenceDiagram
    participant TUI as TUI (UniversalCodeApp)
    participant Listener as TCP Listener (127.0.0.1)
    participant UAC as UAC prompt
    participant Helper as elevated_shell_host.py
    participant PTY as ConPTY (winpty)

    TUI->>Listener: bind 127.0.0.1:random_port
    TUI->>TUI: generate token (secrets.token_urlsafe(32)) and write to file in %APPDATA%\UniversalCode\ with inherited DACL
    TUI->>UAC: ShellExecuteW(verb="runas", elevated_shell_host.py, --port <port> --pid <tui-pid> --token-file <path>)
    UAC-->>Helper: launch (elevated)
    Helper->>Helper: read token from file, delete file immediately
    Helper->>Helper: DuplicateHandle(parent pid) → start watchdog thread (WaitForSingleObject)
    Helper->>PTY: spawn shell (cmd.exe / powershell.exe)
    Helper->>Listener: connect TCP 127.0.0.1:<port>
    Listener->>Helper: accept connection
    Helper->>Listener: send token (token_urlsafe(32) string + \n)
    Listener->>Listener: verify token within 4 s timeout; close on mismatch
    Listener->>TUI: handshake ok → start proxy loop
    loop data exchange
        TUI->>Listener: framed message (0x01 = pty data)
        Listener->>Helper: forward frame
        Helper->>PTY: write to stdin
        PTY-->>Helper: stdout bytes
        Helper->>Listener: framed message (0x01)
        Listener->>TUI: deliver pty output
        TUI->>Listener: frame 0x02 = resize (rows, cols big‑endian)
        Listener->>Helper: forward
        Helper->>PTY: setwinsize
    end
    TUI->>Listener: frame 0x03 = shutdown
    Listener->>Helper: forward shutdown
    Helper->>PTY: close pty
    Helper->>Helper: terminate child process, delete PID file, exit
    alt parent TUI dies
        Helper->>Helper: watchdog sees parent exit → graceful shutdown
    end
```

## Token format

The token transmitted on the wire is the output of `secrets.token_urlsafe(32)` — a URL‑safe base64 string of approximately 43 characters, terminated by `\n`.  The TUI generates it once per helper launch, writes it to the token file, reads back the same string from the helper for verification.

## Framing protocol

All frames after the initial token line use the same binary envelope:

| Offset | Size | Field        |
|--------|------|--------------|
| 0      | 1    | `type`        |
| 1      | 4    | `payload_len` (big‑endian) |
| 5      | …    | `payload`     |

**Type values:**

- `0x01` – pty data (bytes to/from the shell’s stdin/stdout)
- `0x02` – resize   (payload: two uint16 big‑endian – rows, cols)
- `0x03` – shutdown (payload empty; receiver performs close and exit)

## PID file

The elevated helper creates a file named
`%APPDATA%\UniversalCode\helper_<port>.pid` containing its process ID.  It removes
the file during normal shutdown.

## Orphan cleanup

- **Primary mechanism:** The helper duplicates a handle to the parent TUI process
  and runs a watchdog thread (`WaitForSingleObject`).  When the parent dies the
  watchdog performs a clean shutdown of the shell child, closes the PTY, and
  removes its PID file. This works regardless of integrity level.
- **Secondary (informational):** On startup the TUI scans for `helper_*.pid`
  files.  If a stale PID is still alive, a warning is displayed to inform the
  user that a previously‑elevated helper may need manual termination.
- **No automatic kill:** Because the TUI runs at Medium integrity, it *cannot*
  terminate a High‑integrity helper.  The first (duplicate‑handle) mechanism is
  the real guarantee.

## Transport fallback (build‑time only)

As resolved in SPEC §12.1, the decision between TCP loopback (Option A) and
named pipes (Option B) is **build‑time**.  UniversalCode v0.1 ships with
**Option A only**.  If functional testing on Windows 11 24H2 reveals that TCP
loopback is blocked by the local firewall or other policy, the transport will
be changed to named pipes in a future revision, following SPEC §7.2.
