from __future__ import annotations

import pytest

from universalcode.adapters.secrets.keyring_adapter import KeyringAdapter


@pytest.mark.asyncio
async def test_set_and_get_secret(monkeypatch) -> None:
    """Happy‑path: write a secret and read it back."""
    store: dict[tuple[str, str], str] = {}

    def _mock_set(service: str, username: str, value: str) -> None:
        store[(service, username)] = value

    def _mock_get(service: str, username: str) -> str | None:
        return store.get((service, username))

    monkeypatch.setattr("keyring.set_password", _mock_set)
    monkeypatch.setattr("keyring.get_password", _mock_get)

    adapter = KeyringAdapter()
    await adapter.set_secret("TestService", "test_user", "s3cret")
    result = await adapter.get_secret("TestService", "test_user")
    assert result == "s3cret"


@pytest.mark.asyncio
async def test_get_missing_returns_none(monkeypatch) -> None:
    """A key that was never stored returns None."""
    monkeypatch.setattr("keyring.get_password", lambda s, u: None)
    adapter = KeyringAdapter()
    assert await adapter.get_secret("AnyService", "unknown") is None


@pytest.mark.asyncio
async def test_delete_removes_secret(monkeypatch) -> None:
    store: dict[tuple[str, str], str] = {}

    def _mock_set(service: str, username: str, value: str) -> None:
        store[(service, username)] = value

    def _mock_get(service: str, username: str) -> str | None:
        return store.get((service, username))

    def _mock_del(service: str, username: str) -> None:
        store.pop((service, username), None)

    monkeypatch.setattr("keyring.set_password", _mock_set)
    monkeypatch.setattr("keyring.get_password", _mock_get)
    monkeypatch.setattr("keyring.delete_password", _mock_del)

    adapter = KeyringAdapter()
    await adapter.set_secret("Svc", "u", "val")
    await adapter.delete_secret("Svc", "u")
    assert await adapter.get_secret("Svc", "u") is None
