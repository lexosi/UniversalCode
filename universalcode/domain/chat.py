from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from universalcode.domain.tool import ToolCall


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass(frozen=True)
class Message:
    id: str
    role: Role
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None


@dataclass(frozen=True)
class Session:
    id: str
    created_at: str
    title: str | None
    system_prompt: str
    model: str
    cwd: str


# ---------------------------------------------------------------------------
# Sealed StreamEvent hierarchy (domain‑only, no async)


@dataclass(frozen=True)
class StreamEvent:
    """Base class for stream events."""


@dataclass(frozen=True)
class TextDelta(StreamEvent):
    text: str


@dataclass(frozen=True)
class ReasoningDelta(StreamEvent):
    text: str


@dataclass(frozen=True)
class ToolCallStart(StreamEvent):
    id: str
    name: str


@dataclass(frozen=True)
class ToolCallDelta(StreamEvent):
    id: str
    args_json_chunk: str


@dataclass(frozen=True)
class ToolCallEnd(StreamEvent):
    id: str


@dataclass(frozen=True)
class Done(StreamEvent):
    pass


@dataclass(frozen=True)
class Error(StreamEvent):
    message: str
