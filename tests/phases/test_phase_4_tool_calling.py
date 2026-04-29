from __future__ import annotations

import pytest

from universalcode.adapters.filesystem.local_fs_adapter import LocalFileSystemAdapter
from universalcode.application.tool_extractor import extract_tool_calls
from universalcode.domain.chat import Done, ToolCallDelta, ToolCallStart
from universalcode.domain.diff import DiffProposal, DiffStatus
from universalcode.ports.storage_port import StoragePort


class _RecordingStorage(StoragePort):
    """Storage that records diff proposals so we can assert they are stored."""

    def __init__(self) -> None:
        self.diffs: list[DiffProposal] = []

    async def add_session(self, session) -> None:
        pass

    async def get_session(self, session_id: str):
        return None

    async def get_latest_session(self):
        return None

    async def set_active_session(self, session_id: str) -> None:
        pass

    async def add_message(self, message) -> None:
        pass

    async def get_messages(self, session_id: str):
        return []

    async def add_command(self, command) -> None:
        pass

    async def get_commands(self, session_id, *, sent_to_chat=None):
        return []

    async def add_diff(self, diff: DiffProposal) -> None:
        self.diffs.append(diff)

    async def update_diff_status(self, diff_id, *, status, resolved_at) -> None:
        pass

    async def get_diffs(self, session_id):
        return []


@pytest.mark.asyncio
async def test_read_file_tool_integration(tmp_path) -> None:
    """Extract a read_file tool call and actually read the file."""
    proj = tmp_path / "project"
    proj.mkdir()
    (proj / "readme.md").write_text("Hello World", encoding="utf-8")

    fs = LocalFileSystemAdapter(str(proj))

    events = [
        ToolCallStart(id="tc1", name="read_file"),
        ToolCallDelta(id="tc1", args_json_chunk='{"path": "readme.md"}'),
        Done(),
    ]
    tcs = extract_tool_calls(events)
    assert len(tcs) == 1

    tc = tcs[0]
    content = await fs.read_file(tc.args["path"])
    assert content == "Hello World"


@pytest.mark.asyncio
async def test_propose_diff_tool_integration(tmp_path) -> None:
    """Extract a propose_diff tool call and store the diff."""
    storage = _RecordingStorage()

    events = [
        ToolCallStart(id="d1", name="propose_diff"),
        ToolCallDelta(id="d1", args_json_chunk='{"path": "test.py", "unified_diff": "--- test.py\\n+++ test.py\\n@@ -1 +1 @@\\n-old\\n+new\\n"}'),
        Done(),
    ]
    tcs = extract_tool_calls(events)
    assert len(tcs) == 1

    tc = tcs[0]
    diff = DiffProposal(file_path=tc.args["path"], unified_diff=tc.args["unified_diff"])
    await storage.add_diff(diff)

    assert len(storage.diffs) == 1
    stored = storage.diffs[0]
    assert stored.file_path == "test.py"
    assert stored.status == DiffStatus.PENDING  # default
    assert "old" in stored.unified_diff
