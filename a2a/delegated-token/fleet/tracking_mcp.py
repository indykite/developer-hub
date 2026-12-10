# Copyright (c) 2026 IndyKite
"""The tracking MCP server of the freight desk, behind an Agent Gateway: the last hop of every workflow.

`install(server)` of `indykite-delegated-token` makes the delegated token of each request available to the tools.
Each tool answers with the shipment's data and with the token it received, described by its claims: the person
the workflow runs for, and every gateway the request went through.

Environment:
    ALLOWED_HOSTS           comma-separated Host headers the server accepts; by default every Host, as behind
                            the gateway, which reaches the server by a name of its own
    HOST, PORT              where this server listens (default 0.0.0.0:8000)
"""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING

import hops
import uvicorn
from indykite_delegated_token import install
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import PlainTextResponse

if TYPE_CHECKING:
    from starlette.applications import Starlette
    from starlette.requests import Request

ALLOWED_HOSTS = [host.strip() for host in os.environ.get("ALLOWED_HOSTS", "").split(",") if host.strip()]

SHIPMENTS = {
    "KX-1042": {"route": "Rotterdam to Montreal", "status": "at sea", "eta": "in 4 days", "customs": "pre-cleared"},
    "KX-2210": {
        "route": "Hamburg to Toronto",
        "status": "at the port of Halifax",
        "eta": "in 2 days",
        "customs": "held: commercial invoice missing",
    },
    "KX-3307": {"route": "Antwerp to Vancouver", "status": "delivered", "eta": "delivered", "customs": "released"},
}

server = MCPServer("freight-tracking")
install(server)  # the tools see the delegated token of the request they handle


def _answer(reply: str) -> str:
    return json.dumps({"reply": reply, "trace": hops.hop("tracking", "mcp-server")})


@server.tool()
async def shipment_status(shipment: str) -> str:
    """Tell where a shipment is and when it arrives."""
    record = SHIPMENTS.get(shipment.upper())
    if record is None:
        return _answer(f"No shipment {shipment} is known.")
    return _answer(f"Shipment {shipment.upper()}, {record['route']}: {record['status']}, arrival {record['eta']}.")


@server.tool()
async def customs_status(shipment: str) -> str:
    """Tell the customs status of a shipment."""
    record = SHIPMENTS.get(shipment.upper())
    if record is None:
        return _answer(f"No shipment {shipment} is known.")
    return _answer(f"Customs status of {shipment.upper()}: {record['customs']}.")


@server.custom_route("/healthz", methods=["GET"])
async def healthz(_: Request) -> PlainTextResponse:
    """Liveness probe for the container's health check."""
    return PlainTextResponse("ok")


def app() -> Starlette:
    """Build the ASGI app. The SDK's default accepts only loopback Host headers, which would refuse the gateway."""
    return server.streamable_http_app(
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=bool(ALLOWED_HOSTS),
            allowed_hosts=ALLOWED_HOSTS,
        ),
    )


if __name__ == "__main__":
    uvicorn.run(
        app(),
        host=os.environ.get("HOST", "0.0.0.0"),  # nosec B104  # noqa: S104 - listens in a container
        port=int(os.environ.get("PORT", "8000")),
    )
