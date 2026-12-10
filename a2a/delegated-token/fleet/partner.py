# Copyright (c) 2026 IndyKite
"""A partner rates service that is NOT behind an Agent Gateway and announces nothing.

It stands for any third party an agent may call: a rates API, a search engine, a model provider. It must never
receive the delegated token. The service answers a rate and reports whether `X-IK-Token` arrived with the request,
described by its claims, so the console can show a token that leaked.

Environment:
    HOST, PORT              where this service listens (default 0.0.0.0:8000)
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import hops
import uvicorn
from indykite_delegated_token import DELEGATED_TOKEN_HEADER
from starlette.applications import Starlette
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route

if TYPE_CHECKING:
    from starlette.requests import Request


async def rates(request: Request) -> JSONResponse:
    """Answer the rate, and what arrived in X-IK-Token."""
    trace = {
        "service": "partner-rates",
        "kind": "partner",
        "received": hops.token_view(request.headers.get(DELEGATED_TOKEN_HEADER)),
        "calls": [],
    }
    return JSONResponse({"reply": "1 EUR is 1.47 CAD at the partner's rate.", "trace": trace})


async def healthz(_: Request) -> PlainTextResponse:
    """Liveness probe for the container's health check."""
    return PlainTextResponse("ok")


app = Starlette(routes=[Route("/rates", rates), Route("/healthz", healthz)])

if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.environ.get("HOST", "0.0.0.0"),  # nosec B104  # noqa: S104 - listens in a container
        port=int(os.environ.get("PORT", "8000")),
    )
