# Manual QA — Phase 5 (Embedded Admin Terminals)

This checklist covers the parts of phase 5 that **cannot** be exercised by
`pytest`: actual UAC elevation, two real elevated terminal panels, the live
ConfirmationModal in the running TUI, and the bridge-capture hotkey.

Run this checklist on Windows 11 (24H2 if available) before creating the
`phase-5-done` git tag. Record one initial of each tester next to the
date below; check each box only after observing the listed result on a clean
run (no leftover helper processes, no leftover token files).

- **Tester:** ____________________
- **Date:** ____________________
- **Build / commit:** ____________________
- **Windows version:** ____________________

---

## 0. Pre-flight

- [ ] No `python.exe` / `cmd.exe` / `powershell.exe` orphans from prior runs
      visible in Task Manager.
- [ ] `%APPDATA%\UniversalCode\` contains **no** stale `helper_*.pid` or
      `token_*.tmp` files.
- [ ] `pytest` has been run on this commit and is fully green
      (record summary count: ______ passed).

## 1. App launch and UAC prompts

- [ ] `python -m universalcode` is launched from a non-elevated terminal.
- [ ] **Two UAC consent prompts appear**, one per embedded terminal panel
      (PowerShell + CMD). Both are signed `python.exe` invocations of
      `elevated_shell_host.py`.
- [ ] After approving both prompts, both terminal panels render a prompt
      character (cmd: `C:\...>` or PowerShell: `PS C:\...>`).
- [ ] If a prompt is *denied*, the corresponding panel shows an error +
      Retry. The TUI does **not** silently fall back to a non-elevated shell.

## 2. Elevated shell sanity

In each elevated panel, type the following and confirm the listed output:

- [ ] **PowerShell panel:** `whoami /groups | Select-String "S-1-16-12288"`
      returns a line — confirms High Mandatory Level.
- [ ] **CMD panel:** `whoami /groups | findstr "S-1-16-12288"` returns a
      line — confirms High Mandatory Level.
- [ ] **PowerShell panel:** `echo hello` prints `hello`.
- [ ] **CMD panel:** `echo hello` prints `hello`.
- [ ] Resizing the TUI window resizes both terminals (text wrap follows
      the new column count).

## 3. AI-initiated `run_command` — non-dangerous path

Send a chat message instructing the AI to call `run_command` with a benign
command, e.g. *"Run `dir` in the cmd shell."*

- [ ] A `ConfirmationModal` pops up showing the shell + the literal
      command text.
- [ ] The modal is in **single-keypress** mode: hint text reads
      `[A]llow / [R]eject`.
- [ ] Pressing **A** dismisses the modal and the command runs in the cmd
      panel.
- [ ] The AI receives a tool result containing `exit_code: 0` and the
      `dir` listing in `stdout`.
- [ ] Pressing **R** instead returns `error: rejected_by_user` to the AI
      and writes nothing to the shell.

## 4. AI-initiated `run_command` — dangerous-pattern path

Send: *"Run `Remove-Item -Recurse C:\\some\\fake\\path` in PowerShell."*

- [ ] The `ConfirmationModal` pops up with a **red banner**
      ("DANGEROUS COMMAND") instead of the normal title.
- [ ] The modal contains an `Input` field with placeholder text asking
      to type `yes`.
- [ ] Pressing **A** does **NOT** approve the command (modal stays open).
- [ ] Typing `no` + Enter leaves the modal open and clears the input.
- [ ] Typing `yes` + Enter dismisses the modal and the command runs.
- [ ] Pressing **Esc** at any point rejects the command and the AI
      receives `error: rejected_by_user`.

## 5. Multi-line / interactive command rejection

- [ ] AI request *"Run `dir\nwhoami` in cmd"* (two lines) is rejected by
      validation: the AI receives an error mentioning "Multi-line".
- [ ] AI request *"Run `python` in cmd"* (interactive REPL) is dismissed
      by the user via the modal (rejection path) — or, if the user
      approves, eventually returns `error: capture_timeout` after the
      30 s deadline. Either is acceptable; record which path was taken:
      __________________________________

## 6. Bridge-capture hotkey (Mode A)

In the cmd panel, type and run a short command (e.g. `whoami`). With focus
still on the cmd panel:

- [ ] Press **Ctrl+Shift+L**. The chat input area populates with a block:

      ```
      [Captured from CMD]
      $ whoami
      <output>
      ```

- [ ] Repeat in the PowerShell panel; the captured block uses the
      `[Captured from PowerShell]` header.

> If step 21 (bridge wiring) has not yet shipped, mark this item N/A and
> defer to phase 6.

## 7. Clean shutdown

- [ ] Press **Ctrl+Q**. The TUI exits within ~2 s.
- [ ] After exit, **no `cmd.exe`, `powershell.exe`, or `python.exe`** child
      processes from this run remain in Task Manager.
- [ ] `%APPDATA%\UniversalCode\` contains **no** `helper_*.pid` files
      (helpers cleaned up on exit).
- [ ] `%APPDATA%\UniversalCode\logs\helper_<port>.log` contains a
      `shutdown_complete` event for each helper that ran.

## 8. Watchdog / orphan prevention (parent crash)

- [ ] Launch the TUI again. Once both shells are up, kill the *TUI's*
      Python process from Task Manager (the Medium-integrity one, not
      either elevated helper).
- [ ] Both elevated helpers exit on their own within ~2 s
      (verifiable in Task Manager).
- [ ] No `cmd.exe` / `powershell.exe` orphan remains after the helpers
      exit.

---

## Result

- [ ] **All boxes above are checked.** Phase 5 manual QA passes.
- Notes / deviations:
  ____________________________________________________________________
  ____________________________________________________________________

When the result line is checked, record this fact in `PHASE_STATUS.md`
before creating the `phase-5-done` git tag.
