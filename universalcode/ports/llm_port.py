from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from universalcode.domain.chat import Message, StreamEvent
from universalcode.domain.tool import Tool


class LLMPort(ABC):
    """Interface for streaming responses from an LLM provider."""

    @abstractmethod
    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[Tool] | None = None,
        system: str | None = None,
        thinking: bool = False,
        reasoning_effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Yield StreamEvent instances token by token (or tool-call by tool-call)."""
        ...
