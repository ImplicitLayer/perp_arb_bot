from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import aiohttp

from models import Quote


class VenueError(RuntimeError):
    pass


class Venue(ABC):
    """A perpetuals venue. Only public data is used: no API keys are needed."""

    name: str = ""

    def __init__(self, base_url: str, timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    def _client(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        return self._session

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            async with self._client().get(self.base_url + path, params=params) as resp:
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise VenueError(f"{self.name}: network error: {exc}") from exc

    async def _post(self, path: str, body: dict[str, Any]) -> Any:
        try:
            async with self._client().post(self.base_url + path, json=body) as resp:
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise VenueError(f"{self.name}: network error: {exc}") from exc

    @abstractmethod
    async def get_quotes(self) -> list[Quote]:
        """All USDT perpetuals of the venue, normalized, in as few requests as possible."""
