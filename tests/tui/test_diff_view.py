from __future__ import annotations

import pytest
from textual.app import App, ComposeResult

from universalcode.application.apply_diff import compute_patched_text
from universalcode.domain.file_tree import FileNode
from universalcode.ports.filesystem_port import FileSystemPort
from universalcode.tui.widgets.diff_view import DiffViewModal


class _RecordingFileSystem(FileSystemPort):
    def __init__(self) -> None:
        self.contents: dict[str, str] = {"file.txt": "line1\n"}
        self.applied_diffs: list[tuple[str, str]] = []

    async def read_file(self, path: str) -> str:
        return self.contents.get(path, "")

    async def apply_diff(self, path: str, unified_diff: str) -> None:
        self.applied_diffs.append((path, unified_diff))
        self.contents[path] = compute_patched_text(self.contents.get(path, ""), unified_diff)

    async def list_directory(self, path: str) -> list[FileNode]:
        return []


class _AcceptApp(App[None]):
    def __init__(self, fs: FileSystemPort) -> None:
        super().__init__()
        self._fs = fs
        self._pending_diff: str = ""
        self._pending_file: str = ""

    def compose(self) -> ComposeResult:
        yield from ()

    async def on_mount(self) -> None:
        diff = "--- file.txt\n+++ file.txt\n@@ -1 +1 @@\n-line1\n+changed\n"
        self._pending_file = "file.txt"
        self._pending_diff = diff
        modal = DiffViewModal(self._fs, self._pending_file, self._pending_diff)
        self.push_screen(modal)
        self.decision_future = modal.decision_future

    async def on_diff_view_modal_decision_made(
        self, message: DiffViewModal.DecisionMade
    ) -> None:
        if message.accepted:
            await self._fs.apply_diff(self._pending_file, self._pending_diff)


@pytest.mark.asyncio
async def test_accept_diff_applies_file() -> None:
    fs = _RecordingFileSystem()
    app = _AcceptApp(fs)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("a")
        await pilot.pause()

        assert len(fs.applied_diffs) == 1
        assert fs.contents["file.txt"] == "changed\n"


class _RejectApp(App[None]):
    def __init__(self, fs: FileSystemPort) -> None:
        super().__init__()
        self._fs = fs
        self._pending_diff: str = ""
        self._pending_file: str = ""

    def compose(self) -> ComposeResult:
        yield from ()

    async def on_mount(self) -> None:
        diff = "--- file.txt\n+++ file.txt\n@@ -1 +1 @@\n-line1\n+changed\n"
        self._pending_file = "file.txt"
        self._pending_diff = diff
        modal = DiffViewModal(self._fs, self._pending_file, self._pending_diff)
        self.push_screen(modal)
        self.decision_future = modal.decision_future

    async def on_diff_view_modal_decision_made(
        self, message: DiffViewModal.DecisionMade
    ) -> None:
        if message.accepted:
            await self._fs.apply_diff(self._pending_file, self._pending_diff)


@pytest.mark.asyncio
async def test_reject_leaves_file_unchanged() -> None:
    fs = _RecordingFileSystem()
    app = _RejectApp(fs)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()

        assert len(fs.applied_diffs) == 0
        assert fs.contents["file.txt"] == "line1\n"
