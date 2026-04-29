# UniversalCode — Security Model (Phase 5)

This document describes the threat model and intentional limitations introduced
in phase 5: the elevated-shell TCP loopback bridge (step 19) and the
AI-initiated `run_command` pipeline (step 20).

---

## 1. Token transport for elevated shells

### 1.1 Goals

- Authenticate the elevated helper to the TUI listener with a per-launch
  one-time secret.
- Prevent any other local process — including other Medium-integrity processes
  running as the same user — from impersonating the helper.
- Prevent other users on the same machine from reading the secret.
- Make sure the secret never persists past the helper's startup.

### 1.2 Mechanism

1. The TUI generates a fresh token per helper launch:
   `secrets.token_urlsafe(32)` — a URL-safe base64 string of about 43
   characters. CSPRNG-backed; non-guessable.
2. The TUI writes the token to a single-use file under
   `%APPDATA%\UniversalCode\token_<port>.tmp`, calls `flush()` then `fsync()`,
   and only then launches the helper via `ShellExecuteW(verb="runas")`.
3. The helper reads the token and **immediately deletes the file**
   (`_apply_token_file` in `elevated_shell_host.py`). The TUI also performs a
   best-effort second-pass deletion after the handshake.
4. The helper opens a TCP connection to `127.0.0.1:<port>` and sends
   `<token>\n` as the very first bytes.
5. The listener verifies the token within a 4 s handshake timeout using
   `secrets.compare_digest` (constant-time), and closes the socket on mismatch
   or on a token line longer than 256 bytes.
6. The elevated PTY is spawned by the helper **only after** the token has been
   sent (per the documented startup order). A token mismatch causes the TUI to
   close the socket; the helper then has no peer and exits via its proxy
   threads' EOF path.

### 1.3 What the threat model relies on

- **`%APPDATA%` DACL inheritance.** The user's `Roaming` directory inherits an
  ACL that grants Full Control to the owning user (and SYSTEM/Administrators)
  and denies access to other interactive users on the same machine. The token
  file inherits that ACL. Other users on the box cannot read it.
- **Read-and-delete window in the millisecond range.** Same-user processes
  *could* in principle race the helper to read the file before it is deleted.
  The window is from the moment `ShellExecuteW` returns until the helper's
  `_apply_token_file` finishes — typically a few milliseconds, often less.
  Beating that race deterministically requires a process that is already
  watching `%APPDATA%\UniversalCode\` with `ReadDirectoryChangesW` and is
  willing to burn CPU to win the race. Such a process is already running as
  the same user and can do worse things than impersonate one shell.
- **Loopback-only binding.** The listener binds to `127.0.0.1` (never
  `0.0.0.0`). Remote machines cannot reach it.
- **Constant-time comparison.** `secrets.compare_digest` removes the
  timing-side-channel risk during token verification.

### 1.4 Argv was rejected as a transport — and why

We considered passing the token as a command-line argument to the helper
(simpler, no temp file, no DACL story). We **rejected** this because:

- A process's command line is queryable for the entire lifetime of the
  process via WMI (`Win32_Process.CommandLine`), via
  `NtQueryInformationProcess(ProcessBasicInformation)`, via Sysinternals
  Process Explorer, and via PowerShell `Get-WmiObject Win32_Process`. A
  same-user attacker has *seconds-to-minutes* to read the token, not the
  millisecond-scale race the file approach forces.
- WMI access does not even require elevation when querying processes owned
  by the same user. `Get-WmiObject` over a local namespace works at Medium
  integrity.
- A token leaked via argv lets the attacker connect to the listener,
  authenticate, and proxy a shell — yielding the integrity level of the
  helper (High). This is a privilege-escalation primitive, not a side-channel
  bug.

The token-file approach is not perfect, but its window is bounded and small;
the argv approach is unbounded and trivial to exploit.

### 1.5 Residual risks (accepted)

- A same-user attacker who is already running with `ReadDirectoryChangesW`
  watching `%APPDATA%\UniversalCode\` *might* read the token before the
  helper deletes the file. In that case they could impersonate the helper
  to that listener and obtain a High-integrity PTY. Mitigation is bounded
  by what an attacker who already runs as the same user can already do.
- A user who has manually loosened the ACL on `%APPDATA%\UniversalCode\` to
  grant other-user read access has voided the assumption in §1.3. We do
  not detect this.

### 1.6 Watchdog and orphan prevention

Because the TUI runs at Medium integrity, it **cannot** kill the
High-integrity helper after the fact. The only reliable orphan-prevention is
in the helper itself:

- On startup, the helper opens a `SYNCHRONIZE` handle to the parent TUI's
  PID via `OpenProcess` and runs a watchdog thread on
  `WaitForSingleObject(handle, INFINITE)`.
- On parent death the watchdog calls `TerminateProcess` on the elevated
  shell child (resolved via `OpenProcess(PROCESS_TERMINATE) +
  TerminateProcess + CloseHandle`), then signals the proxy threads to stop.
  Cleanup also calls `pty.close(force=True)` and removes the helper's PID
  file.
- The PID file at `%APPDATA%\UniversalCode\helper_<port>.pid` is a
  *secondary* informational mechanism for the TUI to surface a warning on
  next launch if a stale helper is detected. It is not load-bearing for
  termination.

---

## 2. `run_command` — documented limitations

The AI-initiated command runner is deliberately narrow in v0.1. Two
categories of input are explicitly rejected at the validation step in
`application/execute_ai_command.py` (`_validate_args`); the rejection
returns a clear `ToolArgError` to the AI as the tool result rather than
raising or executing.

### 2.1 Multi-line commands — excluded

A `command` argument that contains `\n` or `\r` is rejected with:

> Multi-line commands are not supported in v0.1; submit a single-line command.

**Why excluded.** The marker-echo strategy depends on appending a single
trailing `& echo __UC_EXIT__:%ERRORLEVEL%` (cmd) or
`; Write-Host "__UC_EXIT__:$LASTEXITCODE"` (PowerShell) at the end of the
command. With a multi-line command:

- In `cmd.exe`, the marker would be appended only to the last line, but
  `&` chaining behavior across embedded newlines is shell-state-dependent
  and unreliable.
- In PowerShell, embedded newlines change parsing context (e.g. inside a
  here-string, or splitting a pipeline). The marker can land in a
  different scope from the originating command, and `$LASTEXITCODE` may
  reflect a different statement than the AI intended.

A safer multi-line story requires a temporary script file + execution +
exit-code capture, which is deferred past v0.1.

### 2.2 Unbalanced quotes — excluded

A `command` whose double-quote or single-quote characters do not balance
(after backslash escapes are resolved by `_quotes_balanced`) is rejected
with:

> Command has unbalanced quotes; refusing to execute.

**Why excluded.** An unterminated quote at the end of the command would be
joined with our marker-echo suffix, putting the marker text itself inside
the open quote. The shell then either errors out before reaching the
marker or treats the marker as part of a string literal — in both cases
the use case cannot recover an `exit_code` and either hangs until the
30 s capture timeout or returns garbage.

### 2.3 Interactive subprocesses — excluded

A command that launches an interactive subprocess (one that prompts for
input rather than terminating) will not produce the marker line within the
30 s capture timeout, because the marker echo only fires after the
subprocess returns.

The use case detects this as `capture_timeout`:

```
{"stdout": "<whatever was captured>", "exit_code": -1, "error": "capture_timeout"}
```

Examples that trigger this path:

- `python` (REPL), `pwsh` nested, `ssh user@host`, `nslookup`, `ftp`.
- Any program that opens a `more`-style pager (`git log` without
  `--no-pager`, `bcdedit /enum`, etc.) and waits for the user to advance.

The 30 s deadline is configurable via `capture_timeout_s`. The default is
chosen to be long enough for ordinary commands (compilation, package
installs are typically still fine) but short enough that an interactive
program does not block the TUI indefinitely.

### 2.4 Confirmation gate — never bypassable

Every approved code path goes through the injected `ConfirmerCallback`. In
production this is bound to the `ConfirmationModal`. The use case has no
"no-prompt" mode — there is no flag, no env var, and no AI argument that
skips the confirmation. The dangerous-pattern check
(`application.security.confirm.is_dangerous`) only changes the *modal
mode* (single keypress vs. type-confirm), not whether the modal appears.

---

## 3. Out of scope for this document

- LLM provider security (API key handling lives in `keyring_adapter`; see
  `keyring` documentation for Windows Credential Manager properties).
- Filesystem path canonicalization (`local_fs_adapter`, see SPEC §13.5).
- Network egress controls.
