# Copyright (c) 2026 IndyKite
"""A rig for the tests: the fleet on loopback ports, each service behind a stand-in for its Agent Gateway.

The stand-in does the three things of a gateway that the package depends on. It announces the delegated token
extension (on the agent card, or in the OAuth protected resource metadata of an MCP server). It refuses a call
that carries neither the person's token nor a delegated token. And it forwards the call with a new delegated
token whose `act` chain names one gateway more.
"""

from __future__ import annotations

import secrets
import socket
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import httpx
import jwt
import uvicorn
from indykite_delegated_token import A2A_EXTENSION_URI, DELEGATED_TOKEN_HEADER, MCP_EXTENSION_ID
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

if TYPE_CHECKING:
    from starlette.requests import Request

# Made for each run: the rig signs and verifies its own tokens, and nothing else reads them.
SIGNING_KEY = secrets.token_urlsafe(32)
PERSON_TOKEN = secrets.token_urlsafe(16)
PERSON = "auth0|person"
_HOP_BY_HOP = {
    "host",
    "content-length",
    "connection",
    "transfer-encoding",
    "authorization",
    DELEGATED_TOKEN_HEADER.lower(),
}


def free_port() -> int:
    """A loopback port that is free now."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def mint(sub: str, gateway: str, previous: dict[str, Any] | None) -> str:
    """A delegated token for `sub` whose newest actor is `gateway`."""
    act: dict[str, Any] = {"sub": gateway}
    if previous:
        act["act"] = previous
    claims = {"sub": sub, "iss": "rig", "aud": "rig-agents", "exp": int(time.time()) + 300, "act": act}
    return jwt.encode(claims, SIGNING_KEY, algorithm="HS256")


def gateway(name: str, protocol: str, base_url: str, upstream: str) -> Starlette:
    """The stand-in gateway `name` at `base_url`, in front of the A2A agent or MCP server at `upstream`."""

    async def card(_: Request) -> JSONResponse:
        """Serve the agent's card as a gateway does: its own URL, and the extension announced."""
        async with httpx.AsyncClient() as client:
            body = (await client.get(f"{upstream}/.well-known/agent-card.json")).json()
        for interface in body.get("supportedInterfaces", []):
            interface["url"] = f"{base_url}/"
        body.setdefault("capabilities", {})["extensions"] = [{"uri": A2A_EXTENSION_URI}]
        return JSONResponse(body)

    async def resource_metadata(_: Request) -> JSONResponse:
        """Announce the extension for the MCP endpoint (RFC 9728)."""
        return JSONResponse({"resource": f"{base_url}/mcp", "mcp_extensions": {MCP_EXTENSION_ID: {}}})

    async def forward(request: Request) -> Response:
        """Refuse a call without a token, otherwise forward it with a token one gateway longer."""
        delegated = request.headers.get(DELEGATED_TOKEN_HEADER)
        bearer = request.headers.get("authorization", "")
        if delegated:
            claims = jwt.decode(delegated, SIGNING_KEY, algorithms=["HS256"], audience="rig-agents")
            token = mint(claims["sub"], name, claims.get("act"))
        elif bearer == f"Bearer {PERSON_TOKEN}":
            token = mint(PERSON, name, None)
        else:
            return JSONResponse({"message": "missing bearer token"}, status_code=401)
        headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP_BY_HOP}
        headers[DELEGATED_TOKEN_HEADER] = token
        path = "/mcp" if protocol == "mcp" else "/"
        async with httpx.AsyncClient(timeout=30) as client:
            answer = await client.request(
                request.method,
                f"{upstream}{path}",
                content=await request.body(),
                headers=headers,
            )
        passed = {k: v for k, v in answer.headers.items() if k.lower() in ("content-type", "mcp-session-id")}
        return Response(answer.content, status_code=answer.status_code, headers=passed)

    methods = ["GET", "POST", "DELETE"]
    if protocol == "mcp":
        routes = [
            Route("/.well-known/oauth-protected-resource/mcp", resource_metadata),
            Route("/mcp", forward, methods=methods),
        ]
    else:
        routes = [Route("/.well-known/agent-card.json", card), Route("/", forward, methods=methods)]
    return Starlette(routes=routes)


@dataclass
class Rig:
    """The running fleet: the URL of the entry gateway, and how to stop the servers."""

    entry_url: str
    servers: list[uvicorn.Server]

    def stop(self) -> None:
        """Ask every server of the rig to exit."""
        for server in self.servers:
            server.should_exit = True


def start() -> Rig:
    """Start the partner, the tracking server, both agents and the three stand-in gateways."""
    import agent  # noqa: PLC0415 - imported after conftest put the fleet on the path
    import partner  # noqa: PLC0415
    import tracking_mcp  # noqa: PLC0415

    ports = {
        name: free_port()
        for name in ("partner", "tracking", "gw-tracking", "customs", "gw-customs", "concierge", "gw-concierge")
    }
    url = {name: f"http://127.0.0.1:{port}" for name, port in ports.items()}

    def config(agent_id: str) -> agent.Config:
        """The configuration of one agent of the rig."""
        return agent.Config(
            agent_id=agent_id,
            public_url=url[agent_id],
            tracking_mcp_url=f"{url['gw-tracking']}/mcp",
            customs_agent_url=url["gw-customs"],
            partner_url=f"{url['partner']}/rates",
            allow_http=False,  # loopback needs no exception
        )

    apps = {
        "partner": partner.app,
        "tracking": tracking_mcp.app(),
        "gw-tracking": gateway("gw-tracking", "mcp", url["gw-tracking"], url["tracking"]),
        "customs": agent.build_app(config("customs")),
        "gw-customs": gateway("gw-customs", "a2a", url["gw-customs"], url["customs"]),
        "concierge": agent.build_app(config("concierge")),
        "gw-concierge": gateway("gw-concierge", "a2a", url["gw-concierge"], url["concierge"]),
    }
    servers = []
    for name, app in apps.items():
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=ports[name], log_level="warning"))
        threading.Thread(target=server.run, daemon=True).start()
        servers.append(server)
    deadline = time.time() + 15
    while not all(server.started for server in servers):
        if time.time() > deadline:
            msg = "the rig did not start"
            raise RuntimeError(msg)
        time.sleep(0.05)
    return Rig(entry_url=url["gw-concierge"], servers=servers)
