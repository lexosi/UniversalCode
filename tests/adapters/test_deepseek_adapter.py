from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from universalcode.adapters.llm.deepseek_adapter import DeepSeekAdapter
from universalcode.application.tool_extractor import extract_tool_calls
from universalcode.domain.chat import (
    Done,
    Error,
    Message,
    ReasoningDelta,
    Role,
    StreamEvent,
    TextDelta,
)
from universalcode.domain.tool import ToolCall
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
    messages2 = [*messages, user2]  # [u1, assist-1, u2]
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


# ---------------------------------------------------------------------------
# Wire-format round-trip tests (the real tool-use wire the stub tests skip).
# These assert the EXACT JSON body the adapter POSTs to DeepSeek (OpenAI format).
# The outbound body is captured inside the MockTransport handler via
# json.loads(request.content). Modeled on test_reasoning_content_roundtrip_in_next_turn.

# Minimal SSE: lets stream() complete cleanly once the request body is captured.
_MINIMAL_SSE: bytes = b"data: [DONE]\n\n"


@pytest.mark.asyncio
async def test_assistant_tool_calls_serialized_openai_format() -> None:
    """An ASSISTANT Message with tool_calls is sent as the OpenAI tool_calls array."""
    # Arrange
    captured: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.content)
        return httpx.Response(200, content=_MINIMAL_SSE, headers={"Content-Type": "text/event-stream"})

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = DeepSeekAdapter(_FakeSecrets(), httpx_client=client)

    messages = [
        Message(id="u1", role=Role.USER, content="read x please"),
        Message(
            id="a1",
            role=Role.ASSISTANT,
            content="texto",
            tool_calls=(ToolCall(id="call_1", name="read_file", args={"path": "x"}),),
        ),
    ]

    # Act
    async for _ in adapter.stream(messages):
        pass

    # Assert
    assert len(captured) == 1
    body = json.loads(captured[0])
    assistant = next(m for m in body["messages"] if m["role"] == "assistant")
    assert assistant["content"] == "texto"
    assert len(assistant["tool_calls"]) == 1
    tc = assistant["tool_calls"][0]
    assert tc["id"] == "call_1"
    assert tc["type"] == "function"
    assert tc["function"]["name"] == "read_file"
    # `arguments` must be a JSON *string*, NOT a dict (OpenAI wire contract):
    # parse it back and compare the payload, and assert the raw type is str.
    assert isinstance(tc["function"]["arguments"], str)
    assert json.loads(tc["function"]["arguments"]) == {"path": "x"}


@pytest.mark.asyncio
async def test_assistant_tool_calls_only_has_null_content() -> None:
    """An ASSISTANT with tool_calls but no text sends content:null, not empty string."""
    # Arrange
    captured: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.content)
        return httpx.Response(200, content=_MINIMAL_SSE, headers={"Content-Type": "text/event-stream"})

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = DeepSeekAdapter(_FakeSecrets(), httpx_client=client)

    messages = [
        Message(id="u1", role=Role.USER, content="read x"),
        Message(
            id="a1",
            role=Role.ASSISTANT,
            content="",
            tool_calls=(ToolCall(id="call_1", name="read_file", args={"path": "x"}),),
        ),
    ]

    # Act
    async for _ in adapter.stream(messages):
        pass

    # Assert
    assert len(captured) == 1
    body = json.loads(captured[0])
    assistant = next(m for m in body["messages"] if m["role"] == "assistant")
    # OpenAI-compat: solo-tool assistant carries content:null (JSON null → Python None).
    assert assistant["content"] is None
    assert assistant["tool_calls"][0]["id"] == "call_1"


@pytest.mark.asyncio
async def test_tool_result_carries_tool_call_id() -> None:
    """A TOOL Message becomes role:tool with the matching tool_call_id (missing it → 400)."""
    # Arrange
    captured: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.content)
        return httpx.Response(200, content=_MINIMAL_SSE, headers={"Content-Type": "text/event-stream"})

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = DeepSeekAdapter(_FakeSecrets(), httpx_client=client)

    messages = [
        Message(id="u1", role=Role.USER, content="read x"),
        Message(
            id="a1",
            role=Role.ASSISTANT,
            content="",
            tool_calls=(ToolCall(id="call_1", name="read_file", args={"path": "x"}),),
        ),
        Message(id="t1", role=Role.TOOL, content="file contents", tool_call_id="call_1"),
    ]

    # Act
    async for _ in adapter.stream(messages):
        pass

    # Assert
    assert len(captured) == 1
    body = json.loads(captured[0])
    tool_msgs = [m for m in body["messages"] if m["role"] == "tool"]
    assert len(tool_msgs) == 1
    # tool_call_id was the missing field that caused the 400 "must respond to
    # preceding tool_calls" — assert it is present and matches.
    assert tool_msgs[0]["tool_call_id"] == "call_1"
    assert tool_msgs[0]["content"] == "file contents"


@pytest.mark.asyncio
async def test_tool_use_roundtrip_pairs_assistant_and_tool_ids() -> None:
    """Round-trip: the assistant tool_calls[].id pairs the following tool message's tool_call_id."""
    # Arrange
    captured: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.content)
        return httpx.Response(200, content=_MINIMAL_SSE, headers={"Content-Type": "text/event-stream"})

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    adapter = DeepSeekAdapter(_FakeSecrets(), httpx_client=client)

    # A full multi-turn conversation as the app loop would rebuild it in-memory:
    # user → assistant(tool_calls) → tool(result) → user(next).
    messages = [
        Message(id="u1", role=Role.USER, content="read x please"),
        Message(
            id="a1",
            role=Role.ASSISTANT,
            content="",
            tool_calls=(ToolCall(id="call_abc", name="read_file", args={"path": "x"}),),
        ),
        Message(id="t1", role=Role.TOOL, content="file contents", tool_call_id="call_abc"),
        Message(id="u2", role=Role.USER, content="thanks, summarize it"),
    ]

    # Act
    async for _ in adapter.stream(messages):
        pass

    # Assert
    assert len(captured) == 1
    wire = json.loads(captured[0])["messages"]
    assistant = next(m for m in wire if m["role"] == "assistant")
    tool_msg = next(m for m in wire if m["role"] == "tool")
    # The id emitted by the assistant must be exactly the id the tool result answers.
    assert assistant["tool_calls"][0]["id"] == tool_msg["tool_call_id"] == "call_abc"
    # And the assistant carrying tool_calls must precede its tool result on the wire.
    assert wire.index(assistant) < wire.index(tool_msg)


# ---------------------------------------------------------------------------
# RESPONSE-path round-trip tests (the tool-use wire the 8 wire-real tests skip).
# These feed raw SSE bytes → adapter.stream() → ToolCallStart/Delta/End events →
# extract_tool_calls(events) → ToolCall, asserting the assembled tool call.
# The 8 wire-real tests above only exercise _format_messages (the request body);
# B2 slipped through because NOTHING drove the RESPONSE path end-to-end.


def _sse_from_chunks(chunks: list[dict[str, Any]]) -> bytes:
    """Build a DeepSeek SSE body: one `data: <json>` frame per chunk, then [DONE].

    Mirrors the real wire: each chunk is a single OpenAI streaming delta object
    (`{"choices":[{"delta":{...},"finish_reason":...}]}`), frames separated by
    a blank line, stream terminated by `data: [DONE]`.
    """
    frames = [f"data: {json.dumps(chunk)}\n\n" for chunk in chunks]
    frames.append("data: [DONE]\n\n")
    return "".join(frames).encode()


def _tool_call_chunk(
    *,
    index: int,
    tool_id: str | None = None,
    name: str | None = None,
    arguments: str | None = None,
    finish_reason: str | None = None,
) -> dict[str, Any]:
    """One streaming chunk carrying a single tool_call delta.

    Real DeepSeek wire: the FIRST chunk of a tool call carries `id`+`type`+
    `function.name`; SUBSEQUENT chunks carry only `index`+`function.arguments`.
    Passing tool_id/name=None models those subsequent (id-less) chunks.
    """
    function: dict[str, Any] = {}
    if name is not None:
        function["name"] = name
    if arguments is not None:
        function["arguments"] = arguments
    tc: dict[str, Any] = {"index": index}
    if tool_id is not None:
        tc["id"] = tool_id
        tc["type"] = "function"
    if function:
        tc["function"] = function
    return {"choices": [{"delta": {"tool_calls": [tc]}, "finish_reason": finish_reason}]}


def _finish_chunk(reason: str = "tool_calls") -> dict[str, Any]:
    """Terminal streaming chunk carrying the finish_reason (empty delta)."""
    return {"choices": [{"delta": {}, "finish_reason": reason}]}


def _adapter_with_sse(sse_body: bytes) -> DeepSeekAdapter:
    """A DeepSeekAdapter whose transport replays the given SSE body verbatim."""

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=sse_body, headers={"Content-Type": "text/event-stream"}
        )

    transport = httpx.MockTransport(_handler)
    client = httpx.AsyncClient(transport=transport)
    return DeepSeekAdapter(_FakeSecrets(), httpx_client=client)


@pytest.mark.asyncio
async def test_streaming_tool_call_assembles_with_real_id() -> None:
    """B2 regression: id lives only in the 1st chunk, index in all; the assembled
    ToolCall must carry the REAL OpenAI id (not the stream index) and joined args.

    Pre-fix, ToolCallStart used the real id but Delta/End used str(index)="0",
    so extract_tool_calls never matched the deltas → args empty → tool dropped.
    """
    # Arrange — 1st chunk: id + name + empty args; then fragmented arguments.
    real_id = "call_00_zNvVp57Xq9RkLmN"
    sse_body = _sse_from_chunks(
        [
            _tool_call_chunk(index=0, tool_id=real_id, name="add_numbers", arguments=""),
            _tool_call_chunk(index=0, arguments="{"),
            _tool_call_chunk(index=0, arguments='"a"'),
            _tool_call_chunk(index=0, arguments=": 17"),
            _tool_call_chunk(index=0, arguments=', "b": 25'),
            _tool_call_chunk(index=0, arguments="}"),
            _finish_chunk(),
        ]
    )
    adapter = _adapter_with_sse(sse_body)

    # Act
    events: list[StreamEvent] = []
    async for event in adapter.stream([Message(id="1", role=Role.USER, content="add 17 and 25")]):
        events.append(event)
    tool_calls = extract_tool_calls(events)

    # Assert
    assert len(tool_calls) == 1
    tc = tool_calls[0]
    # The REAL id — not "0" (the stream index). This is the exact B2 assertion.
    assert tc.id == real_id
    assert tc.id != "0"
    assert tc.name == "add_numbers"
    assert tc.args == {"a": 17, "b": 25}


@pytest.mark.asyncio
async def test_streaming_parallel_tool_calls_keep_distinct_real_ids() -> None:
    """Two concurrent tool calls (index 0 and 1) each keep their own real id and args."""
    # Arrange — interleaved indices, each opened with its own id, then fed args.
    id_a = "call_00_addAAA"
    id_b = "call_01_mulBBB"
    sse_body = _sse_from_chunks(
        [
            _tool_call_chunk(index=0, tool_id=id_a, name="add_numbers", arguments=""),
            _tool_call_chunk(index=1, tool_id=id_b, name="multiply", arguments=""),
            _tool_call_chunk(index=0, arguments='{"a": 1, "b": 2}'),
            _tool_call_chunk(index=1, arguments='{"x": 3, "y": 4}'),
            _finish_chunk(),
        ]
    )
    adapter = _adapter_with_sse(sse_body)

    # Act
    events: list[StreamEvent] = []
    async for event in adapter.stream([Message(id="1", role=Role.USER, content="do both")]):
        events.append(event)
    tool_calls = extract_tool_calls(events)

    # Assert
    assert len(tool_calls) == 2
    by_id = {tc.id: tc for tc in tool_calls}
    assert set(by_id) == {id_a, id_b}
    assert by_id[id_a].name == "add_numbers"
    assert by_id[id_a].args == {"a": 1, "b": 2}
    assert by_id[id_b].name == "multiply"
    assert by_id[id_b].args == {"x": 3, "y": 4}


@pytest.mark.asyncio
async def test_streaming_tool_call_empty_args_not_dropped() -> None:
    """B1 via SSE: a tool call whose arguments stay "" yields ToolCall(args={}), not dropped.

    Pre-fix, extract_tool_calls did json.loads("") → JSONDecodeError → continue,
    silently dropping a params-less tool call. A tool with no params is a valid {}.
    """
    # Arrange — single tool call, arguments always empty (no params).
    real_id = "call_00_noArgsZZZ"
    sse_body = _sse_from_chunks(
        [
            _tool_call_chunk(index=0, tool_id=real_id, name="get_time", arguments=""),
            _finish_chunk(),
        ]
    )
    adapter = _adapter_with_sse(sse_body)

    # Act
    events: list[StreamEvent] = []
    async for event in adapter.stream([Message(id="1", role=Role.USER, content="what time is it")]):
        events.append(event)
    tool_calls = extract_tool_calls(events)

    # Assert
    assert len(tool_calls) == 1
    assert tool_calls[0].id == real_id
    assert tool_calls[0].name == "get_time"
    assert tool_calls[0].args == {}
