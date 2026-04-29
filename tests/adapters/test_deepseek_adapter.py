from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx
import pytest

from universalcode.adapters.llm.deepseek_adapter import DeepSeekAdapter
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
async def test_stream_returns_full_response() -> None:
    """When the API responds with content, the adapter yields TextDelta+Done."""
    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["model"] == "deepseek-v4-pro"
        assert body["stream"] is False
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "Hello from DeepSeek!"}}],
        })

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = DeepSeekAdapter(_FakeSecrets(), httpx_client=client)

    messages = [Message(id="1", role=Role.USER, content="Hi")]
    events: list[StreamEvent] = []
    async for event in adapter.stream(messages):
        events.append(event)

    assert len(events) == 2
    assert isinstance(events[0], TextDelta)
    assert events[0].text == "Hello from DeepSeek!"
    assert isinstance(events[1], Done)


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
