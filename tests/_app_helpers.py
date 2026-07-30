"""Shared test helpers for building stub-only Dependencies.

The DI default points storage at a real SqliteStorageAdapter (production
wiring). Tests that boot ``UniversalCodeApp`` must override that to avoid
touching the real ``%APPDATA%`` DB. This module centralises that override.
"""

from __future__ import annotations

from universalcode.adapters.stub_adapters import (
    StubFileSystemPort,
    StubLLMPort,
    StubSecretsPort,
    StubStoragePort,
    StubTerminalPort,
)
from universalcode.infrastructure.config import Config
from universalcode.infrastructure.di import Dependencies, build_dependencies
from universalcode.ports.storage_port import StoragePort
from universalcode.ports.terminal_port import TerminalPort


def stub_terminal_factory() -> TerminalPort:
    return StubTerminalPort()


def stub_storage_factory(config: Config) -> StoragePort:
    return StubStoragePort()


def make_stub_dependencies() -> Dependencies:
    """Build Dependencies wired entirely with stub adapters."""
    return build_dependencies(
        terminal_factory=stub_terminal_factory,
        storage_factory=stub_storage_factory,
        llm_factory=lambda config, secrets: StubLLMPort(),
        filesystem_factory=lambda config: StubFileSystemPort(),
        secrets_factory=lambda: StubSecretsPort(),
    )
