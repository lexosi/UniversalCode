from __future__ import annotations

import json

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
from universalcode.ports.secrets_port import SecretsPort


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
