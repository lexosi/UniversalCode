# UniversalCode — Build Specification

> Spec for an LLM-driven coding agent (DeepSeek via aider) to build a Python TUI from scratch. Read this document fully before generating any code. Do not skip to implementation.

## 1. Mission

Build **UniversalCode**: a Windows-only Python TUI that combines:

- A Claude-Code-style AI chat with file-tree awareness and diff application.
- Two embedded admin shells (PowerShell + CMD) running inside the same TUI window.
- A bridge that lets the user pipe commands and outputs from either shell into the AI chat.
- Optional AI-initiated command execution into either shell, gated by explicit confirmation.

The product must feel as fluid and minimal as Claude Code. No bloat. No placeholder UI.

## 2. Hard Constraints

- **OS:** Windows 11 only. No cross-platform code paths.
- **Language:** Python 3.11+.
- **Code, comments, docstrings, identifiers, logs, UI strings:** English.
- **Architecture:** Hexagonal (Ports & Adapters). Strictly enforced (see §4).
- **TUI:** `textual` (not bare `rich` — multi-pane interactivity is required).
- **Embedded terminals:** `pywinpty` (ConPTY).
- **Persistence:** SQLite via `aiosqlite`.
- **Secrets:** Windows Credential Manager via `keyring`. `.env` only as a dev fallback.
- **External services allowed:** DeepSeek API (V4 family), Anthropic Claude API. Nothing else.
- **DeepSeek model family:** V4 Preview (released 2026-04-23). Use `deepseek-v4-pro` or `deepseek-v4-flash`. Do NOT use the legacy `deepseek-chat` / `deepseek-reasoner` aliases — they are deprecated on 2026-07-24.

## 3. Tech Stack (locked)

| Concern | Choice |
|---|---|
| TUI framework | `textual` |
| Terminal emulation | `pywinpty` (ConPTY) |
| HTTP / SSE streaming | `httpx` (async) |
| Storage | SQLite via `aiosqlite` |
| Secrets | `keyring` |
| Config | `tomli` (read) + `tomli_w` (write) |
| Diff parsing & apply | `unidiff` + a thin custom apply layer |
| Tests | `pytest` + `pytest-asyncio` |
| Packaging | `pyproject.toml` (PEP 621) |
| Logging | stdlib `logging` + JSON formatter |

If a library outside this list is needed, **stop and ask** before adding it.

## 4. Architecture: Hexagonal

### File tree (target)

```
universalcode/
├── pyproject.toml
├── README.md
├── .env.example
├── docs/
│   ├── architecture.md
│   ├── elevated_shells.md
│   └── security_model.md
├── universalcode/
│   ├── __init__.py
│   ├── __main__.py
│   ├── domain/
│   │   ├── __init__.py
│   │   ├── chat.py
│   │   ├── terminal.py
│   │   ├── diff.py
│   │   ├── file_tree.py
│   │   └── tool.py
│   ├── ports/
│   │   ├── __init__.py
│   │   ├── llm_port.py
│   │   ├── terminal_port.py
│   │   ├── storage_port.py
│   │   ├── filesystem_port.py
│   │   └── secrets_port.py
│   ├── application/
│   │   ├── __init__.py
│   │   ├── send_message.py
│   │   ├── execute_ai_command.py
│   │   ├── apply_diff.py
│   │   ├── bridge_to_chat.py
│   │   ├── load_project_context.py
│   │   └── security/
│   │       ├── __init__.py
│   │       └── confirm.py
│   ├── adapters/
│   │   ├── __init__.py
│   │   ├── llm/
│   │   │   ├── __init__.py
│   │   │   ├── deepseek_adapter.py
│   │   │   ├── claude_adapter.py
│   │   │   └── _http.py
│   │   ├── terminal/
│   │   │   ├── __init__.py
│   │   │   └── conpty_adapter.py
│   │   ├── storage/
│   │   │   ├── __init__.py
│   │   │   ├── sqlite_adapter.py
│   │   │   ├── schema.sql
│   │   │   └── migrations/
│   │   ├── filesystem/
│   │   │   ├── __init__.py
│   │   │   └── local_fs_adapter.py
│   │   └── secrets/
│   │       ├── __init__.py
│   │       └── keyring_adapter.py
│   ├── infrastructure/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── di.py
│   │   └── logging.py
│   └── tui/
│       ├── __init__.py
│       ├── app.py
│       ├── styles.tcss
│       ├── widgets/
│       │   ├── __init__.py
│       │   ├── chat_panel.py
│       │   ├── terminal_panel.py
│       │   ├── file_tree_panel.py
│       │   ├── diff_view.py
│       │   ├── confirmation_modal.py
│       │   └── pending_action_panel.py
│       └── screens/
│           ├── __init__.py
│           └── main_screen.py
└── tests/
    ├── __init__.py
    ├── domain/
    ├── application/
    └── adapters/
```

### Layer rules

- **`domain/`** — pure dataclasses + enums. **Zero imports from any other layer**, no IO, no async.
- **`ports/`** — abstract base classes or `typing.Protocol` declaring interfaces. Domain types only in signatures.
- **`application/`** — use cases. Receive ports via constructor injection. Orchestrate domain + ports. **No framework imports** (no `textual`, no `httpx`, no `aiosqlite`).
- **`adapters/`** — concrete implementations of ports. May import external libs.
- **`infrastructure/`** — config loading, DI composition root, logging setup.
- **`tui/`** — Textual widgets and screens. Receives use cases via DI from `infrastructure/di.py`. **Must never import from `adapters/` directly.**

### Dependency direction

```
tui  →  application  →  ports  ←  adapters
                ↑
             domain
```

Composition happens once, in `infrastructure/di.py`. Nowhere else.

## 5. v0.1 Scope

### 5.1 Three-pane main screen

Textual `Screen` with this layout:

```
┌─────────────────────────────────────────────────────────────────┐
│ Header: UniversalCode | model: deepseek-chat | cwd: F:\...     │
├──────────────┬──────────────────────────────┬──────────────────┤
│              │                              │  PowerShell      │
│  File Tree   │       AI Chat                │  (admin)         │
│  (left)      │       (center)               ├──────────────────┤
│              │                              │  CMD             │
│              │                              │  (admin)         │
├──────────────┴──────────────────────────────┴──────────────────┤
│ Footer: keybindings | status                                    │
└─────────────────────────────────────────────────────────────────┘
```

- Default sizes: file tree 20%, chat 50%, terminal column 30% (split 50/50 vertically).
- Resizable splits via Textual containers.
- Focus cycling: `Tab` / `Shift+Tab`. Active pane shows a colored border.
- All keybindings visible in the footer; full list in a `?` help modal.

### 5.2 Embedded admin terminals

Two `TerminalPanel` widgets (PowerShell, CMD). Each:

- On mount, spawns its shell **elevated**. The user sees a UAC prompt per terminal at startup.
- Communicates with the shell via `pywinpty.PtyProcess`.
- Renders ANSI output via Textual's built-in ANSI support (verify and use; otherwise fall back to a `RichLog` with `markup=False, highlight=False` and feed `rich.text.Text.from_ansi`).
- Forwards keystrokes from the focused pane to pty stdin.
- Resizes the pty when the widget resizes (`pty.setwinsize`).
- If UAC is denied, the panel shows an error and a `Retry` button. **Do not silently fall back to a non-elevated shell.**

See §7.2 for the elevation mechanism.

### 5.3 AI chat

Single session in v0.1. Required features:

1. **Streaming.** Tokens render as they arrive. SSE for DeepSeek; native event stream for Claude.
2. **Markdown + syntax highlighting.** Assistant messages render through Textual's `Markdown` widget. Code blocks must be syntax-highlighted.
3. **Custom system prompt.** Editable via a settings modal. Default in `config.toml`.
4. **File attachments via the file tree.** Right-click in the tree → "Attach to next message". The file content is appended to the next user message with a clear `[Attached: relative/path.ext]` header.

### 5.4 File tree + diffs (Claude-Code-style)

- File tree shows current working directory recursively. Respects `.gitignore`.
- The AI is exposed three tools (function calling):
  - `read_file(path: str) -> str`
  - `propose_diff(path: str, unified_diff: str) -> {accepted: bool, reason?: str}`
  - `run_command(shell: 'powershell'|'cmd', command: str) -> {stdout: str, exit_code: int}` — see §5.5.
- Tool calling normalization: define one internal `Tool` schema (name, description, JSON-Schema parameters). Each LLM adapter serializes to its provider format and parses tool calls back into a unified domain `ToolCall`.
- When the AI calls `propose_diff`:
  1. The diff opens in a `DiffView` modal (left: original, right: proposed).
  2. User presses `A` to apply or `R` to reject.
  3. On apply, the diff is written via `FileSystemPort.apply_diff` and a tool result is sent back to the AI.
  4. On reject, a tool result tells the AI it was rejected and prompts an alternative.
- Reading files outside `cwd` is denied at the port level.

### 5.5 AI-initiated command execution

When the AI calls `run_command`:

1. A `ConfirmationModal` shows the command text and target shell.
2. If the command matches any pattern in `config.security.dangerous_patterns`, the modal switches to **type-confirm** mode: user types `yes` and presses Enter.
3. Otherwise, single keypress: `A` to allow, `R` to reject.
4. On approval, the command is written to the target shell's pty stdin (with `\r`). Output is captured up to the next prompt match (see §7.5).
5. A tool result is returned: `{stdout, exit_code}`. `exit_code` for PowerShell via `$LASTEXITCODE`; for CMD via `%ERRORLEVEL%`. The wrapper appends a marker echo to capture this reliably.
6. Every executed command is also recorded in the `commands` SQLite table.

Default `dangerous_patterns` (regex, case-insensitive):

```toml
dangerous_patterns = [
  "\\brm\\s+-rf",
  "Remove-Item.*-Recurse",
  "\\bformat\\s+[A-Z]:",
  "\\bdel\\s+/[FQS]",
  "\\bshutdown\\b",
  "\\breg\\s+delete\\b",
  "Set-ExecutionPolicy",
  "Invoke-WebRequest.*\\|.*Invoke-Expression",
  "\\biex\\s",
  "\\bdiskpart\\b",
  "\\bcipher\\b.*\\/w",
]
```

User can edit this list in `config.toml`.

### 5.6 Bridge: terminal → chat (three modes)

**Mode A — Hotkey "send last command + output":**
- Keybinding: `Ctrl+Shift+L` while focus is on a terminal pane.
- Captures the most recent user-typed command and its output (everything between the user's Enter and the next shell prompt).
- Inserts a formatted block into the chat input area:
  ```
  [Captured from PowerShell]
  $ <command>
  <output>
  ```

**Mode B — Selection + send:**
- User selects text in any terminal pane with the mouse.
- Keybinding: `Ctrl+Shift+S` sends the selection to the chat input.

**Mode C — History panel:**
- Collapsible panel toggled with `Ctrl+H`.
- Lists every captured command (Mode A) for the session.
- Each row has actions: `Send to chat`, `Copy`, `Delete`.

### 5.7 Persistence (SQLite)

`adapters/storage/schema.sql`:

```sql
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    title TEXT,
    system_prompt TEXT,
    model TEXT NOT NULL,
    cwd TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    role TEXT NOT NULL CHECK (role IN ('system','user','assistant','tool')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS commands (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    shell TEXT NOT NULL CHECK (shell IN ('powershell','cmd')),
    command TEXT NOT NULL,
    output TEXT,
    exit_code INTEGER,
    captured_at TEXT NOT NULL,
    sent_to_chat INTEGER NOT NULL DEFAULT 0,
    initiated_by TEXT NOT NULL CHECK (initiated_by IN ('user','ai'))
);

CREATE TABLE IF NOT EXISTS diffs (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    file_path TEXT NOT NULL,
    unified_diff TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending','applied','rejected')),
    proposed_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE INDEX idx_messages_session ON messages(session_id, created_at);
CREATE INDEX idx_commands_session ON commands(session_id, captured_at);
```

- DB file: `%APPDATA%\UniversalCode\universalcode.db`.
- **Migrations are mandatory from v0.1.** Do not embed `CREATE TABLE` statements in adapter code. Implement:
  - A dedicated table `schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL, name TEXT NOT NULL)`.
  - Numbered SQL files in `adapters/storage/migrations/` (`0001_initial.sql`, `0002_*.sql`, ...). v0.1 ships only `0001_initial.sql` containing the schema above.
  - A `MigrationRunner` in `adapters/storage/migrations.py` that, on startup, reads the migrations folder, compares against `schema_migrations`, and applies pending migrations in order, each inside its own transaction.
  - The runner must be idempotent: running twice applies nothing the second time.
  - Tests: one happy-path (fresh DB → applies `0001` → row exists in `schema_migrations`), one failure-path (a migration that raises mid-script aborts and rolls back, leaving DB in pre-migration state).
- Future schema changes = a new numbered file. Never edit an existing migration after it has shipped.

### 5.8 Security gate

All AI actions pass through `application/security/confirm.py`:

| Action | Gate behavior |
|---|---|
| `read_file` (inside cwd) | Auto-allow |
| `read_file` (outside cwd) | Reject at port level |
| `propose_diff` | Always show DiffView, require `A` keypress |
| `run_command` (non-dangerous) | ConfirmationModal, single `A` keypress |
| `run_command` (dangerous pattern match) | Type-confirm: user types `yes` |

## 6. Non-Goals (do NOT implement in v0.1)

- Multi-model UI switcher. Provider chosen via `config.toml`. Both Claude and DeepSeek adapters ship in v0.1.
- Local LLM adapter (LM Studio). Port lives, adapter is v0.2.
- Multiple chat sessions / sidebar.
- Regenerate / edit message.
- Global system hotkey (input capture outside the app window).
- Cross-platform support.
- Auth / multi-user.
- Auto-update.
- Per-hunk diff acceptance (whole-file accept/reject only).

## 7. Critical Implementation Notes

### 7.1 ConPTY in Textual

`pywinpty` is synchronous. Per terminal panel:

- One reader thread loops `pty.read()` and posts `OutputReceived` messages to the widget via `app.call_from_thread` or `widget.post_message`.
- Writes happen from the UI event loop directly via `pty.write`.
- `pty.setwinsize(rows, cols)` on every widget resize.

### 7.2 Spawning elevated shells

`pywinpty` cannot directly attach to a process spawned through UAC because UAC creates a separate session. Two viable approaches — implement option **A** unless it fails functional testing on Windows 11 24H2:

**Option A — Local TCP bridge with one-time token (recommended):**
1. The TUI generates a random 32-byte token and starts a TCP listener on `127.0.0.1:<random_port>`.
2. The TUI invokes `ShellExecuteW` with verb `runas` to launch a small helper script `elevated_shell_host.py` (shipped with the package), passing port + token as args.
3. The helper, now elevated, opens a ConPTY for `powershell.exe` (or `cmd.exe`), connects to the TCP listener, authenticates with the token, and proxies pty IO over the socket.
4. The TUI's `ConPTYAdapter` uses the socket as its IO channel. Resize events are framed as control messages.

**Option B — Named pipe fallback:**
Same idea but with named pipes (`\\.\pipe\universalcode_<random>`) instead of TCP. Use if TCP-on-loopback runs into Windows Defender rules.

Document the chosen approach in `docs/elevated_shells.md` with a sequence diagram.

### 7.3 Streaming and DeepSeek V4 thinking mode

DeepSeek V4 SSE: parse `data: ` lines, ignore `[DONE]`. The OpenAI-compatible endpoint is `https://api.deepseek.com/v1/chat/completions`.

Claude streaming: handle `message_start`, `content_block_start`, `content_block_delta`, `content_block_stop`, `message_delta`, `message_stop`.

**DeepSeek V4 thinking mode — critical rules:**

- Thinking mode is enabled per request via `extra_body={"thinking": {"type": "enabled"}}` and `reasoning_effort` set to `"high"` or `"max"`.
- When thinking mode is enabled, the API returns `reasoning_content` alongside `content`.
- **In multi-turn conversations that involve tool calls, `reasoning_content` from the previous assistant turn MUST be sent back in the next request, or the API returns HTTP 400.** This is the single most common foot-gun. Encode this contract in the adapter and write a regression test for it.
- If a turn did NOT involve a tool call, `reasoning_content` from that turn does not need to be re-sent (the API will ignore it if you do).
- Thinking mode does not support `temperature`, `top_p`, `presence_penalty`, or `frequency_penalty`. Setting them is silently ignored.

**Both adapters expose the same internal interface:**

```python
async def stream(
    self,
    messages: list[Message],
    tools: list[Tool] | None = None,
    system: str | None = None,
    thinking: bool = False,
    reasoning_effort: Literal["low", "high", "max"] | None = None,
) -> AsyncIterator[StreamEvent]: ...
```

`StreamEvent` is a domain sealed type with variants: `TextDelta(text)`, `ReasoningDelta(text)`, `ToolCallStart(id, name)`, `ToolCallDelta(id, args_json_chunk)`, `ToolCallEnd(id)`, `Done`, `Error(message)`.

The Claude adapter ignores `thinking` / `reasoning_effort` for v0.1 (Claude has its own extended-thinking API; out of scope here). DeepSeek adapter implements both fully.

### 7.4 Tool-call normalization

Define one internal `Tool` schema:

```python
@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters_json_schema: dict[str, Any]
```

Each adapter is responsible for:
- Serializing `Tool` to its provider's tool format.
- Parsing provider tool-call deltas back into unified `ToolCall(id, name, args: dict)`.

### 7.5 Prompt detection (for command capture)

Default regexes (configurable):

- PowerShell: `^PS [A-Za-z]:\\.*?> $`
- CMD: `^[A-Za-z]:\\.*?>$`

Capture algorithm:

1. Buffer keystrokes sent to pty until Enter (`\r`).
2. The line just before Enter is "the command".
3. From that point, accumulate stdout until the next prompt match.
4. Everything in between is "the output".
5. Emit `CommandCaptured(shell, command, output, captured_at, initiated_by='user')`.
6. For AI-initiated commands (§5.5), also append a marker echo to extract `exit_code` reliably:
   - PowerShell: `; Write-Host "__UC_EXIT__:$LASTEXITCODE"`
   - CMD: `& echo __UC_EXIT__:%ERRORLEVEL%`
   The wrapper strips the marker line from `stdout` before returning.

Document known limitations (multi-line continuations, interactive subprocesses) in `docs/security_model.md`.

## 8. Configuration

`%APPDATA%\UniversalCode\config.toml` (auto-created on first run with defaults):

```toml
[app]
cwd = "F:\\proyectosprog"
theme = "dark"

[llm]
provider = "deepseek"   # "deepseek" | "anthropic"
deepseek_model = "deepseek-v4-pro"     # or "deepseek-v4-flash" for cheaper/faster
deepseek_thinking_enabled = false      # set true for complex agentic tasks
deepseek_reasoning_effort = "high"     # "low" | "high" | "max" (only used when thinking_enabled)
anthropic_model = "claude-sonnet-4-6"
default_system_prompt = "You are a senior pair-programming assistant working inside a Windows TUI. Be concise. Prefer minimal diffs. Ask before destructive actions."

[terminals]
powershell_prompt_regex = "^PS [A-Za-z]:\\\\.*?> $"
cmd_prompt_regex = "^[A-Za-z]:\\\\.*?>$"

[security]
allow_read_outside_cwd = false
dangerous_patterns = [
  "\\brm\\s+-rf",
  "Remove-Item.*-Recurse",
  "\\bformat\\s+[A-Z]:",
  "\\bdel\\s+/[FQS]",
  "\\bshutdown\\b",
  "\\breg\\s+delete\\b",
  "Set-ExecutionPolicy",
  "Invoke-WebRequest.*\\|.*Invoke-Expression",
  "\\biex\\s",
  "\\bdiskpart\\b",
  "\\bcipher\\b.*\\/w",
]

[storage]
db_path = "{APPDATA}\\UniversalCode\\universalcode.db"
```

API keys live in Windows Credential Manager via `keyring`:
- Service: `UniversalCode`
- Usernames: `deepseek_api_key`, `anthropic_api_key`

On first run, missing keys trigger a Textual modal asking for them; the modal saves via `keyring`.

## 9. Acceptance Criteria

v0.1 is "done" when:

1. `pip install -e .` succeeds in a clean venv.
2. `python -m universalcode` launches the TUI.
3. Both terminals spawn elevated (UAC prompts visible) and accept input.
4. ANSI colors and line wrapping render correctly in both terminals.
5. `Ctrl+Shift+L` captures the last command + its output and posts the formatted block to the chat input.
6. `Ctrl+Shift+S` sends the current terminal selection to the chat input.
7. `Ctrl+H` toggles the history panel; entries can be sent / copied / deleted.
8. Sending a message to the AI streams a response visibly token-by-token.
9. Asking the AI to "read README.md and propose a small change" produces:
   - A `read_file` tool call shown in the chat.
   - A `propose_diff` tool call.
   - A DiffView modal that, on `A`, writes the file and confirms back to the AI.
10. Asking the AI to "run `dir` in CMD" produces a `ConfirmationModal`; on `A` the command runs and the AI receives `{stdout, exit_code}`.
11. A command matching a `dangerous_patterns` entry forces type-confirm (`yes`).
12. Closing and reopening the app loads the previous session's messages from SQLite.
13. Every port has at least one mock adapter under `tests/`.
14. `pytest` passes with at least one happy-path and one failure-path test per use case and per adapter.

## 10. Implementation Order

Build in this exact order. Each step ends with a working commit and passing tests.

1. `pyproject.toml`, package skeleton, `python -m universalcode` printing `ok`.
2. `domain/` types.
3. `ports/` interfaces.
4. `infrastructure/config.py` + `infrastructure/di.py` (with stub adapters).
5. `adapters/storage/migrations.py` (`MigrationRunner`) + `migrations/0001_initial.sql` + `adapters/storage/sqlite_adapter.py` (uses runner on init) + tests for both. No raw `CREATE TABLE` outside migration files.
6. `adapters/secrets/keyring_adapter.py` + tests.
7. `adapters/llm/deepseek_adapter.py` non-streaming, `deepseek-v4-pro`, no thinking + tests with `httpx.MockTransport`.
8. DeepSeek streaming. Then add thinking-mode support with correct `reasoning_content` round-tripping in multi-turn tool calls (regression test mandatory).
9. `adapters/llm/claude_adapter.py` (parity with DeepSeek).
10. `application/send_message.py` + tests.
11. Minimal Textual app: header, footer, chat panel only. Streaming visible end-to-end.
12. `adapters/filesystem/local_fs_adapter.py` + tests.
13. File tree widget. Right-click "attach to next message" works.
14. Tool-calling pipeline: `read_file` and `propose_diff` end-to-end for DeepSeek.
15. `DiffView` modal + apply/reject flow + `application/apply_diff.py`.
16. Same tool-calling pipeline for Claude.
17. `adapters/terminal/conpty_adapter.py` (non-elevated first; smoke test).
18. Terminal panel widget rendering pty output, forwarding keystrokes, resize.
19. Elevation: implement chosen mechanism from §7.2. Verify UAC.
20. `run_command` tool + `ConfirmationModal` + dangerous-pattern type-confirm.
21. Bridge mode A (hotkey capture) + `application/bridge_to_chat.py`.
22. Bridge mode B (selection send).
23. Bridge mode C (history panel).
24. Persistence wiring: load last session on startup; persist all messages, commands, diffs.
25. Polish: footer keybindings, status bar, focus indicators, theme tokens, `?` help modal.

Do not skip ahead. Each step compiles, runs, and ships its tests before the next.

## 10.1 Phase Grouping

The 25 steps in §10 are grouped into 6 phases. Each phase ends with a functional checkpoint: a runnable, testable state of the app that can be picked up later without losing context.

**Phase boundary protocol:**

1. After completing the last step of a phase, run the full `pytest` suite and confirm green.
2. Run the **phase integration test** for that phase (see table below). If it fails, the phase is not done — fix before tagging.
3. Create a git tag: `git tag phase-<N>-done -m "Phase <N>: <name> complete"`.
4. Update `PHASE_STATUS.md` (see end of §10.1).
5. Stop and wait for explicit confirmation before starting the next phase. Do not auto-advance across phase boundaries even if the user says "continue".
6. When resuming a session, the user will state the current phase and the last completed step. Acknowledge and resume from there.

| Phase | Steps | Name | Checkpoint (must work at end of phase) | Phase integration test (location) |
|---|---|---|---|---|
| 1 | 1–4 | Skeleton | `python -m universalcode` runs and prints `ok`. Domain types, ports, config loader, and DI composition root exist. Stub adapters wire through DI without errors. | `tests/phases/test_phase_1_skeleton.py` — boots the app via `__main__`, asserts `ok` is printed, asserts DI container resolves every port to a stub adapter without raising. |
| 2 | 5–6 | Persistence & Secrets | `MigrationRunner` applies `0001_initial.sql` on a fresh DB, idempotent on second run. `keyring_adapter` stores and retrieves API keys from Windows Credential Manager. Both have happy-path and failure-path tests. | `tests/phases/test_phase_2_persistence.py` — creates a temp DB, runs migrations, asserts all tables and indexes exist; runs migrations again, asserts no error and no duplicate rows in `schema_migrations`; round-trips a fake API key through `keyring_adapter`. |
| 3 | 7–11 | AI Chat End-to-End | DeepSeek adapter streams responses (with thinking-mode round-trip test passing). Claude adapter at parity. Minimal Textual app with header + footer + chat panel renders streamed tokens visibly. User can send a message and see a response. | `tests/phases/test_phase_3_chat.py` — using `httpx.MockTransport` returning a canned SSE stream, drives `send_message` through both adapters and asserts the stream of `StreamEvent`s matches expected order; uses Textual's `App.run_test()` to drive the chat panel and assert streamed text appears in the widget. |
| 4 | 12–16 | File Tree & Diffs | File tree widget shows cwd respecting `.gitignore`. AI can call `read_file` and `propose_diff`. DiffView modal applies or rejects diffs. Works for both DeepSeek and Claude. | `tests/phases/test_phase_4_diffs.py` — in a temp project dir with a real file, mock the LLM adapter to emit a `read_file` tool call followed by a `propose_diff` tool call; assert tool result for `read_file` matches file contents; auto-confirm the DiffView; assert the file on disk reflects the diff and a row exists in the `diffs` table with status `applied`. |
| 5 | 17–20 | Embedded Admin Terminals | Both PowerShell and CMD spawn elevated via the TCP-bridge mechanism (§7.2 Option A). Terminal panels render ANSI output, forward keystrokes, resize correctly. AI can call `run_command` with confirmation modal; dangerous patterns force type-confirm. | `tests/phases/test_phase_5_terminals.py` — spawns a non-elevated ConPTY (elevation requires UAC and is excluded from automated tests; document this limitation), runs `echo hello`, asserts captured output; mocks the LLM emitting a `run_command` tool call, auto-confirms the modal, asserts command runs and `{stdout, exit_code}` is returned; asserts a dangerous pattern (`Remove-Item -Recurse`) triggers type-confirm mode in the modal. **Manual verification required for actual UAC elevation — record steps in `docs/manual_qa_phase_5.md` and execute before tagging.** |
| 6 | 21–25 | Bridge, Persistence Wiring & Polish | All three bridge modes work (hotkey, selection, history panel). Sessions, messages, commands, and diffs persist to SQLite and reload on next launch. Footer keybindings, status bar, focus indicators, theme tokens, and `?` help modal are in place. v0.1 acceptance criteria (§9) all pass. | `tests/phases/test_phase_6_full.py` — full end-to-end: boots the app, simulates a chat exchange that triggers a `read_file`, a `propose_diff` (auto-applied), and a `run_command` (auto-confirmed); triggers bridge mode A (hotkey capture); shuts down the app; reboots; asserts the previous session's messages, commands, and diffs are loaded from SQLite. **In addition, a manual run-through of all 14 acceptance criteria in §9 is required before tagging — record results in `docs/manual_qa_phase_6.md`.** |

**Edge case ownership by phase (§13):**

- §13.4 (first-run flow) and §13.6 (logging) are implemented in **Phase 1** as part of `infrastructure/config.py` and `infrastructure/logging.py`.
- §13.5 (path canonicalization) is implemented in **Phase 4** as part of the `local_fs_adapter` and tested in the Phase 4 integration test (add a symlink-rejection assertion).
- §13.1 (streaming cancellation) is implemented in **Phase 3** when the chat panel first handles streams.
- §13.2 (shell cwd) and §13.3 (clean shutdown) are implemented in **Phase 5** alongside the elevated terminals.

Each phase integration test must include an assertion covering its assigned edge cases.

**Rules for phase integration tests:**

- They live under `tests/phases/` and are run as part of the regular `pytest` invocation.
- They must use real adapters wherever possible. Only the network boundary (HTTP to LLM providers) and elevation (UAC) may be mocked or excluded.
- A failing phase integration test blocks the phase tag. No exceptions, no "fix it next phase".
- The Textual UI parts use `App.run_test()` (Textual's official testing harness). Do not snapshot pixels; assert on widget state and content.
- Network-bound tests use `httpx.MockTransport` with canned responses captured from a real API call once and stored in `tests/fixtures/`.

**Resume-friendly state at every phase boundary:**

- A `PHASE_STATUS.md` file at the repo root, updated at each phase completion, listing: phase number, phase name, completed steps, current git tag, a one-sentence "what works now" summary, and the recommended context set for the next phase (see §10.2).
- This file is the source of truth for resuming work after any gap.

## 10.2 Context Hygiene Between Phases

aider tends to accumulate files in its chat context as a project grows, which silently degrades reasoning quality and burns tokens. To prevent this, at the end of every phase boundary:

1. List every file currently in the aider chat context.
2. Propose which files should be `/drop`-ped before the next phase starts. Default rule: drop everything not directly required by the next phase's steps. Domain types and ports are usually worth keeping; specific adapter implementations from previous phases are usually worth dropping.
3. Wait for user confirmation before running the `/drop` commands.
4. Record the resulting "context set" for the next phase in `PHASE_STATUS.md`.

## 10.3 Pre-Implementation Design Reviews

Before writing code for any step marked **CRITICAL**, output a short design review (target: 1 short paragraph, max ~150 words) covering:

- The approach you are about to take.
- The single most likely failure mode and how you will detect it early.
- Any platform-specific gotchas relevant to Windows 11.

Then stop and wait for user confirmation before writing code.

**Steps marked CRITICAL:**

- **Step 5** (MigrationRunner) — review transaction boundaries and rollback semantics on partial failure.
- **Step 8** (DeepSeek streaming + thinking-mode round-tripping) — review how `reasoning_content` is stored and re-submitted in tool-call multi-turn turns.
- **Step 17** (ConPTY adapter) — review the read-thread / event-loop boundary and how backpressure is handled when the UI lags behind pty output.
- **Step 19** (Elevated shell via TCP bridge) — review specifically:
  - Bind address (must be `127.0.0.1` only, never `0.0.0.0`).
  - Whether Windows Defender Firewall will prompt for the loopback listener under default Windows 11 24H2 settings, and the planned fallback if it does (a silent drop produces a hung daemon — must be detected and surfaced as a clear error to the user).
  - Token rotation if the helper process is restarted.
  - Cleanup on app crash (no orphan elevated helper processes).
- **Step 20** (Prompt regex + AI command execution wrapper) — review the marker-echo strategy for `exit_code` capture and how multi-line commands and interactive subprocesses are handled (or explicitly excluded with a documented limitation).

For non-critical steps, skip the design review and proceed directly.

## 11. Working Agreement

- Be laconic. No lectures on software engineering, no unrequested explanations of why a pattern is good — assume the user already knows. Execute, test, report.
- When a test fails: attempt one fix. If a second attempt also fails, stop and ask before continuing. Never enter "fix the symptom" loops.
- Small commits, one logical change each. Conventional Commits (`feat:`, `fix:`, `refactor:`, `test:`, `docs:`, `chore:`).
- After each step in §10, run `pytest` and report the summary before continuing.
- If a design decision is ambiguous, **stop and ask** instead of guessing. Especially: §7.2 elevation mechanism, prompt-regex edge cases, provider tool-call schema differences.
- Never invent dependencies. If a library outside §3 is needed, propose it and wait for approval.
- All identifiers, comments, docstrings, UI strings in English.
- No placeholder code (`# TODO: implement`). Either implement or stop and ask.
- Each new module gets at least one happy-path test and one failure-path test in the same step.
- Type hints on every public function. `from __future__ import annotations` at the top of every module.
- `ruff` clean and `mypy --strict` clean before each commit.
- At the end of every phase boundary defined in §10.1: full `pytest` green, phase integration test green, manual QA done where listed, `PHASE_STATUS.md` updated, `phase-<N>-done` git tag created. Then stop. Do not cross a phase boundary without explicit user confirmation.

## 12. Resolved Decisions

These were open questions during spec drafting. All are now resolved. Do not re-ask; implement directly.

1. **Elevation mechanism (§7.2):** Option A — TCP loopback bridge with a one-time random token. Implement `elevated_shell_host.py` as a small helper script shipped with the package. Document the sequence in `docs/elevated_shells.md`. Only fall back to Option B (named pipes) if loopback TCP fails functional testing on Windows 11 24H2; report the failure first before switching.

2. **DeepSeek default model (§8):** `deepseek-v4-pro`. Spec assumes V4 family throughout. Do not use deprecated aliases (`deepseek-chat`, `deepseek-reasoner`).

3. **DeepSeek thinking mode (§7.3, §8):** `deepseek_thinking_enabled = false` by default in v0.1. Adapter code must fully implement thinking-mode round-tripping (including correct `reasoning_content` re-submission in multi-turn tool calls) and be covered by a regression test, but the feature ships disabled. Enabling will be a v0.2 toggle once the rest of the pipeline is stable.

4. **Claude default model (§8):** `claude-sonnet-4-6`. If the Anthropic API rejects this identifier on first call, do NOT silently fall back to another model — surface the error and stop, asking the user to confirm via Anthropic's current docs.

5. **Default `cwd` (§8):** `F:\\proyectosprog`. Note the escaped backslashes in TOML.

If during implementation a sixth ambiguity surfaces that is not addressed by §1–§11, follow §11 ("stop and ask") rather than guessing.

## 13. Operational Edge Cases

These are runtime behaviors that are easy to overlook but cause real pain in daily use. Implement explicitly; do not leave to default.

### 13.1 Streaming cancellation

- `Esc` while focus is on the chat panel and a stream is in-flight cancels the stream.
- Implementation: each call to `LLMPort.stream(...)` runs as an `asyncio.Task` owned by the chat widget. On cancel, the task is cancelled, the partial assistant message is preserved in the chat history with a `[cancelled]` marker, and the HTTP connection is closed cleanly via `httpx`'s cancellation handling.
- A cancelled stream must not corrupt the session: the partial message is persisted to SQLite with `metadata_json = {"cancelled": true}`. The next user turn proceeds normally.
- Tool calls in flight at cancellation time: if the AI was mid-`ToolCallDelta`, discard the partial tool call (do not execute). If a tool was already executing (e.g. `run_command` mid-shell), let it finish; the result is recorded but no follow-up turn is generated.

### 13.2 Embedded shell working directory

- Both PowerShell and CMD spawn with their working directory set to `config.app.cwd` (default `F:\proyectosprog`).
- If the configured cwd does not exist at startup, log a warning and fall back to `%USERPROFILE%`. Do not crash.
- The terminal panel header displays the current shell cwd, updated live (poll on prompt match).
- A keybinding `Ctrl+Shift+D` syncs the focused shell's cwd to the app's `cwd` (sends `cd <path>` + Enter).

### 13.3 Clean shutdown

- On app exit (window close, `Ctrl+Q`, or fatal error), the shutdown sequence is:
  1. Cancel any in-flight LLM stream.
  2. Send `exit\r` to each pty, wait up to 2 seconds for graceful exit.
  3. If still alive, terminate the elevated helper process via the TCP bridge control channel (a `shutdown` control message).
  4. If the helper does not respond within 2 more seconds, the helper terminates the pty's child process via `TerminateProcess` and exits.
  5. Close SQLite connections, flush logs, exit.
- A signal handler (`SIGINT`, `SIGBREAK`) triggers the same sequence.
- Orphaned elevated helper processes are unacceptable. The helper writes its own PID to `%APPDATA%\UniversalCode\helper_<port>.pid` on startup and removes it on clean exit. On app startup, scan for stale PID files and kill any matching process before spawning new helpers.

### 13.4 First-run flow

On startup, `infrastructure/config.py` runs this sequence:

1. If `%APPDATA%\UniversalCode\config.toml` does not exist, create it with the defaults from §8 and proceed.
2. If `cwd` in config does not exist on disk, show a Textual modal: "Default working directory `<path>` not found. Choose a valid directory or accept fallback (`%USERPROFILE%`)." Persist the user's choice.
3. Check for required API keys via `keyring`:
   - If `provider = "deepseek"` and `deepseek_api_key` is missing → modal asking for it. Cannot dismiss without entering a key or switching provider.
   - Same for `anthropic` provider.
4. Run `MigrationRunner` against the SQLite DB. Create the DB file if missing.
5. Open the main screen.

The first-run flow must complete in under 3 modals total for the happy path (config OK + key missing).

### 13.5 Path canonicalization for filesystem access

- All paths reaching `FileSystemPort` (read_file, propose_diff target) must be canonicalized via `pathlib.Path.resolve(strict=False)` before any check.
- The check is: `resolved_path.is_relative_to(resolved_cwd)`. If false → `PermissionError`, never silently fall back.
- This blocks `..\..\Windows\System32\...`, symlinks pointing outside cwd, and UNC paths (`\\?\C:\...`).
- Symlinks inside cwd that point outside cwd are also rejected (resolved target is what matters, not the symlink path).
- Test: a symlink at `<cwd>\evil` pointing to `C:\Windows\System32\drivers\etc\hosts` must produce `PermissionError` on `read_file("evil")`.

### 13.6 Logging

- Log file: `%APPDATA%\UniversalCode\logs\universalcode.log`.
- Format: JSON lines, one event per line, fields: `timestamp` (ISO 8601 UTC), `level`, `logger`, `message`, plus structured extras when relevant (e.g. `session_id`, `tool_name`, `command`).
- Level: `INFO` by default. Override via env var `UNIVERSALCODE_LOG_LEVEL=DEBUG`.
- Rotation: `RotatingFileHandler`, max 10 MB per file, 5 backups.
- Sensitive data filter: API keys, full message bodies of LLM requests, and command outputs containing patterns matching `password|secret|token|api[_-]?key` (case-insensitive) are redacted to `[REDACTED]` before logging.
- Crashes also write a separate `crash.log` next to the log file with the full traceback (overwrite per crash, not rotated).
- A `--log-stderr` CLI flag mirrors logs to stderr in addition to file (useful for `python -m universalcode --log-stderr` during development).

End of spec.
