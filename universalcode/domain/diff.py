from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class DiffStatus(StrEnum):
    PENDING = "pending"
    APPLIED = "applied"
    REJECTED = "rejected"


@dataclass(frozen=True)
class DiffProposal:
    file_path: str
    unified_diff: str
    status: DiffStatus = DiffStatus.PENDING
    proposed_at: str | None = None
    id: str = ""
