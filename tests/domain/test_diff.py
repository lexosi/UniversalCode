from __future__ import annotations

from universalcode.domain.diff import DiffProposal, DiffStatus


def test_diff_pending() -> None:
    dp = DiffProposal(
        file_path="test.txt",
        unified_diff="--- test.txt\n+++ test.txt\n@@ -1 +1 @@\n-old\n+new",
    )
    assert dp.status == DiffStatus.PENDING


def test_diff_rejected_status() -> None:
    dp = DiffProposal(
        file_path="f",
        unified_diff="...diff...",
        status=DiffStatus.REJECTED,
    )
    assert dp.status == DiffStatus.REJECTED
