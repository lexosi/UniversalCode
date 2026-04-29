# Phase Status

## Phase 3 — AI Chat End-to-End
**Completed steps:** 7, 8, 9, 10, 11  
**Tag:** `phase-3-done`  
**What works now:** DeepSeek and Claude adapters stream responses; thinking-mode regression tested; minimal Textual app with header, footer, and chat panel renders streamed tokens token-by-token; user can send a message and see a response.

## Phase 4 — File Tree & Diffs
**Completed steps:** 12, 13, 14, 15, 16  
**Tag:** `phase-4-done`  
**What works now:** File tree renders current directory; attach to next message works; tool calling pipeline for read_file and propose_diff works for both DeepSeek and Claude; DiffView modal allows applying or rejecting diffs; file system adapter enforces cwd boundaries.  
**Next phase:** Phase 5 (Embedded Admin Terminals) — steps 17, 18, 19, 20.

## Phase 5 — Embedded Admin Terminals
**Completed steps:** 17, 18, 19, 20
**Tag:** `phase-5-done` *(created manually; live UAC QA in `docs/manual_qa_phase_5.md` deferred until a live-app pass)*
**What works now:** Both PowerShell and CMD spawn elevated via the TCP loopback bridge with one-time `secrets.token_urlsafe(32)` authentication, watchdog-based parent-death detection, `TerminateProcess` orphan prevention, and JSON-line per-helper logging; `ConPTYAdapter` supports both non-elevated and elevated modes behind the same `TerminalPort`; AI-initiated `run_command` validates args (clear `ToolArgError` on unknown shell, multi-line, or unbalanced quotes), routes through `ConfirmationModal` (single-keypress for normal, type-confirm "yes" + Enter for dangerous patterns), wraps the command with a marker echo (`__UC_EXIT__:%ERRORLEVEL%` / `:$LASTEXITCODE`), captures stdout up to the prompt, extracts `{stdout, exit_code}`, and surfaces a clean `capture_timeout` if the marker never appears within 30 s.
**Tests:** 91 passed in 29.33 s (full pytest from repo root). New: 8 elevated-bridge tests, 6 confirm tests, 7 modal tests, 12 use-case tests, 4 phase-5 integration tests, plus `tests/adapters/test_conpty_adapter.py` still green.
**Docs:** `docs/elevated_shells.md` (sequence + framing), `docs/security_model.md` (token threat model + `run_command` limitations), `docs/manual_qa_phase_5.md` (UAC checklist).

## Phase 6 — Bridge, Persistence, Polish
**Completed steps:** 21, 22, 23, 24, 25
**Tag:** *pending — live manual QA against `docs/manual_qa_phase_6.md` still to run; tag will be created after that pass.*
**What works now:**
- **Bridge mode A** (`Ctrl+Shift+L`): TerminalPanel implements §7.5 capture (keystroke buffer + prompt-regex match + bounded timeout). `BridgeToChatUseCase` formats captures as `[Captured from <Shell>]\n$ <cmd>\n<output>`. CRLF/LF and ANSI escape sequences are normalised before prompt matching and echo stripping.
- **Bridge mode B** (`Ctrl+Shift+S`): `SelectableRichLog` (RichLog subclass) tracks mouse-down/drag/up selection. v0.1 limitation documented: functional capture, no visual highlight (deferred to v0.2).
- **Bridge mode C** (`Ctrl+H`): `HistoryPanel` collapsible widget; rows posted as `SendRequested` / `CopyRequested` / `DeleteRequested` messages. Copy uses Textual's built-in `App.copy_to_clipboard` (OSC 52) — pyperclip would have been a §3 violation.
- **SQLite persistence** (`SqliteStorageAdapter`, lazy init): every method implemented (sessions, messages, commands, diffs). `LoadProjectContextUseCase` restores the latest session on `on_mount`, re-renders persisted messages into the chat log, and re-populates the history panel. Storage port gained `set_active_session` and `get_latest_session`. `DiffProposal.id` added (default empty; adapter generates a UUID and the value round-trips through `get_diffs` so `update_diff_status` can be called).
- **Polish:** Header shows `UniversalCode | <model> | cwd: <cwd>` (via Textual `title` / `sub_title`). Footer shows all six keybindings (Esc / Ctrl+Q / Ctrl+Shift+L / Ctrl+Shift+S / Ctrl+H / ?). `?` is a priority binding; `App.check_action` suppresses it when an `Input` is focused so text editing keeps the character. Help modal lists every shortcut. `:focus-within` rules give the focused pane a coloured border (`$uc-focus-border`). Theme tokens (`$uc-primary`, `$uc-surface`, `$uc-text`, `$uc-focus-border`) consolidated at the top of `styles.tcss`. `Esc` cancels the in-flight chat turn (§13.1, minimal — partial-message-persist deferred to v0.2).
- **Phase 6 integration test** (`tests/phases/test_phase_6_full.py`): full chat exchange (read_file + propose_diff auto-applied + run_command auto-confirmed via scripted terminal) → mode A capture → close → reboot against same SQLite DB → assert messages and commands re-render. Plus a focused dangerous-pattern modal assertion.
**Tests:** **145 passed** (full pytest from repo root). Phase 6 added 47 tests across:
- `tests/application/test_bridge_to_chat.py` (4)
- `tests/application/test_load_project_context.py` (2)
- `tests/adapters/test_sqlite_adapter.py` (16, full rewrite)
- `tests/tui/test_app_layout.py` (1)
- `tests/tui/test_terminal_panel_capture.py` (4 — incl. CRLF + ANSI fixes)
- `tests/tui/test_bridge_hotkey.py` (3)
- `tests/tui/test_selectable_rich_log.py` (6)
- `tests/tui/test_selection_hotkey.py` (3)
- `tests/tui/test_history_panel.py` (4)
- `tests/tui/test_history_hotkey.py` (5)
- `tests/tui/test_help_modal.py` (5 — incl. `?`-in-Input check_action test)
- `tests/phases/test_phase_6_persistence_reload.py` (1)
- `tests/phases/test_phase_6_full.py` (2)
**Lint / types:** `ruff check universalcode tests` clean, `mypy --strict universalcode` clean across all 53 source files. The pre-existing baseline issues called out in earlier phases were also resolved during this phase (LLMPort `async def` → `def` for AsyncIterator override compat; missing `dict` generics; `_log` shadowing `App._log`; etc.).
**Docs:** `docs/manual_qa_phase_6.md` (live-app §9 acceptance-criteria checklist; to be filled in by the tester).
**Outstanding before `git tag phase-6-done`:**
- Run `docs/manual_qa_phase_6.md` end-to-end against a real `python -m universalcode` session on Windows 11. Tick every box.
- Create the `phase-6-done` git tag.
**Test-only design notes (read these before changing storage or terminal wiring):**
- `build_dependencies` accepts `terminal_factory` and `storage_factory` overrides. `tests/_app_helpers.py::make_stub_dependencies` uses both to keep App tests off the real `%APPDATA%` DB and away from real ConPTY.
- `_make_deps` in `tests/phases/test_phase_6_full.py` deliberately wires *separate* terminal dicts for `Dependencies.terminals` (which feeds `TerminalPanel.compose`) and for `ExecuteAICommandUseCase.terminals`. Production wires the same dict because the real ConPTY pty multiplexes output, but a single scripted terminal in tests is single-consumer and the panel's `_read_pty` background loop drains the queue before the use case sees it.
