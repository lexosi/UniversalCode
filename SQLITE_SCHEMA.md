# UniversalCode — SQLite Schema

## sessions

```sql
CREATE TABLE IF NOT EXISTS sessions (
    id            TEXT NOT NULL PRIMARY KEY,
    created_at    TEXT NOT NULL,
    title         TEXT,
    system_prompt TEXT NOT NULL,
    model         TEXT NOT NULL,
    cwd           TEXT NOT NULL
);
```

| Column          | Type    | Nullable | Purpose                                            |
|-----------------|---------|----------|----------------------------------------------------|
| id              | TEXT    | **No**   | Unique identifier (UUID)                           |
| created_at      | TEXT    | **No**   | ISO‑8601 timestamp of session creation             |
| title           | TEXT    | Yes      | Optional friendly name                              |
| system_prompt   | TEXT    | **No**   | System prompt active for this session              |
| model           | TEXT    | **No**   | LLM model identifier (e.g. `deepseek-v4-pro`)       |
| cwd             | TEXT    | **No**   | Project working directory for the session          |

Foreign keys: none (referenced table).

---

## messages

```sql
CREATE TABLE IF NOT EXISTS messages (
    id              TEXT NOT NULL PRIMARY KEY,
    session_id      TEXT NOT NULL,
    role            TEXT NOT NULL,
    content         TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    metadata_json   TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);
```

| Column          | Type    | Nullable | Purpose                                            |
|-----------------|---------|----------|----------------------------------------------------|
| id              | TEXT    | **No**   | Unique message identifier (UUID)                   |
| session_id      | TEXT    | **No**   | Owning session (FK → `sessions.id`)                |
| role            | TEXT    | **No**   | `system` / `user` / `assistant` / `tool`           |
| content         | TEXT    | **No**   | Message body                                       |
| created_at      | TEXT    | **No**   | ISO‑8601 timestamp of insertion                   |
| metadata_json   | TEXT    | Yes      | JSON blob with extended metadata (e.g., reasoning) |

Foreign keys: `session_id` references `sessions(id)`.

---

## commands

```sql
CREATE TABLE IF NOT EXISTS commands (
    id              TEXT NOT NULL PRIMARY KEY,
    session_id      TEXT NOT NULL,
    shell           TEXT NOT NULL,
    command         TEXT NOT NULL,
    output          TEXT,
    exit_code       INTEGER,
    captured_at     TEXT NOT NULL,
    sent_to_chat    INTEGER NOT NULL DEFAULT 0,
    initiated_by    TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);
```

| Column          | Type    | Nullable | Purpose                                            |
|-----------------|---------|----------|----------------------------------------------------|
| id              | TEXT    | **No**   | Unique command identifier (UUID)                   |
| session_id      | TEXT    | **No**   | Owning session (FK → `sessions.id`)                |
| shell           | TEXT    | **No**   | `powershell` or `cmd`                              |
| command         | TEXT    | **No**   | The exact command string entered                   |
| output          | TEXT    | Yes      | Captured stdout, or NULL if not available          |
| exit_code       | INTEGER | Yes      | Process exit code, or NULL if unknown              |
| captured_at     | TEXT    | **No**   | ISO‑8601 timestamp of capture moment              |
| sent_to_chat    | INTEGER | **No**   | Boolean flag (0/1) indicating whether the capture was sent to chat |
| initiated_by    | TEXT    | **No**   | `user` or `ai`                                     |

Foreign keys: `session_id` references `sessions(id)`.

---

## diffs

```sql
CREATE TABLE IF NOT EXISTS diffs (
    id              TEXT NOT NULL PRIMARY KEY,
    session_id      TEXT NOT NULL,
    file_path       TEXT NOT NULL,
    unified_diff    TEXT NOT NULL,
    status          TEXT NOT NULL,
    proposed_at     TEXT NOT NULL,
    resolved_at     TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);
```

| Column          | Type    | Nullable | Purpose                                            |
|-----------------|---------|----------|----------------------------------------------------|
| id              | TEXT    | **No**   | Unique diff identifier (UUID)                      |
| session_id      | TEXT    | **No**   | Owning session (FK → `sessions.id`)                |
| file_path       | TEXT    | **No**   | Relative file path affected by the diff            |
| unified_diff    | TEXT    | **No**   | Unified‑diff text block                            |
| status          | TEXT    | **No**   | `pending` / `applied` / `rejected`                |
| proposed_at     | TEXT    | **No**   | ISO‑8601 timestamp when the diff was proposed     |
| resolved_at     | TEXT    | Yes      | ISO‑8601 timestamp when the diff was accepted or rejected |

Foreign keys: `session_id` references `sessions(id)`.

---

## Entity‑Relationship Diagram

```mermaid
erDiagram
    SESSIONS {
        TEXT id PK
        TEXT created_at
        TEXT title
        TEXT system_prompt
        TEXT model
        TEXT cwd
    }
    MESSAGES {
        TEXT id PK
        TEXT session_id FK
        TEXT role
        TEXT content
        TEXT created_at
        TEXT metadata_json
    }
    COMMANDS {
        TEXT id PK
        TEXT session_id FK
        TEXT shell
        TEXT command
        TEXT output
        INTEGER exit_code
        TEXT captured_at
        INTEGER sent_to_chat
        TEXT initiated_by
    }
    DIFFS {
        TEXT id PK
        TEXT session_id FK
        TEXT file_path
        TEXT unified_diff
        TEXT status
        TEXT proposed_at
        TEXT resolved_at
    }

    SESSIONS ||--o{ MESSAGES : "has"
    SESSIONS ||--o{ COMMANDS : "has"
    SESSIONS ||--o{ DIFFS : "has"
```
