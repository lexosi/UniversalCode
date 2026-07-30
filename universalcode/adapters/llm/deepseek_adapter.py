from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from universalcode.domain.chat import (
    Done,
    Error,
    Message,
    ReasoningDelta,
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


class DeepSeekAdapter(LLMPort):
    """DeepSeek V4 adapter with SSE streaming and full thinking-mode support."""

    BASE_URL: str = "https://api.deepseek.com/v1/chat/completions"
    MODEL: str = "deepseek-v4-pro"

    def __init__(
        self,
        secrets: SecretsPort,
        httpx_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._secrets = secrets
        self._client = httpx_client

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=60.0)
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
        """Stream tokens as SSE, emitting TextDelta, ReasoningDelta, tool-call events, Done/Error."""
        try:
            api_key = await self._secrets.get_secret("UniversalCode", "deepseek_api_key")
            if api_key is None:
                yield Error(message="DeepSeek API key not configured")
                return

            body: dict[str, Any] = {
                "model": self.MODEL,
                "messages": self._format_messages(messages, system, thinking=thinking),
                "stream": True,
            }
            if tools:
                body["tools"] = self._format_tools(tools)
                body["tool_choice"] = "auto"

            if thinking:
                body["thinking"] = {"type": "enabled"}
                body["reasoning_effort"] = reasoning_effort or "high"

            client = await self._ensure_client()
            open_tool_ids: set[str] = set()
            # Map the stream `index` (stable across chunks) to the real
            # OpenAI tool-call `id` (delivered only in the first chunk) so
            # Start/Delta/End all emit the same id. Mirrors claude_adapter.py.
            index_to_id: dict[int, str] = {}

            async with client.stream(
                "POST",
                self.BASE_URL,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}",
                },
                json=body,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line or not line.startswith("data: "):
                        continue
                    chunk_str = line[6:]  # strip "data: "
                    if chunk_str.strip() == "[DONE]":
                        break
                    chunk = json.loads(chunk_str)
                    choices = chunk.get("choices", [])
                    if not choices:
                        continue

                    delta = choices[0].get("delta", {})
                    finish = choices[0].get("finish_reason")

                    # content tokens
                    if delta.get("content"):
                        yield TextDelta(text=delta["content"])

                    # reasoning tokens (only present when thinking=True)
                    if delta.get("reasoning_content"):
                        yield ReasoningDelta(text=delta["reasoning_content"])

                    # tool calls
                    for tc in delta.get("tool_calls", []):
                        idx = tc["index"]
                        if "id" in tc:
                            # First chunk of this tool call: register the real id.
                            real_id = tc["id"]
                            index_to_id[idx] = real_id
                            if real_id not in open_tool_ids:
                                yield ToolCallStart(
                                    id=real_id,
                                    name=tc.get("function", {}).get("name", ""),
                                )
                                open_tool_ids.add(real_id)
                        else:
                            real_id = index_to_id.get(idx, "")
                            if not real_id:
                                # name-before-id: emit Start keyed by the stream
                                # index until the real id shows up (graceful).
                                real_id = str(idx)
                                fn = tc.get("function", {})
                                name = fn.get("name")
                                if name and real_id not in open_tool_ids:
                                    yield ToolCallStart(id=real_id, name=name)
                                    open_tool_ids.add(real_id)
                                index_to_id[idx] = real_id
                        if "function" in tc and "arguments" in tc["function"]:
                            args = tc["function"]["arguments"]
                            yield ToolCallDelta(id=real_id, args_json_chunk=args)

                    # finish reason – close any open tool calls
                    if finish:
                        for tc_id in list(open_tool_ids):
                            yield ToolCallEnd(id=tc_id)
                        open_tool_ids.clear()

            yield Done()

        except httpx.HTTPError as exc:
            yield Error(message=f"DeepSeek HTTP error: {exc}")


    # helpers ---------------------------------------------------------

    def _format_messages(
        self, messages: list[Message], system: str | None, *, thinking: bool = False
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        if system:
            result.append({"role": "system", "content": system})
        for msg in messages:
            if msg.role == Role.TOOL:
                # Tool result → OpenAI `role:"tool"` carrying the tool_call_id
                # that matches the preceding assistant `tool_calls[].id`.
                # Without the id (and the assistant array) DeepSeek returns 400
                # "tool message must respond to preceding tool_calls".
                result.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.tool_call_id,
                        "content": msg.content,
                    }
                )
                continue

            d: dict[str, Any] = {"role": msg.role.value, "content": msg.content}

            if msg.role == Role.ASSISTANT:
                if msg.tool_calls:
                    # OpenAI: an assistant that requests tools carries the
                    # `tool_calls` array; `arguments` is a JSON *string*.
                    # `content` is null when there is no accompanying text.
                    d["content"] = msg.content if msg.content else None
                    d["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.args),
                            },
                        }
                        for tc in msg.tool_calls
                    ]
                if thinking:
                    reasoning = msg.metadata.get("reasoning_content")
                    if reasoning:
                        d["reasoning_content"] = reasoning

            result.append(d)
        return result

    def _format_tools(self, tools: list[Tool]) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters_json_schema,
                },
            }
            for t in tools
        ]
