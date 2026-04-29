from __future__ import annotations

from abc import ABC, abstractmethod


class SecretsPort(ABC):
    """Interface for reading and writing secrets via the OS credential store."""

    @abstractmethod
    async def get_secret(self, service: str, username: str) -> str | None:
        ...

    @abstractmethod
    async def set_secret(self, service: str, username: str, value: str) -> None:
        ...

    @abstractmethod
    async def delete_secret(self, service: str, username: str) -> None:
        ...
