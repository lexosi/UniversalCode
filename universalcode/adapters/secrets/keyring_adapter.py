from __future__ import annotations

import keyring
from universalcode.ports.secrets_port import SecretsPort


class KeyringAdapter(SecretsPort):
    """Secrets adapter backed by Windows Credential Manager via keyring."""

    # Keyring service name used across the application
    SERVICE_NAME = "UniversalCode"

    async def get_secret(self, service: str, username: str) -> str | None:
        return keyring.get_password(service, username)

    async def set_secret(self, service: str, username: str, value: str) -> None:
        keyring.set_password(service, username, value)

    async def delete_secret(self, service: str, username: str) -> None:
        keyring.delete_password(service, username)
