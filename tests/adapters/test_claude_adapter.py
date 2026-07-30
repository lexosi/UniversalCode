from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from universalcode.adapters.llm.claude_adapter import ClaudeAdapter
from universalcode.domain.chat import (
    Done,
    Error,
    Message,
    Role,
    StreamEvent,
    TextDelta,
)
from universalcode.domain.tool import ToolCall
from universalcode.ports.secrets_port import SecretsPort

# Minimal SSE body: lets `stream()` complete cleanly after we've captured the
# outbound request body. The wire-format tests only care about what the adapter
# SENDS, not what it receives.
_MINIMAL_SSE: bytes = b"event: message_stop\r\n" b'data: {"type":"message_stop"}\r\n'


class _FakeSecrets(SecretsPort):
    """Secrets stub for tests (returns a fixed key)."""

    _key: str = "test-key-123"

    async def get_secret(self, service: str, username: str) -> str | None:
        return self._key

    async def set_secret(self, service: str, username: str, value: str) -> None:
        pass

    async def delete_secret(self, service: str, username: str) -> None:
        pass


@pytest.mark.asyncio
async def test_streaming_yields_text_deltas() -> None:
    """SSE chunks produce TextDelta events in order."""
    sse_body = (
        b"event: content_block_start\r\n"
        b'data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}\r\n'
        b"\r\n"
        b"event: content_block_delta\r\n"
        b'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"Hello"}}\r\n'
        b"\r\n"
        b"event: content_block_delta\r\n"
        b'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":" world!"}}\r\n'
        b"\r\n"
        b"event: content_block_stop\r\n"
        b'data: {"type":"content_block_stop","index":0}\r\n'
        b"\r\n"
        b"event: message_delta\r\n"
        b'data: {"type":"message_delta","delta":{"stop_reason":"end_turn","stop_sequence":null},"usage":{"output_tokens":5}}\r\n'
        b"\r\n"
        b"event: message_stop\r\n"
        b'data: {"type":"message_stop"}\r\n'
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse_body, headers={"Content-Type": "text/event-stream"})

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = ClaudeAdapter(_FakeSecrets(), httpx_client=client)

    messages = [Message(id="1", role=Role.USER, content="Hi")]
    events: list[StreamEvent] = []
    async for event in adapter.stream(messages):
        events.append(event)

    texts = [e.text for e in events if isinstance(e, TextDelta)]
    assert texts == ["Hello", " world!"]
    assert any(isinstance(e, Done) for e in events)


@pytest.mark.asyncio
async def test_missing_key_yields_error() -> None:
    """When the secret store returns None, the adapter yields Error."""
    class _MissingKeySecrets(SecretsPort):
        async def get_secret(self, service: str, username: str) -> str | None:
            return None
        async def set_secret(self, service, username, value):
            pass
        async def delete_secret(self, service, username):
            pass

    adapter = ClaudeAdapter(_MissingKeySecrets())
    events: list[StreamEvent] = []
    async for event in adapter.stream([]):
        events.append(event)

    assert len(events) == 1
    assert isinstance(events[0], Error)
    assert "not configured" in events[0].message


@pytest.mark.asyncio
async def test_http_error_yields_error() -> None:
    """A non‑200 response yields Error."""
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = ClaudeAdapter(_FakeSecrets(), httpx_client=client)

    events: list[StreamEvent] = []
    async for event in adapter.stream([]):
        events.append(event)

    assert len(events) >= 1
    assert isinstance(events[-1], Error)
    assert "HTTP error" in events[-1].message


# ---------------------------------------------------------------------------
# Wire-format round-trip tests (the real tool-use wire the stub tests skip).
# These assert the EXACT JSON body the adapter POSTs to Anthropic. The outbound
# body is captured inside the MockTransport handler via json.loads(request.content).


@pytest.mark.asyncio
async def test_assistant_tool_use_serialized_as_content_blocks() -> None:
    """An ASSISTANT Message with tool_calls is sent as text + tool_use blocks."""
    # Arrange
    captured: dict[str, Any] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=_MINIMAL_SSE, headers={"Content-Type": "text/event-stream"}
        )

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = ClaudeAdapter(_FakeSecrets(), httpx_client=client)

    conversation = [
        Message(id="1", role=Role.USER, content="read x please"),
        Message(
            id="2",
            role=Role.ASSISTANT,
            content="texto",
            tool_calls=(ToolCall(id="toolu_1", name="read_file", args={"path": "x"}),),
        ),
    ]

    # Act
    async for _ in adapter.stream(conversation):
        pass

    # Assert
    messages = captured["body"]["messages"]
    assistant = next(m for m in messages if m["role"] == "assistant")
    assert assistant["content"] == [
        {"type": "text", "text": "texto"},
        {
            "type": "tool_use",
            "id": "toolu_1",
            "name": "read_file",
            "input": {"path": "x"},
        },
    ]


@pytest.mark.asyncio
async def test_tool_result_serialized_as_user_tool_result_block() -> None:
    """A TOOL Message becomes a user/tool_result block; NEVER an illegal role:tool."""
    # Arrange
    captured: dict[str, Any] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=_MINIMAL_SSE, headers={"Content-Type": "text/event-stream"}
        )

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = ClaudeAdapter(_FakeSecrets(), httpx_client=client)

    conversation = [
        Message(id="1", role=Role.USER, content="read x please"),
        Message(
            id="2",
            role=Role.ASSISTANT,
            content="",
            tool_calls=(ToolCall(id="toolu_1", name="read_file", args={"path": "x"}),),
        ),
        Message(id="3", role=Role.TOOL, content="file contents", tool_call_id="toolu_1"),
    ]

    # Act
    async for _ in adapter.stream(conversation):
        pass

    # Assert
    messages = captured["body"]["messages"]
    # The bug signature was a plain {"role":"tool"} → Anthropic 400. It must be gone.
    assert all(m["role"] != "tool" for m in messages)
    tool_result_users = [
        m for m in messages if m["role"] == "user" and isinstance(m["content"], list)
    ]
    assert len(tool_result_users) == 1
    assert tool_result_users[0]["content"] == [
        {
            "type": "tool_result",
            "tool_use_id": "toolu_1",
            "content": "file contents",
        },
    ]


@pytest.mark.asyncio
async def test_parallel_tool_results_coalesced_into_one_user_message() -> None:
    """Two consecutive TOOL Messages merge into ONE user message with 2 tool_result."""
    # Arrange
    captured: dict[str, Any] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=_MINIMAL_SSE, headers={"Content-Type": "text/event-stream"}
        )

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = ClaudeAdapter(_FakeSecrets(), httpx_client=client)

    conversation = [
        Message(id="1", role=Role.USER, content="read a and b"),
        Message(
            id="2",
            role=Role.ASSISTANT,
            content="",
            tool_calls=(
                ToolCall(id="toolu_a", name="read_file", args={"path": "a"}),
                ToolCall(id="toolu_b", name="read_file", args={"path": "b"}),
            ),
        ),
        Message(id="3", role=Role.TOOL, content="content a", tool_call_id="toolu_a"),
        Message(id="4", role=Role.TOOL, content="content b", tool_call_id="toolu_b"),
    ]

    # Act
    async for _ in adapter.stream(conversation):
        pass

    # Assert
    messages = captured["body"]["messages"]
    assert all(m["role"] != "tool" for m in messages)
    tool_result_users = [
        m for m in messages if m["role"] == "user" and isinstance(m["content"], list)
    ]
    # Exactly ONE coalesced user message (not two separate user messages).
    assert len(tool_result_users) == 1
    blocks = tool_result_users[0]["content"]
    assert len(blocks) == 2
    assert blocks[0] == {
        "type": "tool_result",
        "tool_use_id": "toolu_a",
        "content": "content a",
    }
    assert blocks[1] == {
        "type": "tool_result",
        "tool_use_id": "toolu_b",
        "content": "content b",
    }


@pytest.mark.asyncio
async def test_two_turn_roundtrip_reinjects_tool_use_and_result() -> None:
    """Turn-2 request carries the assistant tool_use AND the user tool_result."""
    # Arrange
    bodies: list[dict[str, Any]] = []
    tool_use_sse = (
        b"event: content_block_start\r\n"
        b'data: {"type":"content_block_start","index":0,"content_block":'
        b'{"type":"tool_use","id":"toolu_1","name":"read_file","input":{}}}\r\n'
        b"\r\n"
        b"event: content_block_stop\r\n"
        b'data: {"type":"content_block_stop","index":0}\r\n'
        b"\r\n"
        b"event: message_stop\r\n"
        b'data: {"type":"message_stop"}\r\n'
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        body = tool_use_sse if len(bodies) == 1 else _MINIMAL_SSE
        return httpx.Response(
            200, content=body, headers={"Content-Type": "text/event-stream"}
        )

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = ClaudeAdapter(_FakeSecrets(), httpx_client=client)

    # Act — turn 1: user asks; server responds with a tool_use (consumed as events).
    turn1 = [Message(id="1", role=Role.USER, content="read x")]
    async for _ in adapter.stream(turn1):
        pass

    # Simulate the app loop re-injecting the assistant tool_use + tool result.
    turn2 = [
        *turn1,
        Message(
            id="2",
            role=Role.ASSISTANT,
            content="",
            tool_calls=(ToolCall(id="toolu_1", name="read_file", args={"path": "x"}),),
        ),
        Message(id="3", role=Role.TOOL, content="file contents", tool_call_id="toolu_1"),
    ]
    async for _ in adapter.stream(turn2):
        pass

    # Assert — the SECOND request is the round-trip continuation.
    assert len(bodies) == 2
    second = bodies[1]["messages"]
    assert all(m["role"] != "tool" for m in second)
    assistant = next(m for m in second if m["role"] == "assistant")
    assert {
        "type": "tool_use",
        "id": "toolu_1",
        "name": "read_file",
        "input": {"path": "x"},
    } in assistant["content"]
    tool_result_user = next(
        m for m in second if m["role"] == "user" and isinstance(m["content"], list)
    )
    assert tool_result_user["content"] == [
        {
            "type": "tool_result",
            "tool_use_id": "toolu_1",
            "content": "file contents",
        },
    ]
