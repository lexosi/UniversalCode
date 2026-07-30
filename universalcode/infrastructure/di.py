from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from universalcode.adapters.filesystem.local_fs_adapter import (
    LocalFileSystemAdapter,
)
from universalcode.adapters.llm.claude_adapter import ClaudeAdapter
from universalcode.adapters.llm.deepseek_adapter import DeepSeekAdapter
from universalcode.adapters.secrets.keyring_adapter import KeyringAdapter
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
LLMFactory = Callable[[Config, SecretsPort], LLMPort]
FileSystemFactory = Callable[[Config], FileSystemPort]
SecretsFactory = Callable[[], SecretsPort]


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


def _default_secrets_factory() -> SecretsPort:
    return KeyringAdapter()


def _default_filesystem_factory(config: Config) -> FileSystemPort:
    return LocalFileSystemAdapter(config.app.cwd)


def _default_llm_factory(config: Config, secrets: SecretsPort) -> LLMPort:
    # Production default: pick the real adapter by configured provider and wire
    # its model from config so provider/model stay in sync. Both adapters read
    # their API key lazily from `secrets` (KeyringAdapter) at stream time and
    # yield an explicit `Error` stream event when the key is missing — a clearer
    # signal than a silent stub, and it never crashes start-up (non-opaque
    # failure). The default path with a configured provider + present key builds
    # the real adapter and issues real requests.
    if config.llm.provider == "deepseek":
        deepseek = DeepSeekAdapter(secrets)
        deepseek.MODEL = config.llm.deepseek_model
        return deepseek
    claude = ClaudeAdapter(secrets)
    claude.MODEL = config.llm.anthropic_model
    return claude


def build_dependencies(
    confirmer: ConfirmerCallback | None = None,
    *,
    terminal_factory: TerminalFactory | None = None,
    storage_factory: StorageFactory | None = None,
    llm_factory: LLMFactory | None = None,
    filesystem_factory: FileSystemFactory | None = None,
    secrets_factory: SecretsFactory | None = None,
) -> Dependencies:
    config = load_config()
    factory: TerminalFactory = terminal_factory or _default_terminal_factory
    cmd_term: TerminalPort = factory()
    ps_term: TerminalPort = factory()
    terminals: dict[str, TerminalPort] = {"cmd": cmd_term, "powershell": ps_term}

    storage: StoragePort = (storage_factory or _default_storage_factory)(config)
    secrets: SecretsPort = (secrets_factory or _default_secrets_factory)()
    llm: LLMPort = (llm_factory or _default_llm_factory)(config, secrets)
    filesystem: FileSystemPort = (
        filesystem_factory or _default_filesystem_factory
    )(config)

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
