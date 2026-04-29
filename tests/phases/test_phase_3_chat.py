from __future__ import annotations

import json

import httpx
import pytest
from textual.app import App, ComposeResult
from textual.widgets import Footer, Header, Input, RichLog, Static

from universalcode.adapters.llm.deepseek_adapter import DeepSeekAdapter
from universalcode.adapters.stub_adapters import StubStoragePort
from universalcode.application.send_message import SendMessageUseCase
from universalcode.domain.chat import Message, Role, TextDelta
from universalcode.ports.secrets_port import SecretsPort


class _FakeSecrets(SecretsPort):
    async def get_secret(self, service: str, username: str) -> str | None:
        return "fake-key"

    async def set_secret(self, service: str, username: str, value: str) -> None:
        pass

    async def delete_secret(self, service: str, username: str) -> None:
        pass


class _ChatApp(App[None]):
    CSS_PATH = None  # type: ignore[assignment]  # no external CSS needed

    def __init__(self, use_case: SendMessageUseCase) -> None:
        super().__init__()
        self._use_case = use_case

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("Chat", id="title")
        self._log = RichLog(highlight=True, markup=True, wrap=True, auto_scroll=True)
        yield self._log
        self._input = Input(placeholder="Type…")
        yield self._input
        yield Footer()

    async def on_mount(self) -> None:
        self._input.focus()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        if not text:
            return
        event.input.value = ""
        self._input.disabled = True

        msg = Message(id="u1", role=Role.USER, content=text)
        self._log.write(f"[bold]{text}[/bold]", shrink=False)

        assistant_text = ""
        async for ev in self._use_case.execute([msg], system="You are helpful."):
            if isinstance(ev, TextDelta):
                assistant_text += ev.text
        if assistant_text:
            self._log.write(assistant_text)

        self._input.disabled = False
        self._input.focus()


@pytest.mark.asyncio
async def test_streaming_tokens_appear_in_chat() -> None:
    sse_body = (
        b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\n'
        b'data: {"choices":[{"delta":{"content":" world"}}]}\n\n'
        b'data: [DONE]\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=sse_body,
            headers={"Content-Type": "text/event-stream"},
        )

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)

    secrets = _FakeSecrets()
    llm = DeepSeekAdapter(secrets, httpx_client=client)
    storage = StubStoragePort()
    use_case = SendMessageUseCase(llm, storage)

    app = _ChatApp(use_case)
    async with app.run_test() as pilot:
        inp = app.query_one(Input)
        inp.value = "Hi"
        await pilot.press("enter")
        await pilot.pause()

        log = app.query_one(RichLog)
        ui_text = " ".join(str(line) for line in log.lines)
        assert "Hello world" in ui_text
