from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from universalcode.adapters.stub_adapters import (
    StubFileSystemPort,
    StubLLMPort,
    StubSecretsPort,
)
from universalcode.adapters.storage.sqlite_adapter import SqliteStorageAdapter
from universalcode.adapters.terminal.conpty_adapter import ConPTYAdapter
from universalcode.application.bridge_to_chat import BridgeToChatUseCase
from universalcode.application.execute_ai_command import (
    ConfirmerCallback,
    ExecuteAICommandUseCase,
)
from universalcode.application.load_project_context import (
    LoadProjectContextUseCase,
)
from universalcode.application.send_message import SendMessageUseCase
from universalcode.infrastructure.config import Config, load_config
from universalcode.ports.filesystem_port import FileSystemPort
from universalcode.ports.llm_port import LLMPort
from universalcode.ports.secrets_port import SecretsPort
from universalcode.ports.storage_port import StoragePort
from universalcode.ports.terminal_port import TerminalPort

TerminalFactory = Callable[[], TerminalPort]
StorageFactory = Callable[[Config], StoragePort]


@dataclass(frozen=True)
class Dependencies:
    config: Config
    llm: LLMPort
    terminal: TerminalPort
    terminals: dict[str, TerminalPort]
    storage: StoragePort
    filesystem: FileSystemPort
    secrets: SecretsPort
    send_message: SendMessageUseCase
    execute_ai_command: ExecuteAICommandUseCase
    bridge_to_chat: BridgeToChatUseCase
    load_project_context: LoadProjectContextUseCase


async def _default_reject_confirmer(
    shell: str, command: str, is_dangerous: bool
) -> bool:
    """Safe fallback used when no UI confirmer is supplied (e.g. headless tests)."""
    return False


def _default_terminal_factory() -> TerminalPort:
    return ConPTYAdapter(elevated=True)


def _default_storage_factory(config: Config) -> StoragePort:
    return SqliteStorageAdapter(config.storage.db_path)


def build_dependencies(
    confirmer: ConfirmerCallback | None = None,
    *,
    terminal_factory: TerminalFactory | None = None,
    storage_factory: StorageFactory | None = None,
) -> Dependencies:
    config = load_config()
    factory: TerminalFactory = terminal_factory or _default_terminal_factory
    cmd_term: TerminalPort = factory()
    ps_term: TerminalPort = factory()
    terminals: dict[str, TerminalPort] = {"cmd": cmd_term, "powershell": ps_term}

    llm: LLMPort = StubLLMPort()
    storage: StoragePort = (storage_factory or _default_storage_factory)(config)
    filesystem: FileSystemPort = StubFileSystemPort()
    secrets: SecretsPort = StubSecretsPort()

    send_message = SendMessageUseCase(llm, storage)
    execute_ai_command = ExecuteAICommandUseCase(
        terminals=terminals,
        prompt_regexes={
            "cmd": config.terminals.cmd_prompt_regex,
            "powershell": config.terminals.powershell_prompt_regex,
        },
        dangerous_patterns=config.security.dangerous_patterns,
        confirmer=confirmer or _default_reject_confirmer,
    )
    bridge_to_chat = BridgeToChatUseCase()
    load_project_context = LoadProjectContextUseCase(
        storage,
        default_model=(
            config.llm.deepseek_model
            if config.llm.provider == "deepseek"
            else config.llm.anthropic_model
        ),
        default_system_prompt=config.llm.default_system_prompt,
        default_cwd=config.app.cwd,
    )

    return Dependencies(
        config=config,
        llm=llm,
        terminal=cmd_term,
        terminals=terminals,
        storage=storage,
        filesystem=filesystem,
        secrets=secrets,
        send_message=send_message,
        execute_ai_command=execute_ai_command,
        bridge_to_chat=bridge_to_chat,
        load_project_context=load_project_context,
    )
