from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from universalcode.adapters.llm.deepseek_adapter import DeepSeekAdapter
from universalcode.domain.chat import (
    Done,
    Error,
    Message,
    Reason,
    Role,
    StreamEvent,
    TextDelta,
    ReasoningDelta,
    ToolCallStart,
    ToolCallDelta,
    ToolCallEnd,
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
    sse_body = b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\ndata: {"choices":[{"delta":{"content":" world!"}}]}\n\ndata: [DONE]\n\n'

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse_body, headers={"Content-Type": "text/event-stream"})

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = DeepSeekAdapter(_FakeSecrets(), httpx_client=client)

    events: list[StreamEvent] = []
    async for event in adapter.stream([Message(id="1", role=Role.USER, content="Hi")]):
        events.append(event)

    texts = [e.text for e in events if isinstance(e, TextDelta)]
    assert texts == ["Hello", " world!"]
    assert any(isinstance(e, Done) for e in events)


@pytest.mark.asyncio
async def test_reasoning_delta_emitted_when_thinking_enabled() -> None:
    """When thinking=True and the API returns reasoning_content, adapter yields ReasoningDelta."""
    sse_body = (
        b'data: {"choices":[{"delta":{"reasoning_content":"I need to check "}}]}\n\n'
        b'data: {"choices":[{"delta":{"reasoning_content":"the file."}}]}\n\n'
        b'data: [DONE]\n\n'
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body.get("thinking") == {"type": "enabled"}, "thinking field must be present"
        return httpx.Response(200, content=sse_body, headers={"Content-Type": "text/event-stream"})

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = DeepSeekAdapter(_FakeSecrets(), httpx_client=client)

    events: list[StreamEvent] = []
    async for event in adapter.stream([], thinking=True):
        events.append(event)

    reasoning_texts = [e.text for e in events if isinstance(e, ReasoningDelta)]
    assert reasoning_texts == ["I need to check ", "the file."]
    assert any(isinstance(e, Done) for e in events)


@pytest.mark.asyncio
async def test_reasoning_content_not_resent_when_thinking_disabled() -> None:
    """When thinking=False, the assistant's reasoning_content metadata is NOT sent."""
    captured: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.content)
        return httpx.Response(200, content=b"data: [DONE]\n\n", headers={"Content-Type": "text/event-stream"})

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = DeepSeekAdapter(_FakeSecrets(), httpx_client=client)

    assistant = Message(
        id="assist-1",
        role=Role.ASSISTANT,
        content="Understood.",
        metadata={"reasoning_content": "secret reasoning"},
    )
    messages = [
        Message(id="u1", role=Role.USER, content="hi"),
        assistant,
    ]
    events: list[StreamEvent] = []
    async for event in adapter.stream(messages, thinking=False):
        events.append(event)

    assert len(captured) == 1
    body = json.loads(captured[0])
    msgs = body["messages"]
    assist_msg = next(m for m in msgs if m["role"] == "assistant")
    assert "reasoning_content" not in assist_msg


@pytest.mark.asyncio
async def test_reasoning_content_roundtrip_in_next_turn() -> None:
    """When thinking=True, reasoning_content metadata from the previous assistant is sent."""
    sequence: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        sequence.append(request.content)
        return httpx.Response(200, content=b"data: [DONE]\n\n", headers={"Content-Type": "text/event-stream"})

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = DeepSeekAdapter(_FakeSecrets(), httpx_client=client)

    # first turn – assistant was produced earlier (not part of this test)
    assistant_first = Message(
        id="assist-1",
        role=Role.ASSISTANT,
        content="Let me look at the file.",
        metadata={"reasoning_content": "I should read the file to see its contents."},
    )
    messages = [
        Message(id="u1", role=Role.USER, content="open readme"),
        assistant_first,
    ]
    # consume stream (we don't care about events)
    _ = [e async for e in adapter.stream(messages, thinking=True)]

    # second turn – new user message
    user2 = Message(id="u2", role=Role.USER, content="show summary")
    # assistant_first is still last assistant, with reasoning metadata
    messages2 = messages + [user2]  # [u1, assist-1, u2]
    events2: list[StreamEvent] = []
    async for event in adapter.stream(messages2, thinking=True):
        events2.append(event)

    # ensure the second request included reasoning_content in the assistant message
    assert len(sequence) == 2
    body2 = json.loads(sequence[1])
    msgs2 = body2["messages"]
    assist_msg = next(m for m in msgs2 if m["role"] == "assistant")
    assert assist_msg.get("reasoning_content") == "I should read the file to see its contents."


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

    adapter = DeepSeekAdapter(_MissingKeySecrets())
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
    adapter = DeepSeekAdapter(_FakeSecrets(), httpx_client=client)

    events: list[StreamEvent] = []
    async for event in adapter.stream([]):
        events.append(event)

    assert len(events) >= 1
    assert isinstance(events[-1], Error)
    assert "HTTP error" in events[-1].message
