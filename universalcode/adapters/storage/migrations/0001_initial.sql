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

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_commands_session ON commands(session_id, captured_at);
