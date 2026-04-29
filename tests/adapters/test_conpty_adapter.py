from __future__ import annotations

import asyncio
import os

import pytest

pytest.importorskip("pywinpty")

from universalcode.adapters.terminal.conpty_adapter import ConPTYAdapter


@pytest.mark.asyncio
async def test_echo_hello() -> None:
    """Smoke test: spawn cmd, write echo hello, read output, assert presence of hello."""
    adapter = ConPTYAdapter()
    await adapter.start(shell_type="cmd", cwd=os.getcwd())
    try:
        await adapter.write(b"echo hello\r\n")
        # Allow the shell a moment to produce output
        await asyncio.sleep(0.8)
        data = await adapter.read(4096)
        assert b"hello" in data
    finally:
        await adapter.stop()
