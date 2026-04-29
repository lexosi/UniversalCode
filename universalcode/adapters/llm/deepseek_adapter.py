from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx

from universalcode.domain.chat import Message, StreamEvent, TextDelta, Done, Error
from universalcode.domain.tool import Tool
from universalcode.ports.llm_port import LLMPort
from universalcode.ports.secrets_port import SecretsPort


class DeepSeekAdapter(LLMPort):
    """DeepSeek V4 adapter (non‑streaming for v0.1 step 7)."""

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
        """Return the full assistant answer in a single TextDelta, then Done.

        thinking and reasoning_effort are ignored in this version (step 7).
        """
        try:
            api_key = await self._secrets.get_secret("UniversalCode", "deepseek_api_key")
            if api_key is None:
                yield Error(message="DeepSeek API key not configured")
                return

            body: dict = {
                "model": self.MODEL,
                "messages": self._format_messages(messages, system),
                "stream": False,
            }
            if tools:
                body["tools"] = self._format_tools(tools)
                body["tool_choice"] = "auto"

            client = await self._ensure_client()
            resp = await client.post(
                self.BASE_URL,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}",
                },
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()

            choice = data["choices"][0]
            content: str = choice["message"].get("content", "")
            if content:
                yield TextDelta(text=content)
            yield Done()

        except httpx.HTTPError as exc:
            yield Error(message=f"DeepSeek HTTP error: {exc}")


    # helpers ---------------------------------------------------------

    def _format_messages(
        self, messages: list[Message], system: str | None
    ) -> list[dict]:
        result: list[dict] = []
        if system:
            result.append({"role": "system", "content": system})
        for msg in messages:
            result.append({"role": msg.role.value, "content": msg.content})
        return result

    def _format_tools(self, tools: list[Tool]) -> list[dict]:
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
