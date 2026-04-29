from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from universalcode.application.send_message import SendMessageUseCase
from universalcode.domain.chat import (
    Done,
    Message,
    Role,
    StreamEvent,
    TextDelta,
)
from universalcode.domain.tool import Tool
from universalcode.ports.llm_port import LLMPort
from universalcode.ports.storage_port import StoragePort


class _FakeLLM(LLMPort):
    def __init__(self, events: list[StreamEvent]) -> None:
        self._events = events

    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[Tool] | None = None,
        system: str | None = None,
        thinking: bool = False,
        reasoning_effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        for ev in self._events:
            yield ev


class _RecordingStorage(StoragePort):
    def __init__(self) -> None:
        self.messages: list[Message] = []

    async def add_message(self, message: Message) -> None:
        self.messages.append(message)

    # --- remaining abstract methods (not used in this test) ---

    async def add_session(self, session) -> None:
        pass

    async def get_session(self, session_id: str) -> None:
        return None

    async def get_latest_session(self) -> None:
        return None

    async def set_active_session(self, session_id: str) -> None:
        pass

    async def get_messages(self, session_id: str) -> list[Message]:
        return []

    async def add_command(self, command) -> None:
        pass

    async def get_commands(
        self, session_id: str, *, sent_to_chat: bool | None = None
    ) -> list:
        return []

    async def add_diff(self, diff) -> None:
        pass

    async def update_diff_status(
        self, diff_id: str, *, status: str, resolved_at: str
    ) -> None:
        pass

    async def get_diffs(self, session_id: str) -> list:
        return []


@pytest.mark.asyncio
async def test_send_message_persists_assistant_reply() -> None:
    """Stream a TextDelta and Done; verify assistant Message is persisted."""
    llm = _FakeLLM([TextDelta("Hello"), Done()])
    storage = _RecordingStorage()

    use_case = SendMessageUseCase(llm, storage)

    collected: list[StreamEvent] = []
    async for ev in use_case.execute([], system=None):
        collected.append(ev)

    # check streamed events
    assert any(isinstance(e, TextDelta) and e.text == "Hello" for e in collected)
    assert any(isinstance(e, Done) for e in collected)

    # assistant message persisted
    assert len(storage.messages) == 1
    assistant = storage.messages[0]
    assert assistant.role == Role.ASSISTANT
    assert assistant.content == "Hello"
