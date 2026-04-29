# UniversalCode — Project Context for Claude Code

## What this project is

UniversalCode is a Windows-only Textual TUI that combines:

- A Claude-Code-style AI chat with file-tree awareness and diff application.
- Two embedded admin-elevated terminals (PowerShell + CMD).
- Multiple "bridge" modes for piping terminal output back into the AI chat.

Architecture is hexagonal: `domain/`, `ports/`, `adapters/`, `application/`, `tui/`, `infrastructure/`.

The full specification is `UNIVERSALCODE_SPEC.md` at the repo root. **Read it first.** It is the single source of truth for every architectural decision, dependency choice, and step ordering. If anything in this file conflicts with the spec, the spec wins — flag the conflict before acting.

## Where we are

- **Current phase:** 5 — Embedded Admin Terminals (steps 17–20 of §10).
- **Steps completed:** 1–18. All 56 tests green at last run.
- **Current step:** **19 — CRITICAL** — elevation via TCP loopback bridge per §7.2 Option A.
- **Steps remaining in this phase:** 19 (in progress), 20 (`run_command` tool + `ConfirmationModal`).

## State of step 19 right now

- `docs/elevated_shells.md` is written and approved (sequence diagram + framing protocol + token format section).
- `universalcode/adapters/terminal/elevated_shell_host.py` is written and just had its 5 security-blocker bugs fixed (auth-before-PTY-spawn, post-spawn sleep 0.5 s, `isinstance(data, str)` guard, 1 MB frame size cap, `finally: stop_event.set()` in both proxy threads). **This is the most security-critical file in phase 5.** Re-review it before touching anything else.

## Step 19 — remaining work (in this exact order)

1. **Re-review `elevated_shell_host.py`** against the approved design below and against §13.3. Report findings before changing anything. If clean, say so explicitly.
2. **Modify `universalcode/adapters/terminal/conpty_adapter.py`** so it supports a new "elevated" mode that uses the TCP bridge. The existing non-elevated path is covered by `tests/adapters/test_conpty_adapter.py` and **must keep passing unchanged**. Implement the listener side of the framing protocol from `docs/elevated_shells.md`.
3. **Tests under `tests/adapters/`** for the bridge. Use a non-elevated subprocess as a stand-in for the helper — actual UAC elevation is excluded from pytest and goes to manual QA. Coverage required:
    - Token mismatch → listener closes the connection.
    - 0x01 data round-trip in both directions.
    - 0x02 resize forwarded to the helper.
    - 0x03 shutdown clean exit.
    - Frame with `length > MAX_FRAME_SIZE` (1 MB) → connection terminated, no OOM.
    - Connection timeout (helper never connects) → clear error to caller.
    - Watchdog parent-death detection (simulate parent exit, assert helper exits within 2 s).
4. Run `pytest` from the repo root, report the full summary, and stop.

## Step 19 — approved design (do not redesign, implement)

- **Single transport: TCP loopback only.** No runtime fallback to named pipes. Per §12.1, the choice between Option A and Option B is build-time and requires explicit user decision; do not bake automatic switching into the runtime.
- **Token:** `secrets.token_urlsafe(32)` — a URL-safe base64 string of about 43 characters. Generated once per helper launch by the TUI, written to a temp file in `%APPDATA%\UniversalCode\`, passed to the helper as the `--token-file <path>` argv. The helper reads the file and deletes it immediately. The threat model relies on:
    - Inherited `%APPDATA%` DACL → other users on the machine cannot read it.
    - Read-and-delete window of milliseconds → same-user processes have effectively no time to race the file (and argv was rejected because it stays visible for the full lifetime of the process via WMI).
- **Auth handshake:** helper connects, sends `<token>\n` as the very first bytes. The TUI verifies the token within a 4 s timeout, closes the socket on mismatch.
- **Framing after auth:** `1 byte type | 4 bytes payload length (big-endian) | payload`.
    - `0x01` — pty data (stdin/stdout, raw bytes).
    - `0x02` — resize. Payload is exactly 4 bytes: `rows` (uint16 BE) + `cols` (uint16 BE).
    - `0x03` — shutdown. Empty payload. Receiver closes pty and exits.
    - **Hard cap on payload length: 1 MB.** Anything larger → terminate the connection.
- **Watchdog (orphan prevention, §13.3):** helper opens a `SYNCHRONIZE` handle to the TUI parent PID via `OpenProcess`, then runs a thread on `WaitForSingleObject(parent_handle, INFINITE)`. On parent death → `TerminateProcess` on the shell child, close PTY, delete `%APPDATA%\UniversalCode\helper_<port>.pid`, exit. The TUI cannot kill an elevated helper from Medium integrity, so the watchdog is the **primary** mechanism. The PID-file scan on TUI startup is only a secondary informational warning.
- **Helper startup order is security-critical and fixed:** read token from file → delete file → connect socket → send token → spawn `PtyProcess` → `time.sleep(0.5)` for shell init → write PID file → start watchdog thread → start proxy threads. **Never spawn the elevated PTY before authentication completes.**
- **Both proxy threads must call `stop_event.set()` in a `finally:` block.** Silent thread death must never leave the elevated PTY orphaned.

## Hard constraints (spec §3, §11, §12)

- **Dependencies are LOCKED to the table in §3.** Notably: `pywin32` / `win32security` are **not** approved. If a library outside §3 looks necessary, **stop and ask** before adding it. Use stdlib + `ctypes.windll.*` for Win32 calls.
- `ruff` clean and `mypy --strict` clean before each commit.
- `from __future__ import annotations` at the top of every module. Type hints on every public function.
- All identifiers, comments, docstrings, UI strings in **English**.
- **No placeholder code.** No `# TODO: implement`. Either implement or stop and ask.
- Each new module ships with at least one happy-path test and one failure-path test in the same step.
- After every step in §10, run `pytest` and report the summary before continuing.

## Working agreement

- For CRITICAL steps the spec demands a short design review before code. **Step 19's design review is already approved in `docs/elevated_shells.md`** — do not redo it, just implement.
- If a decision is genuinely ambiguous and not covered by §1–§13 of the spec: **stop and ask** in chat. Do not guess. Do not invent dependencies.
- Logging per §13.6: JSON-lines to `%APPDATA%\UniversalCode\logs\universalcode.log`, with redaction of secrets. The helper gets its own `helper_<port>.log` for boot, auth, parent-death and shutdown events.
- Path canonicalization per §13.5 is already implemented in `local_fs_adapter.py`. Don't duplicate.
- The phase boundary at the end of step 20 is enforced: full `pytest` green + phase integration test green + `docs/manual_qa_phase_5.md` filled in + `PHASE_STATUS.md` updated + `git tag phase-5-done`. **Do not cross the phase boundary without explicit user confirmation**, even if the user says "continue".

## Documents to write before tagging phase 5 (after step 20)

- `docs/manual_qa_phase_5.md` — UAC verification checklist (launch app, observe two UAC prompts, type commands in both shells, verify Ctrl+L bridge capture, run a dangerous-pattern command and confirm type-confirm modal). Mark each step pass/fail.
- `docs/security_model.md` — threat model for the token transport (inherited DACL + read-and-delete window; argv rejected; argv-via-WMI attack explained).

## Reading order on session start

1. `UNIVERSALCODE_SPEC.md` — full spec. Read carefully: §3 (locked deps), §7.2 (elevation mechanism), §10 step 19, §10.1 phase 5 row, §11 (working agreement), §12.1 (resolved decision on transport), §13.3 (clean shutdown / orphan prevention), §13.6 (logging).
2. `docs/elevated_shells.md` — approved design for step 19.
3. `universalcode/adapters/terminal/elevated_shell_host.py` — current helper. First task is re-review.
4. `universalcode/adapters/terminal/conpty_adapter.py` — current non-elevated adapter. This is what gets extended next.
5. `tests/adapters/test_conpty_adapter.py` — must stay green.
6. `PHASE_STATUS.md` — last update from the previous phase boundary, if present.

## Out of scope for this session

- Step 20 (`run_command` tool, `ConfirmationModal`, dangerous-pattern type-confirm). Do not start it before step 19 is fully green and the user has explicitly approved moving on.
- Phase 6 (steps 21–25). Behind the phase boundary. Hard stop after step 20.
