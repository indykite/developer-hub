# Copyright (c) 2026 IndyKite
"""Who may do what with a track: one question to the platform per action.

The MCP servers decide nothing themselves. For the person the delegated token names, they ask the IndyKite
platform (AuthZEN) whether that person may perform an action on a track, and the answer comes from the knowledge
graph and the policies of the dataset.
"""

from __future__ import annotations

import asyncio
from typing import Protocol

import httpx

# The actions of the dataset's policies.
VERIFY = "CAN_VERIFY"
VIEW_PUBLIC_RECORD = "CAN_VIEW_PUBLIC_RECORD"
VIEW_METADATA = "CAN_VIEW_METADATA"
LISTEN = "CAN_LISTEN"
GET_EVIDENCE = "CAN_GET_EVIDENCE"
SIGN = "CAN_SIGN"
GRANT = "CAN_GRANT"


class Authorizer(Protocol):
    """Answers whether a person may perform an action on a track."""

    async def allowed(self, person: str, action: str, track: str) -> bool:
        """Return the decision for one person, action and track."""
        ...


class PlatformAuthorizer:
    """Asks the IndyKite platform, as the application, for each decision.

    Every question goes over one kept connection pool, and at most `concurrency` are in flight at a time.
    """

    def __init__(
        self,
        base_url: str,
        credential: str,
        timeout: float = 15.0,
        concurrency: int = 8,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """Keep where the platform is and the app agent credential the questions are asked with."""
        self._url = f"{base_url.rstrip('/')}/access/v1/evaluation"
        self._headers = {"Content-Type": "application/json", "X-IK-ClientKey": credential}
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)
        self._in_flight = asyncio.Semaphore(concurrency)

    async def allowed(self, person: str, action: str, track: str) -> bool:
        """Ask the platform; anything but a clear yes is a no."""
        if not person:
            return False
        body = {
            "subject": {"type": "Person", "id": person},
            "action": {"name": action},
            "resource": {"type": "Track", "id": track},
        }
        try:
            async with self._in_flight:
                response = await self._client.post(self._url, headers=self._headers, json=body)
            response.raise_for_status()
            return response.json().get("decision") is True
        except (httpx.HTTPError, ValueError):
            return False


async def decide(authorizer: Authorizer, person: str, track: str, actions: list[str]) -> dict[str, bool]:
    """Ask several actions at once for one person and track."""
    answers = await asyncio.gather(*(authorizer.allowed(person, action, track) for action in actions))
    return dict(zip(actions, answers, strict=True))
