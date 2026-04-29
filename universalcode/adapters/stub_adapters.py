from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Literal

from universalcode.domain.chat import Done, Message, Session, StreamEvent
from universalcode.domain.diff import DiffProposal
from universalcode.domain.file_tree import FileNode
from universalcode.domain.terminal import CommandCapture
from universalcode.domain.tool import Tool
from universalcode.ports.filesystem_port import FileSystemPort
from universalcode.ports.llm_port import LLMPort
from universalcode.ports.secrets_port import SecretsPort
from universalcode.ports.storage_port import StoragePort
from universalcode.ports.terminal_port import TerminalPort


class StubLLMPort(LLMPort):
    async def stream(
        self,
        messages: list[Message],
        *,
        tools: list[Tool] | None = None,
        system: str | None = None,
        thinking: bool = False,
        reasoning_effort: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        yield Done()
        return


class StubTerminalPort(TerminalPort):
    async def start(self, shell_type: Literal["powershell", "cmd"], cwd: str) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def write(self, data: bytes) -> None:
        pass

    async def read(self, size: int) -> bytes:
        return b""

    async def set_winsize(self, rows: int, cols: int) -> None:
        pass


class StubStoragePort(StoragePort):
    async def add_session(self, session: Session) -> None:
        pass

    async def get_session(self, session_id: str) -> Session | None:
        return None

    async def get_latest_session(self) -> Session | None:
        return None

    async def set_active_session(self, session_id: str) -> None:
        pass

    async def add_message(self, message: Message) -> None:
        pass

    async def get_messages(self, session_id: str) -> list[Message]:
        return []

    async def add_command(self, command: CommandCapture) -> None:
        pass

    async def get_commands(
        self, session_id: str, *, sent_to_chat: bool | None = None
    ) -> list[CommandCapture]:
        return []

    async def add_diff(self, diff: DiffProposal) -> None:
        pass

    async def update_diff_status(self, diff_id: str, *, status: str, resolved_at: str) -> None:
        pass

    async def get_diffs(self, session_id: str) -> list[DiffProposal]:
        return []


class StubFileSystemPort(FileSystemPort):
    async def read_file(self, path: str) -> str:
        return ""

    async def apply_diff(self, path: str, unified_diff: str) -> None:
        pass

    async def list_directory(self, path: str) -> list[FileNode]:
        return []


class StubSecretsPort(SecretsPort):
    async def get_secret(self, service: str, username: str) -> str | None:
        return None

    async def set_secret(self, service: str, username: str, value: str) -> None:
        pass

    async def delete_secret(self, service: str, username: str) -> None:
        pass
