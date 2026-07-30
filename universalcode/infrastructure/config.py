from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

import tomli
import tomli_w

# ---------------------------------------------------------------------------
# domain-level config value objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AppConfig:
    cwd: str
    theme: str


@dataclass(frozen=True)
class LLMConfig:
    provider: Literal["deepseek", "anthropic"]
    deepseek_model: str
    deepseek_thinking_enabled: bool
    deepseek_reasoning_effort: str
    anthropic_model: str
    default_system_prompt: str


@dataclass(frozen=True)
class TerminalsConfig:
    powershell_prompt_regex: str
    cmd_prompt_regex: str


@dataclass(frozen=True)
class SecurityConfig:
    allow_read_outside_cwd: bool
    dangerous_patterns: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class StorageConfig:
    db_path: str


@dataclass(frozen=True)
class Config:
    app: AppConfig
    llm: LLMConfig
    terminals: TerminalsConfig
    security: SecurityConfig
    storage: StorageConfig


# ---------------------------------------------------------------------------
# constants
# ---------------------------------------------------------------------------

_DEFAULT_SYSTEM_PROMPT = (
    "You are a senior pair-programming assistant working inside a Windows TUI. "
    "Be concise. Prefer minimal diffs. Ask before destructive actions."
)

_DEFAULT_DANGEROUS_PATTERNS: list[str] = [
    "\\brm\\s+-rf",
    "Remove-Item.*-Recurse",
    "\\bformat\\s+[A-Z]:",
    "\\bdel\\s+/[FQS]",
    "\\bshutdown\\b",
    "\\breg\\s+delete\\b",
    "Set-ExecutionPolicy",
    "Invoke-WebRequest.*\\|.*Invoke-Expression",
    "\\biex\\s",
    "\\bdiskpart\\b",
    "\\bcipher\\b.*\\/w",
]


def _raw_defaults() -> dict[str, Any]:
    """Return the default TOML document used when no config file exists."""
    return {
        "app": {"cwd": os.getcwd(), "theme": "dark"},
        "llm": {
            "provider": "deepseek",
            "deepseek_model": "deepseek-v4-pro",
            "deepseek_thinking_enabled": False,
            "deepseek_reasoning_effort": "high",
            "anthropic_model": "claude-sonnet-4-6",
            "default_system_prompt": _DEFAULT_SYSTEM_PROMPT,
        },
        "terminals": {
            "powershell_prompt_regex": "^PS [A-Za-z]:\\\\.*?> $",
            "cmd_prompt_regex": "^[A-Za-z]:\\\\.*?>$",
        },
        "security": {
            "allow_read_outside_cwd": False,
            "dangerous_patterns": _DEFAULT_DANGEROUS_PATTERNS,
        },
        "storage": {
            "db_path": os.path.join(
                os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")),
                "UniversalCode",
                "universalcode.db",
            ),
        },
    }


def _config_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata is None:
        appdata = str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "UniversalCode"


def _write_default(file_path: Path) -> None:
    defaults = _raw_defaults()
    with file_path.open("wb") as fh:
        tomli_w.dump(defaults, fh)


def _build_config(data: dict[str, Any]) -> Config:
    raw = _raw_defaults()

    def _val(section: str, key: str) -> Any:
        return data.get(section, {}).get(key, raw[section][key])

    provider_raw = str(_val("llm", "provider"))
    if provider_raw not in ("deepseek", "anthropic"):
        raise ValueError(
            f"unknown llm provider: {provider_raw!r}; expected 'deepseek' or 'anthropic'"
        )
    provider = cast(Literal["deepseek", "anthropic"], provider_raw)

    return Config(
        app=AppConfig(
            cwd=str(_val("app", "cwd")),
            theme=str(_val("app", "theme")),
        ),
        llm=LLMConfig(
            provider=provider,
            deepseek_model=str(_val("llm", "deepseek_model")),
            deepseek_thinking_enabled=bool(_val("llm", "deepseek_thinking_enabled")),
            deepseek_reasoning_effort=str(_val("llm", "deepseek_reasoning_effort")),
            anthropic_model=str(_val("llm", "anthropic_model")),
            default_system_prompt=str(_val("llm", "default_system_prompt")),
        ),
        terminals=TerminalsConfig(
            powershell_prompt_regex=str(_val("terminals", "powershell_prompt_regex")),
            cmd_prompt_regex=str(_val("terminals", "cmd_prompt_regex")),
        ),
        security=SecurityConfig(
            allow_read_outside_cwd=bool(_val("security", "allow_read_outside_cwd")),
            dangerous_patterns=list(_val("security", "dangerous_patterns")),
        ),
        storage=StorageConfig(db_path=str(_val("storage", "db_path"))),
    )


def load_config() -> Config:
    config_dir = _config_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    config_path = config_dir / "config.toml"
    if not config_path.exists():
        _write_default(config_path)
    with config_path.open("rb") as fh:
        data = tomli.load(fh)
    return _build_config(data)
