from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

from universalcode.domain.chat import Done, Message, Role, StreamEvent, TextDelta
from universalcode.domain.tool import Tool
from universalcode.ports.llm_port import LLMPort
from universalcode.ports.storage_port import StoragePort


class SendMessageUseCase:
    """Orchestrate streaming an LLM response and persisting the assistant message.

    For v0.1 the user message must already be added to storage before
    calling this use case (including it in the *messages* list).
    """

    def __init__(self, llm: LLMPort, storage: StoragePort) -> None:
        self._llm = llm
        self._storage = storage

    async def execute(
        self,
        messages: list[Message],
        *,
        tools: list[Tool] | None = None,
        system: str | None = None,
        thinking: bool = False,
        reasoning_effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Stream the assistant reply and persist it as a single Message."""
        text_parts: list[str] = []

        async for event in self._llm.stream(
            messages,
            tools=tools,
            system=system,
            thinking=thinking,
            reasoning_effort=reasoning_effort,
        ):
            yield event
            if isinstance(event, TextDelta):
                text_parts.append(event.text)
            if isinstance(event, Done):
                break

        assistant_content = "".join(text_parts)
        if assistant_content:
            assistant_msg = Message(
                id=str(uuid.uuid4()),
                role=Role.ASSISTANT,
                content=assistant_content,
            )
            await self._storage.add_message(assistant_msg)
