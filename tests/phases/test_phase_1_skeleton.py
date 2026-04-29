from __future__ import annotations

from universalcode import __main__
from universalcode.infrastructure.di import build_dependencies
from universalcode.ports.filesystem_port import FileSystemPort
from universalcode.ports.llm_port import LLMPort
from universalcode.ports.secrets_port import SecretsPort
from universalcode.ports.storage_port import StoragePort
from universalcode.ports.terminal_port import TerminalPort


def test_main_prints_ok(capsys: object) -> None:
    __main__.main(skeleton=True)
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert captured.out.strip() == "ok"


def test_di_resolves_all_port_interfaces() -> None:
    deps = build_dependencies()
    assert isinstance(deps.llm, LLMPort)
    assert isinstance(deps.terminal, TerminalPort)
    assert isinstance(deps.storage, StoragePort)
    assert isinstance(deps.filesystem, FileSystemPort)
    assert isinstance(deps.secrets, SecretsPort)
