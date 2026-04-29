"""Unit tests for BridgeToChatUseCase formatting (spec §5.6 mode A)."""

from __future__ import annotations

from typing import Literal

from universalcode.application.bridge_to_chat import BridgeToChatUseCase
from universalcode.domain.terminal import CommandCapture


def _capture(
    shell: Literal["powershell", "cmd"], command: str, output: str
) -> CommandCapture:
    return CommandCapture(
        shell=shell,
        command=command,
        output=output,
        exit_code=None,
        captured_at="2026-04-29T00:00:00+00:00",
        initiated_by="user",
    )


def test_formats_powershell_capture() -> None:
    use_case = BridgeToChatUseCase()
    block = use_case.execute(_capture("powershell", "Get-Date", "Wednesday"))
    assert block == "[Captured from PowerShell]\n$ Get-Date\nWednesday"


def test_formats_cmd_capture() -> None:
    use_case = BridgeToChatUseCase()
    block = use_case.execute(_capture("cmd", "echo hello", "hello"))
    assert block == "[Captured from CMD]\n$ echo hello\nhello"


def test_empty_output_omits_trailing_line() -> None:
    use_case = BridgeToChatUseCase()
    block = use_case.execute(_capture("cmd", "rem nothing", ""))
    assert block == "[Captured from CMD]\n$ rem nothing"


def test_multiline_output_preserved_verbatim() -> None:
    use_case = BridgeToChatUseCase()
    block = use_case.execute(
        _capture("cmd", "dir", "file_a.txt\nfile_b.txt")
    )
    assert block == "[Captured from CMD]\n$ dir\nfile_a.txt\nfile_b.txt"
