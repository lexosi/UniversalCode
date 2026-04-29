from __future__ import annotations

import httpx
import pytest

from universalcode.adapters.filesystem.local_fs_adapter import LocalFileSystemAdapter
from universalcode.adapters.llm.claude_adapter import ClaudeAdapter
from universalcode.application.tool_extractor import extract_tool_calls
from universalcode.domain.chat import Message, Role
from universalcode.domain.diff import DiffProposal, DiffStatus
from universalcode.ports.secrets_port import SecretsPort
from universalcode.ports.storage_port import StoragePort


class FakeSecrets(SecretsPort):
    """Secrets stub that returns a fixed key for any service/username."""

    async def get_secret(self, service: str, username: str) -> str | None:
        return "fake-key"

    async def set_secret(self, service: str, username: str, value: str) -> None:
        pass

    async def delete_secret(self, service: str, username: str) -> None:
        pass


class _RecordingStorage(StoragePort):
    """Storage that records diff proposals."""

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


def _make_transport(response_body: bytes) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=response_body, headers={"Content-Type": "text/event-stream"})
    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_claude_read_file_tool_integration(tmp_path) -> None:
    """Claude adapter stream -> extract_tool_calls -> real read_file."""
    proj = tmp_path / "project"
    proj.mkdir()
    (proj / "readme.md").write_text("Hello World", encoding="utf-8")

    sse = (
        b'event: message_start\r\n'
        b'data: {"type":"message_start","message":{"id":"msg_001","type":"message","role":"assistant","content":[],"model":"claude-sonnet-4-6","stop_reason":null,"stop_sequence":null,"usage":{"input_tokens":1,"output_tokens":1}}}\r\n'
        b'\r\n'
        b'event: content_block_start\r\n'
        b'data: {"type":"content_block_start","index":0,"content_block":{"type":"tool_use","id":"toolu_01X","name":"read_file","input":{}}}\r\n'
        b'\r\n'
        b'event: content_block_delta\r\n'
        b'data: {"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"{\\"path\\":\\"readme.md\\"}"}}\r\n'
        b'\r\n'
        b'event: content_block_stop\r\n'
        b'data: {"type":"content_block_stop","index":0}\r\n'
        b'\r\n'
        b'event: message_delta\r\n'
        b'data: {"type":"message_delta","delta":{"stop_reason":"tool_use","stop_sequence":null},"usage":{"output_tokens":4}}\r\n'
        b'\r\n'
        b'event: message_stop\r\n'
        b'data: {"type":"message_stop"}\r\n'
    )

    transport = _make_transport(sse)
    client = httpx.AsyncClient(transport=transport)
    adapter = ClaudeAdapter(FakeSecrets(), httpx_client=client)

    events = [ev async for ev in adapter.stream([Message(id="u1", role=Role.USER, content="read")])]
    tcs = extract_tool_calls(events)
    assert len(tcs) == 1
    tc = tcs[0]
    assert tc.name == "read_file"
    assert tc.args == {"path": "readme.md"}

    fs = LocalFileSystemAdapter(str(proj))
    content = await fs.read_file(tc.args["path"])
    assert content == "Hello World"


@pytest.mark.asyncio
async def test_claude_propose_diff_tool_integration() -> None:
    """Claude adapter stream -> extract_tool_calls -> record DiffProposal."""
    sse = (
        b'event: message_start\r\n'
        b'data: {"type":"message_start","message":{"id":"msg_002","type":"message","role":"assistant","content":[],"model":"claude-sonnet-4-6","stop_reason":null,"stop_sequence":null,"usage":{"input_tokens":1,"output_tokens":1}}}\r\n'
        b'\r\n'
        b'event: content_block_start\r\n'
        b'data: {"type":"content_block_start","index":0,"content_block":{"type":"tool_use","id":"toolu_02","name":"propose_diff","input":{}}}\r\n'
        b'\r\n'
        b'event: content_block_delta\r\n'
        b'data: {"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"{\\"path\\":\\"test.py\\",\\"unified_diff\\":\\"--- test.py\\\\n+++ test.py\\\\n@@ -1,1 +1,1 @@\\\\n-old\\\\n+new\\\\n\\"}"}}\r\n'
        b'\r\n'
        b'event: content_block_stop\r\n'
        b'data: {"type":"content_block_stop","index":0}\r\n'
        b'\r\n'
        b'event: message_delta\r\n'
        b'data: {"type":"message_delta","delta":{"stop_reason":"tool_use","stop_sequence":null},"usage":{"output_tokens":10}}\r\n'
        b'\r\n'
        b'event: message_stop\r\n'
        b'data: {"type":"message_stop"}\r\n'
    )

    transport = _make_transport(sse)
    client = httpx.AsyncClient(transport=transport)
    adapter = ClaudeAdapter(FakeSecrets(), httpx_client=client)

    events = [ev async for ev in adapter.stream([Message(id="u2", role=Role.USER, content="diff me")])]
    tcs = extract_tool_calls(events)
    assert len(tcs) == 1
    tc = tcs[0]
    assert tc.name == "propose_diff"
    assert tc.args["path"] == "test.py"

    storage = _RecordingStorage()
    diff = DiffProposal(file_path=tc.args["path"], unified_diff=tc.args["unified_diff"])
    await storage.add_diff(diff)

    assert len(storage.diffs) == 1
    stored = storage.diffs[0]
    assert stored.file_path == "test.py"
    assert stored.status == DiffStatus.PENDING
    assert "old" in stored.unified_diff
