# UniversalCode

[![CI](https://github.com/lexosi/UniversalCode/actions/workflows/ci.yml/badge.svg)](https://github.com/lexosi/UniversalCode/actions/workflows/ci.yml)

A Windows terminal UI with embedded elevated shells (cmd + PowerShell) and a token-authenticated privilege bridge, built on a hexagonal (ports & adapters) architecture — with an integrated AI assistant.

> **Platform: Windows-only.** Depends on `pywinpty` (ConPTY) and an elevated-shell bridge via `ShellExecuteW`.
> **Python: 3.12 required.** `pywinpty` 3.0.5 ships only a CPython 3.12 wheel.

## Features

- Embedded cmd + PowerShell panels via ConPTY, with real ANSI rendering.
- AI assistant panel backed by Claude or DeepSeek, selectable in config. Multi-turn tool-use (read files, propose diffs, run commands) is verified against the live wire of both providers.
- AI-proposed shell commands always require explicit human confirmation before running. Dangerous patterns are detected and there is no unattended execution of destructive commands.
- Elevated (admin) shell bridge using a token-per-file auth model with constant-time comparison.
- Local SQLite persistence of chat sessions and command history.
- Path-traversal-guarded filesystem access.

## Architecture

The codebase follows a hexagonal (ports & adapters) layout. The domain sits at the center with no framework dependencies; everything external is reached through ports and provided by adapters. Layers live under `universalcode/`:

- `domain/` — entities and core rules, no framework imports.
- `application/` — use cases orchestrating the domain.
- `ports/` — interfaces the application depends on.
- `adapters/` — concrete implementations of the ports:
  - `llm/` — Claude and DeepSeek clients.
  - `terminal/` — ConPTY shells and the elevated bridge.
  - `storage/` — SQLite persistence.
  - `secrets/` — Windows Credential Manager access via `keyring`.
  - `filesystem/` — local filesystem access.
- `infrastructure/` — configuration, logging, and the DI composition root.
- `tui/` — the Textual-based terminal UI.

The composition root (`infrastructure/di.py`) wires the real adapters based on `config.llm.provider` and injects stubs only in tests.

## Requirements

- Windows 10 or 11.
- Python 3.12 (exact — see the platform note above).
- Administrator rights for the elevated shell.

## Installation

```
git clone <repo-url>
cd UniversalCode
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

## Configuration

- On first run a default config is written to `%APPDATA%\UniversalCode\config.toml`. Edit it to choose the provider (`deepseek` by default, or `anthropic`) and model.
- API keys are read from the Windows Credential Manager (via `keyring`), under service `UniversalCode` and username `deepseek_api_key` or `anthropic_api_key`. Set one, for example from Python:

```python
import keyring
keyring.set_password("UniversalCode", "deepseek_api_key", "<your-key>")
```

- Without a key the app still runs; the AI panel reports the missing key instead of crashing.
- SQLite database lives at `%APPDATA%\UniversalCode\universalcode.db`; JSON logs at `%APPDATA%\UniversalCode\logs\`.

## Usage

Run the app with either:

```
python -m universalcode
```

or the installed `universalcode` script. For keyboard shortcuts, see the in-app Help (`?`).

## Development / Tests

- Run tests: `pytest` — 172 tests, 0 skipped on a clean Python 3.12 venv. The 4 elevated-shell test files require `pywinpty`'s cp312 wheel, which is why the project is pinned to Python 3.12.
- Type checking: `mypy`, configured `--strict` over `universalcode/`, passes clean across 53 files.
- Linting: `ruff check`, configured in `pyproject.toml`, passes clean.

## Security model

The elevated bridge authenticates with an ephemeral per-file token (not passed on argv) and runs under a parent-process watchdog; dangerous commands have no confirmation-free path. See [`docs/security_model.md`](docs/security_model.md) for the full model.

## License

MIT.
