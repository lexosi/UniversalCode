from __future__ import annotations

from universalcode.domain.terminal import CommandCapture


def test_user_initiated() -> None:
    cap = CommandCapture(
        shell="powershell",
        command="ls",
        output="...",
        exit_code=0,
        captured_at="2026-01-01T00:00:00Z",
        initiated_by="user",
    )
    assert cap.initiated_by == "user"


def test_ai_initiated() -> None:
    cap = CommandCapture(
        shell="cmd",
        command="dir",
        output="...",
        exit_code=0,
        captured_at="2026-01-01T00:00:00Z",
        initiated_by="ai",
    )
    assert cap.initiated_by == "ai"
