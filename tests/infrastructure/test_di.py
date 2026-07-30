"""Regression tests for `build_dependencies` real-adapter wiring.

Context: a CRITICAL bug wired stub adapters unconditionally. The fix makes
`build_dependencies` instantiate the real adapters selected by
`config.llm.provider`, while exposing keyword-only override factories
(`llm_factory` / `filesystem_factory` / `secrets_factory`) for tests.

These tests lock that contract so the stub cannot silently return:

1. provider="deepseek"  -> deps.llm is DeepSeekAdapter, MODEL == deepseek_model.
2. provider non-deepseek -> deps.llm is ClaudeAdapter,   MODEL == anthropic_model.
3. Override factories short-circuit the real defaults (stubs are honoured).
4. Default (no override) wires the *production* adapters:
   filesystem == LocalFileSystemAdapter, secrets == KeyringAdapter.
   This case #4 is the key regression guard against the original bug.

No network / keyring / filesystem walk happens: adapter construction is
I/O-free (API keys are read lazily at stream time), and the noisy
terminal/storage deps are always replaced with stubs so nothing is spawned.
"""

from __future__ import annotations

import pytest

from universalcode.adapters.filesystem.local_fs_adapter import (
    LocalFileSystemAdapter,
)
from universalcode.adapters.llm.claude_adapter import ClaudeAdapter
from universalcode.adapters.llm.deepseek_adapter import DeepSeekAdapter
from universalcode.adapters.secrets.keyring_adapter import KeyringAdapter
from universalcode.adapters.stub_adapters import (
    StubFileSystemPort,
    StubLLMPort,
    StubSecretsPort,
    StubStoragePort,
    StubTerminalPort,
)
from universalcode.infrastructure import di
from universalcode.infrastructure.config import (
    AppConfig,
    Config,
    LLMConfig,
    SecurityConfig,
    StorageConfig,
    TerminalsConfig,
)
from universalcode.ports.filesystem_port import FileSystemPort
from universalcode.ports.llm_port import LLMPort
from universalcode.ports.secrets_port import SecretsPort
from universalcode.ports.storage_port import StoragePort
from universalcode.ports.terminal_port import TerminalPort

# Sentinel model names that differ from the adapter class defaults, so an
# assertion of MODEL == config value proves the factory read config (not the
# class-level default that happens to coincide).
_DEEPSEEK_MODEL = "deepseek-sentinel-42"
_ANTHROPIC_MODEL = "claude-sentinel-99"


def _make_config(provider: str) -> Config:
    """Build a fully-populated Config with the given provider, no disk I/O."""
    return Config(
        app=AppConfig(cwd="C:\\project", theme="dark"),
        llm=LLMConfig(
            provider=provider,
            deepseek_model=_DEEPSEEK_MODEL,
            deepseek_thinking_enabled=False,
            deepseek_reasoning_effort="high",
            anthropic_model=_ANTHROPIC_MODEL,
            default_system_prompt="You are concise.",
        ),
        terminals=TerminalsConfig(
            powershell_prompt_regex="ps",
            cmd_prompt_regex="cmd",
        ),
        security=SecurityConfig(allow_read_outside_cwd=False, dangerous_patterns=[]),
        storage=StorageConfig(db_path=":memory:"),
    )


# --- stub factories for the deps we never want to actually build in tests ---
# ConPTYAdapter(elevated=True) would spawn a real elevated process and
# SqliteStorageAdapter would touch disk; both are irrelevant to this contract.


def _stub_terminal_factory() -> TerminalPort:
    return StubTerminalPort()


def _stub_storage_factory(config: Config) -> StoragePort:
    return StubStoragePort()


def _stub_llm_factory(config: Config, secrets: SecretsPort) -> LLMPort:
    return StubLLMPort()


def _stub_filesystem_factory(config: Config) -> FileSystemPort:
    return StubFileSystemPort()


def _stub_secrets_factory() -> SecretsPort:
    return StubSecretsPort()


def _patch_load_config(monkeypatch: pytest.MonkeyPatch, provider: str) -> None:
    """Force `di.load_config` to return an in-memory Config (no config.toml)."""
    config = _make_config(provider)
    monkeypatch.setattr(di, "load_config", lambda: config)


# --------------------------------------------------------------------------- #
# Case 1 — provider="deepseek" resolves to the real DeepSeekAdapter + model.
# --------------------------------------------------------------------------- #
def test_deepseek_provider_wires_real_deepseek_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    _patch_load_config(monkeypatch, provider="deepseek")

    # Act — keep llm/filesystem/secrets at their production defaults.
    deps = di.build_dependencies(
        terminal_factory=_stub_terminal_factory,
        storage_factory=_stub_storage_factory,
    )

    # Assert
    assert isinstance(deps.llm, DeepSeekAdapter)
    assert deps.llm.MODEL == _DEEPSEEK_MODEL


# --------------------------------------------------------------------------- #
# Case 2 — any non-deepseek provider resolves to the real ClaudeAdapter + model.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("provider", ["anthropic", "openai", "somethingelse"])
def test_non_deepseek_provider_wires_real_claude_adapter(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    # Arrange
    _patch_load_config(monkeypatch, provider=provider)

    # Act
    deps = di.build_dependencies(
        terminal_factory=_stub_terminal_factory,
        storage_factory=_stub_storage_factory,
    )

    # Assert
    assert isinstance(deps.llm, ClaudeAdapter)
    assert deps.llm.MODEL == _ANTHROPIC_MODEL


# --------------------------------------------------------------------------- #
# Case 3 — override factories short-circuit the real defaults.
# --------------------------------------------------------------------------- #
def test_override_factories_replace_real_adapters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange — provider="deepseek" would otherwise build a real DeepSeekAdapter.
    _patch_load_config(monkeypatch, provider="deepseek")

    # Act
    deps = di.build_dependencies(
        terminal_factory=_stub_terminal_factory,
        storage_factory=_stub_storage_factory,
        llm_factory=_stub_llm_factory,
        filesystem_factory=_stub_filesystem_factory,
        secrets_factory=_stub_secrets_factory,
    )

    # Assert — the override cut the real default off in every slot.
    assert isinstance(deps.llm, StubLLMPort)
    assert isinstance(deps.filesystem, StubFileSystemPort)
    assert isinstance(deps.secrets, StubSecretsPort)
    assert not isinstance(deps.llm, DeepSeekAdapter)


# --------------------------------------------------------------------------- #
# Case 4 — KEY REGRESSION GUARD: without overrides the production wiring is real.
# The original bug returned stubs here; this pins the real adapters.
# --------------------------------------------------------------------------- #
def test_default_wiring_uses_real_production_adapters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    _patch_load_config(monkeypatch, provider="deepseek")

    # Act — only terminal/storage stubbed (noise); llm/filesystem/secrets default.
    deps = di.build_dependencies(
        terminal_factory=_stub_terminal_factory,
        storage_factory=_stub_storage_factory,
    )

    # Assert — real production adapters, NOT stubs.
    assert isinstance(deps.filesystem, LocalFileSystemAdapter)
    assert isinstance(deps.secrets, KeyringAdapter)
    assert isinstance(deps.llm, DeepSeekAdapter)
    assert not isinstance(deps.filesystem, StubFileSystemPort)
    assert not isinstance(deps.secrets, StubSecretsPort)
    assert not isinstance(deps.llm, StubLLMPort)
