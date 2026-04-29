# Manual QA — Phase 6 (Bridge Modes, Persistence, Polish)

This checklist covers the v0.1 **acceptance criteria** from spec §9. The
phase 6 integration test (`tests/phases/test_phase_6_full.py`) covers as
much of this as is reachable from `pytest` (mocked LLM, scripted terminals,
`App.run_test`); the items below verify the same flows against a **live
app** with real network IO, real ConPTY, real UAC, and a real keyboard.

Run this checklist on Windows 11 (24H2 if available) before creating the
`phase-6-done` git tag. Phase 5 manual QA must already be filled in and
the `phase-5-done` tag must already exist.

- **Tester:** ____________________
- **Date:** ____________________
- **Build / commit:** ____________________
- **Windows version:** ____________________

---

## 0. Pre-flight

- [ ] `pytest` has been run on this commit and is fully green
      (record summary count: ______ passed).
- [ ] `ruff check universalcode tests` clean.
- [ ] `mypy --strict universalcode` clean.
- [ ] No orphan `python.exe` / `cmd.exe` / `powershell.exe` processes from
      prior runs in Task Manager.
- [ ] `%APPDATA%\UniversalCode\` contains **no** stale `helper_*.pid` or
      `token_*.tmp` files.

---

## §9 acceptance criteria

### 1. Clean install

- [ ] `pip install -e .` succeeds in a clean venv (no errors, no missing
      build deps).

### 2. App launch

- [ ] `python -m universalcode` launches the TUI.
- [ ] Header shows `UniversalCode | <model> | cwd: <path>`.
- [ ] Footer shows the keybindings (Esc / Ctrl+Q / Ctrl+Shift+L /
      Ctrl+Shift+S / Ctrl+H / ?).

### 3. Elevated terminals

- [ ] Both terminal panels spawn elevated. Two UAC prompts are visible at
      startup (one per panel).
- [ ] After approving both, both panels accept typed input and print a
      prompt character.

### 4. ANSI rendering

- [ ] In a panel, `dir /a` (CMD) or `Get-ChildItem` (PowerShell) renders
      with correct colours and line wrapping.
- [ ] No raw escape sequences (`\x1b[…`) are visible in the panel.

### 5. Bridge mode A (Ctrl+Shift+L)

- [ ] Type `echo hello` + Enter in a panel. Wait for the prompt to return.
- [ ] Press `Ctrl+Shift+L` while the panel still has focus.
- [ ] The chat `Input` is populated with::

          [Captured from CMD]   (or PowerShell)
          $ echo hello
          hello

- [ ] The echoed-command line is **not duplicated** inside the captured
      `<output>` block.

### 6. Bridge mode B (Ctrl+Shift+S)

- [ ] In the same panel, click and drag the mouse to select some output
      text (e.g. one full line of `dir` output).
- [ ] Press `Ctrl+Shift+S`. The chat `Input` receives the selected text
      verbatim (no ANSI bytes).
- [ ] If chat input already had content, the selection is appended after
      a newline (existing content is preserved).
- [ ] (Known v0.1 limitation: the selection has no visible highlight.)

### 7. Bridge mode C — history panel (Ctrl+H)

- [ ] After a few captures (mode A) have happened, press `Ctrl+H`.
- [ ] The history panel appears between the chat log and chat input.
- [ ] Entries are listed **most-recent first**.
- [ ] Each row exposes `[Send]` `[Copy]` `[Delete]`.
- [ ] `Send` appends the formatted block to chat input.
- [ ] `Copy` puts the formatted block in the OS clipboard (paste it into
      another app to verify).
- [ ] `Delete` removes only that row; siblings stay intact.
- [ ] Press `Ctrl+H` again — the panel hides without losing its rows.

### 8. AI streaming

- [ ] Send any message to the AI (default provider, real API key
      configured via `keyring`).
- [ ] The response **streams token-by-token** into the chat log (visibly
      progressive — not a single large drop).

### 9. read_file + propose_diff + DiffView

- [ ] Ask the AI: *"Read `README.md` and propose a small change"*.
- [ ] A `read_file` tool call appears in the chat (rendered as a tool
      message).
- [ ] A `propose_diff` tool call follows; the `DiffViewModal` opens with
      original (left) / patched (right) panes.
- [ ] Press `A`. The modal closes; the file on disk is updated to match
      the diff; the AI receives `{accepted: true}` and continues.
- [ ] Press `R` on a different proposal. The modal closes; the file is
      unchanged; the AI is told it was rejected.

### 10. AI run_command (non-dangerous)

- [ ] Ask the AI: *"Run `dir` in CMD"*.
- [ ] A `ConfirmationModal` appears showing shell + command + `[A]llow / [R]eject`.
- [ ] Press `A`. The command runs in the targeted elevated terminal; the
      AI receives `{stdout, exit_code}` and uses it in its next turn.
- [ ] `exit_code` is `0` for a successful `dir`.

### 11. Dangerous-pattern type-confirm

- [ ] Ask the AI: *"Delete the temp folder recursively with PowerShell"*
      (or otherwise prompt it to issue `Remove-Item -Recurse …`).
- [ ] The `ConfirmationModal` opens in **dangerous mode**: red banner,
      Input field present.
- [ ] Pressing `A` does **not** approve. Typing anything other than `yes`
      and pressing Enter clears the input + shows an error hint.
- [ ] Typing `yes` + Enter approves; the command runs.
- [ ] `Esc` rejects in either mode.

### 12. Persistence reload

- [ ] After at least one user → assistant turn and one `Ctrl+Shift+L`
      capture, close the app cleanly (`Ctrl+Q`).
- [ ] Re-launch `python -m universalcode`.
- [ ] The chat log re-renders with prior user / assistant / tool messages
      in order.
- [ ] `Ctrl+H` shows the prior captured commands in the history panel.

### 13. Mock adapters per port (already verified by pytest)

- [ ] `tests/` contains at least one stub or mock implementation of each
      port (`LLMPort`, `StoragePort`, `FileSystemPort`, `TerminalPort`,
      `SecretsPort`). Confirmed by `tests/_app_helpers.py` +
      `universalcode/adapters/stub_adapters.py`.

### 14. pytest green

- [ ] Full `pytest` is green on this commit (matching pre-flight count).
- [ ] At least one happy-path **and** one failure-path test exist per use
      case and per adapter (spot-check `tests/application/`,
      `tests/adapters/`).

---

## Polish (§10 step 25, beyond §9)

- [ ] `?` opens the help modal listing every keybinding. `Esc` or `?`
      again dismisses it.
- [ ] Pressing `?` while the chat `Input` has focus inserts a `?`
      character — does **not** open the modal.
- [ ] The focused pane (file tree / chat / terminal column) shows a
      coloured border (focus indicator).
- [ ] `Esc` while the AI is streaming cancels the in-flight turn; the
      partial assistant message remains in the chat log followed by a
      `[cancelled]` marker; the input is re-enabled and accepts new turns.

---

## Sign-off

- [ ] All 14 §9 boxes ticked. Polish boxes ticked.
- [ ] `git tag phase-6-done` created.
- [ ] `PHASE_STATUS.md` updated with the final summary.

If any item failed, **do not** tag. Open an issue, fix, re-run from
section 0.
