from __future__ import annotations

from dataclasses import dataclass

from universalcode.adapters.stub_adapters import (
    StubFileSystemPort,
    StubLLMPort,
    StubSecretsPort,
    StubStoragePort,
    StubTerminalPort,
)
from universalcode.infrastructure.config import Config, load_config
from universalcode.ports.filesystem_port import FileSystemPort
from universalcode.ports.llm_port import LLMPort
from universalcode.ports.secrets_port import SecretsPort
from universalcode.ports.storage_port import StoragePort
from universalcode.ports.terminal_port import TerminalPort


@dataclass(frozen=True)
class Dependencies:
    config: Config
    llm: LLMPort
    terminal: TerminalPort
    storage: StoragePort
    filesystem: FileSystemPort
    secrets: SecretsPort


def build_dependencies() -> Dependencies:
    config = load_config()
    return Dependencies(
        config=config,
        llm=StubLLMPort(),
        terminal=StubTerminalPort(),
        storage=StubStoragePort(),
        filesystem=StubFileSystemPort(),
        secrets=StubSecretsPort(),
    )
