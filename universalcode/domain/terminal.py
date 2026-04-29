from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class CommandCapture:
    shell: Literal["powershell", "cmd"]
    command: str
    output: str
    exit_code: int | None
    captured_at: str
    initiated_by: Literal["user", "ai"]
