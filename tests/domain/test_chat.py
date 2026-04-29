from __future__ import annotations

from universalcode.domain.chat import Message, Role, Session, TextDelta


def test_message_creation() -> None:
    msg = Message(id="1", role=Role.USER, content="Hello")
    assert msg.role == Role.USER
    assert msg.content == "Hello"


def test_session_allows_none_title() -> None:
    s = Session(
        id="s1",
        created_at="2026-01-01T00:00:00Z",
        title=None,
        system_prompt="Be helpful",
        model="deepseek-v4-pro",
        cwd="F:\\proyectosprog",
    )
    assert s.title is None


def test_stream_event_type() -> None:
    ev = TextDelta(text="partial")
    assert ev.text == "partial"
