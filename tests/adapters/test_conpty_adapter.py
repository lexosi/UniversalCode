from __future__ import annotations

import asyncio
import os

import pytest

pytest.importorskip("winpty")

from universalcode.adapters.terminal.conpty_adapter import ConPTYAdapter


@pytest.mark.asyncio
async def test_echo_hello() -> None:
    """Smoke test: spawn cmd, write echo hello, read output, assert presence of hello."""
    adapter = ConPTYAdapter()
    await adapter.start(shell_type="cmd", cwd=os.getcwd())
    try:
        await adapter.write(b"echo hello\r\n")
        deadline = asyncio.get_running_loop().time() + 3.0
        buffer = b""
        while asyncio.get_running_loop().time() < deadline:
            chunk = await adapter.read(4096)
            if chunk:
                buffer += chunk
                if b"hello" in buffer:
                    break
            await asyncio.sleep(0.1)
        assert b"hello" in buffer
    finally:
        await adapter.stop()
