# UniversalCode — Keybindings & Commands

## Keybindings

| Shortcut       | Action                         | Scope                      | Phase introduced |
|----------------|--------------------------------|----------------------------|------------------|
| Esc            | Cancel in‑flight LLM stream    | Global                     | Phase 3          |
| Ctrl+Q         | Quit the application           | Global                     | Phase 3          |
| Ctrl+Shift+L   | Append last terminal capture to chat input | Global (focus‑context; see below) | Phase 5  |
| Ctrl+Shift+S   | Append terminal mouse selection to chat input | Global (focus‑context; see below) | Phase 5  |
| Ctrl+H         | Toggle capture‑history panel   | Global                     | Phase 5          |
| ?              | Show help modal                | Global (suppressed when chat `Input` is focused) | Phase 3 |
| a              | Attach selected file (file‑tree panel) | File‑tree panel            | Phase 4  |

### Input‑focused exceptions

- The `?` keybinding is suppressed when a `Textual.Input` widget has focus. The
  application's `check_action` method returns `False` for `"show_help"` in that
  situation, allowing the `?` character to be typed normally.
- Other bindings remain active regardless of focus.

### Sources

Bindings are defined in `universalcode/tui/app.py` (`UniversalCodeApp.BINDINGS`)
and `check_action`. The file‑tree attach binding `a` comes from
`universalcode/tui/widgets/file_tree_panel.py` (`FileTreePanel.BINDINGS`).

## AI Tools

The LLM can invoke three tools during a conversation:

### `read_file`

| Parameter | Type   | Required | Description                       |
|-----------|--------|----------|-----------------------------------|
| path      | string | Yes      | Relative path to the file to read |

**Confirmation**  
No user confirmation required. The adapter reads the file via `FileSystemPort.read_file`.

### `propose_diff`

| Parameter    | Type   | Required | Description                     |
|--------------|--------|----------|---------------------------------|
| path         | string | Yes      | Relative target file path       |
| unified_diff | string | Yes      | Unified diff to apply           |

**Confirmation**  
The tool shows a `DiffViewModal` side‑by‑side diff preview.  
- Press **A** to accept and apply the diff. The diff is stored in the
  `diffs` table with status `applied`.
- Press **R** to reject; the diff is stored with status `rejected`.

### `run_command`

| Parameter | Type   | Required | Description                                      |
|-----------|--------|----------|--------------------------------------------------|
| shell     | string | Yes      | `powershell` or `cmd`                           |
| command   | string | Yes      | Single‑line shell command to run                |

**Confirmation**  
`ExecuteAICommandUseCase` first checks if the command matches any dangerous
pattern from the security configuration.  

- **Non‑dangerous command** – a simple confirmation modal with **A** (allow)
  / **R** (reject) keys.
- **Dangerous command** – a special modal that requires typing the literal
  word `yes` and pressing Enter. Escape rejects.

If the user rejects, the tool returns an error. Otherwise the command runs
in the appropriate terminal via `TerminalPort`, and the captured `stdout`
and `exit_code` are returned to the AI.
