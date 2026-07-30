from __future__ import annotations

import asyncio

import keyring

from universalcode.ports.secrets_port import SecretsPort


class KeyringAdapter(SecretsPort):
    """Secrets adapter backed by Windows Credential Manager via keyring."""

    async def get_secret(self, service: str, username: str) -> str | None:
        return await asyncio.to_thread(keyring.get_password, service, username)

    async def set_secret(self, service: str, username: str, value: str) -> None:
        await asyncio.to_thread(keyring.set_password, service, username, value)

    async def delete_secret(self, service: str, username: str) -> None:
        await asyncio.to_thread(keyring.delete_password, service, username)
