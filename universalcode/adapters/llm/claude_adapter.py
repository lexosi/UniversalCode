from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from universalcode.domain.chat import (
    Done,
    Error,
    Message,
    Role,
    StreamEvent,
    TextDelta,
    ToolCallDelta,
    ToolCallEnd,
    ToolCallStart,
)
from universalcode.domain.tool import Tool
from universalcode.ports.llm_port import LLMPort
from universalcode.ports.secrets_port import SecretsPort


class ClaudeAdapter(LLMPort):
    """Anthropic Claude adapter (streaming, no extended-thinking support in v0.1)."""

    BASE_URL: str = "https://api.anthropic.com/v1/messages"
    MODEL: str = "claude-sonnet-4-6"

    def __init__(
        self,
        secrets: SecretsPort,
        httpx_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._secrets = secrets
        self._client = httpx_client

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=60.0, headers={
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            })
        return self._client

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[Tool] | None = None,
        system: str | None = None,
        thinking: bool = False,
        reasoning_effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Stream tokens via SSE, yielding TextDelta / ToolCall* / Done / Error."""
        try:
            api_key = await self._secrets.get_secret("UniversalCode", "anthropic_api_key")
            if api_key is None:
                yield Error(message="Anthropic API key not configured")
                return

            body: dict[str, Any] = {
                "model": self.MODEL,
                "messages": self._format_messages(messages),
                "max_tokens": 4096,
                "stream": True,
            }
            if system is not None:
                body["system"] = system
            if tools:
                body["tools"] = self._format_tools(tools)

            client = await self._ensure_client()

            # Data structures for tool‑call tracking inside the streaming loop.
            index_to_id: dict[int, str] = {}
            open_tool_ids: set[str] = set()

            async with client.stream(
                "POST",
                self.BASE_URL,
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json=body,
            ) as response:
                response.raise_for_status()

                event_type: str | None = None
                async for line in response.aiter_lines():
                    if not line:
                        continue

                    line = line.rstrip("\r\n")

                    if line.startswith("event: "):
                        event_type = line[7:].strip()
                        if event_type == "ping":
                            continue
                        continue

                    if not line.startswith("data: "):
                        continue

                    payload_str = line[6:]
                    try:
                        payload: dict[str, Any] = json.loads(payload_str)
                    except json.JSONDecodeError:
                        continue

                    # ---- content block start
                    if event_type == "content_block_start":
                        block = payload.get("content_block", {})
                        if block.get("type") == "tool_use":
                            tc_id = block.get("id")
                            index = payload.get("index")
                            name = block.get("name", "")
                            if index is not None and tc_id:
                                index_to_id[index] = tc_id
                            yield ToolCallStart(id=tc_id, name=name)
                            if tc_id:
                                open_tool_ids.add(tc_id)
                        # text blocks produce no special event until delta arrives

                    # ---- content block delta
                    elif event_type == "content_block_delta":
                        delta = payload.get("delta", {})
                        dt = delta.get("type")
                        if dt == "text_delta":
                            yield TextDelta(text=delta.get("text", ""))
                        elif dt == "input_json_delta":
                            idx = payload.get("index")
                            if idx is not None:
                                tc_id = index_to_id.get(idx, "")
                                yield ToolCallDelta(
                                    id=tc_id,
                                    args_json_chunk=delta.get("partial_json", ""),
                                )

                    # ---- content block stop
                    elif event_type == "content_block_stop":
                        idx = payload.get("index")
                        if idx is not None:
                            tc_id = index_to_id.pop(idx, None)
                            if tc_id and tc_id in open_tool_ids:
                                yield ToolCallEnd(id=tc_id)
                                open_tool_ids.discard(tc_id)

                    # ---- message_stop marks end of the message
                    elif event_type == "message_stop":
                        # we’ll yield Done outside the loop
                        pass

            # signal completion
            yield Done()

        except httpx.HTTPError as exc:
            yield Error(message=f"Anthropic HTTP error: {exc}")

    # ------------------------------------------------------------------ helpers

    def _format_messages(self, messages: list[Message]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for msg in messages:
            if msg.role == Role.SYSTEM:
                continue  # handled via top-level `system`

            if msg.role == Role.TOOL:
                # Tool result → `tool_result` block inside a `user` message
                # (Anthropic rejects a plain `{"role":"tool"}` with 400).
                # Coalesce CONSECUTIVE tool results into ONE user message:
                # Anthropic requires all tool_result blocks of a turn together
                # (parallel tool use).
                tool_result_block: dict[str, Any] = {
                    "type": "tool_result",
                    "tool_use_id": msg.tool_call_id,
                    "content": msg.content,
                }
                if (
                    result
                    and result[-1]["role"] == "user"
                    and isinstance(result[-1]["content"], list)
                ):
                    result[-1]["content"].append(tool_result_block)
                else:
                    result.append({"role": "user", "content": [tool_result_block]})
                continue

            if msg.role == Role.ASSISTANT and msg.tool_calls:
                # Re-inject the `tool_use` block(s) the assistant requested,
                # preceded by the text block only when there is text.
                blocks: list[dict[str, Any]] = []
                if msg.content:
                    blocks.append({"type": "text", "text": msg.content})
                for tc in msg.tool_calls:
                    blocks.append({
                        "type": "tool_use",
                        "id": tc.id,
                        "name": tc.name,
                        "input": tc.args,
                    })
                result.append({"role": "assistant", "content": blocks})
                continue

            # Plain user / assistant text.
            result.append({"role": msg.role.value, "content": msg.content})
        return result

    def _format_tools(self, tools: list[Tool]) -> list[dict[str, Any]]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.parameters_json_schema,
            }
            for t in tools
        ]
