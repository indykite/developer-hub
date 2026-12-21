# Copyright (c) 2026 IndyKite
"""The check of the delegated token every service of the fleet makes before it reads who the request is for.

A gateway sends the delegated token of the workflow in `X-IK-Token`, signed by the Token Service. A service
believes the person the token names only after it checked the signature against the Token Service's keys, and
that the token was issued by that Token Service, for the fleet's audience, and has not expired. A request whose
token fails the check is answered 401 before any tool or agent sees it; a request without a token names nobody,
and nobody is allowed nothing.

Environment:
    TOKEN_SERVICE_JWKS_URL   where the Token Service publishes its keys
    TOKEN_SERVICE_ISSUER     the issuer its tokens name
    TOKEN_SERVICE_AUDIENCE   the audience the gateways' delegated tokens are minted for
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import jwt
from indykite_delegated_token import DELEGATED_TOKEN_HEADER

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger("fleet.tokens")

_ALGORITHMS = ("RS256", "ES256")
_HEADER = DELEGATED_TOKEN_HEADER.lower().encode()


@dataclass
class TokenCheck:
    """Checks a delegated token: signature, issuer, audience and expiry.

    The keys come from `jwks_url`, and are kept between requests; a test gives the one public `key` instead.
    """

    issuer: str
    audience: str
    jwks_url: str = ""
    key: Any = None
    _keys: jwt.PyJWKClient | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        """Refuse a check that could not check anything."""
        if not (self.issuer and self.audience and (self.jwks_url or self.key is not None)):
            msg = "TOKEN_SERVICE_JWKS_URL, TOKEN_SERVICE_ISSUER and TOKEN_SERVICE_AUDIENCE must all be set"
            raise ValueError(msg)
        if self.key is None:
            self._keys = jwt.PyJWKClient(self.jwks_url, cache_keys=True)

    @classmethod
    def from_env(cls) -> TokenCheck:
        """Read where the keys are, and the issuer and audience a token must name, from the environment."""
        return cls(
            issuer=os.environ.get("TOKEN_SERVICE_ISSUER", "").strip(),
            audience=os.environ.get("TOKEN_SERVICE_AUDIENCE", "").strip(),
            jwks_url=os.environ.get("TOKEN_SERVICE_JWKS_URL", "").strip(),
        )

    def _signing_key(self, token: str) -> object:
        """Find the key a token was signed with: the one its header names, or the only one there is."""
        try:
            return self._keys.get_signing_key_from_jwt(token).key
        except jwt.PyJWKClientError:
            published = self._keys.get_signing_keys()
            if len(published) != 1:
                raise
            return published[0].key

    def claims(self, token: str) -> dict[str, Any]:
        """Return the claims of a token that passes the check; raise `jwt.PyJWTError` otherwise."""
        key = self.key if self._keys is None else self._signing_key(token)
        return jwt.decode(
            token,
            key,
            algorithms=list(_ALGORITHMS),
            issuer=self.issuer,
            audience=self.audience,
            options={"require": ["exp", "sub"]},
        )

    async def valid(self, token: str) -> bool:
        """Say whether a token passes the check. Fetching the keys may block, so it runs off the event loop."""
        try:
            await asyncio.to_thread(self.claims, token)
        except jwt.PyJWTError as exc:
            logger.warning("refused a delegated token: %s", exc)
            return False
        return True


class TokenGuard:
    """ASGI middleware: answers 401 to a request whose delegated token does not pass the check."""

    def __init__(self, app: ASGIApp, check: TokenCheck) -> None:
        """Wrap `app` so that only checked tokens reach it."""
        self._app = app
        self._check = check

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Check the token of an HTTP request, then pass the request on or refuse it."""
        if scope["type"] == "http":
            presented = [value for name, value in scope.get("headers", []) if name.lower() == _HEADER]
            for value in presented:
                if not await self._check.valid(value.decode("latin-1")):
                    await _unauthorized(send)
                    return
        await self._app(scope, receive, send)


async def _unauthorized(send: Send) -> None:
    """Answer 401 with the reason."""
    body = json.dumps({"error": "invalid_token", "message": "the delegated token did not pass the check"}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    await send({"type": "http.response.start", "status": 401, "headers": headers})
    await send({"type": "http.response.body", "body": body})
