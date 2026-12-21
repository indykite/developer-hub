# Copyright (c) 2026 IndyKite
"""A rig for the tests: the fleet on loopback ports, each service behind a stand-in for its Agent Gateway.

The stand-in does the three things of a gateway that the package depends on. It announces the delegated token
extension (on the agent card, or in the OAuth protected resource metadata of an MCP server). It refuses a call
that carries neither the person's token nor a delegated token. And it forwards the call with a new delegated
token whose `act` chain names one gateway more.
"""

from __future__ import annotations

import json
import secrets
import socket
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from indykite_delegated_token import A2A_EXTENSION_URI, DELEGATED_TOKEN_HEADER, MCP_EXTENSION_ID
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

if TYPE_CHECKING:
    from starlette.requests import Request

# Made for each run: the rig signs its own tokens as the Token Service does, and the fleet checks them with
# the public half.
SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ISSUER, AUDIENCE = "https://token-service.rig", "rig-agents"
# One bearer token per person of the demo, made for each run: the stand-in for their Auth0 access token.
SELECTION = json.loads((Path(__file__).resolve().parent.parent.parent / "tools" / "selection.json").read_text())
PEOPLE = {name: person["sub"] for name, person in SELECTION["people"].items()}
TOKENS = {name: secrets.token_urlsafe(16) for name in PEOPLE}
_SUBJECT_OF = {f"Bearer {token}": PEOPLE[name] for name, token in TOKENS.items()}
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


def mint(sub: str, actor: str, previous: dict[str, Any] | None) -> str:
    """A delegated token for `sub` whose newest actor is the gateway `actor`."""
    act: dict[str, Any] = {"sub": actor}
    if previous:
        act["act"] = previous
    claims = {"sub": sub, "iss": ISSUER, "aud": AUDIENCE, "exp": int(time.time()) + 300, "act": act}
    return jwt.encode(claims, SIGNING_KEY, algorithm="RS256")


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
            claims = jwt.decode(delegated, SIGNING_KEY.public_key(), algorithms=["RS256"], audience=AUDIENCE)
            token = mint(claims["sub"], name, claims.get("act"))
        elif bearer in _SUBJECT_OF:
            token = mint(_SUBJECT_OF[bearer], name, None)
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
    """The running fleet: the URL of the entry gateway, of the two MCP servers themselves, and how to stop it."""

    entry_url: str
    catalogue_url: str
    registry_url: str
    servers: list[uvicorn.Server]

    def stop(self) -> None:
        """Ask every server of the rig to exit."""
        for server in self.servers:
            server.should_exit = True


def start() -> Rig:
    """Start both MCP servers, both agents and the four stand-in gateways."""
    import agentkit  # noqa: PLC0415 - imported after conftest put the fleet on the path
    import catalogue_mcp  # noqa: PLC0415
    import front_desk  # noqa: PLC0415
    import hops  # noqa: PLC0415
    import registry_mcp  # noqa: PLC0415
    import verifier  # noqa: PLC0415
    from library import Library  # noqa: PLC0415
    from local_authz import LocalAuthorizer  # noqa: PLC0415
    from tokens import TokenCheck  # noqa: PLC0415

    names = (
        "catalogue",
        "gw-catalogue",
        "registry",
        "gw-registry",
        "verifier",
        "gw-verifier",
        "front-desk",
        "gw-front-desk",
    )
    ports = {name: free_port() for name in names}
    url = {name: f"http://127.0.0.1:{port}" for name, port in ports.items()}
    library = Library.from_env()
    authorizer = LocalAuthorizer.from_dataset()
    check = TokenCheck(issuer=ISSUER, audience=AUDIENCE, key=SIGNING_KEY.public_key())
    catalogue_mcp.configure(library, authorizer, secrets.token_bytes(32))
    registry_mcp.configure(library, authorizer)
    catalogue = hops.Target("catalogue", f"{url['gw-catalogue']}/mcp")
    registry = hops.Target("registry", f"{url['gw-registry']}/mcp")
    checker = verifier.Config(registry=registry, catalogue=catalogue, library=library, allow_http=False)
    desk = front_desk.Config(
        verifier=hops.Target("verifier", url["gw-verifier"]),
        catalogue=catalogue,
        registry=registry,
        allow_http=False,  # loopback needs no exception
    )
    apps = {
        "catalogue": catalogue_mcp.app(check),
        "gw-catalogue": gateway("gw-catalogue", "mcp", url["gw-catalogue"], url["catalogue"]),
        "registry": registry_mcp.app(check),
        "gw-registry": gateway("gw-registry", "mcp", url["gw-registry"], url["registry"]),
        "verifier": agentkit.build_app(verifier.verifier(checker), url["verifier"], check),
        "gw-verifier": gateway("gw-verifier", "a2a", url["gw-verifier"], url["verifier"]),
        "front-desk": agentkit.build_app(front_desk.front_desk(desk), url["front-desk"], check),
        "gw-front-desk": gateway("gw-front-desk", "a2a", url["gw-front-desk"], url["front-desk"]),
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
    return Rig(
        entry_url=url["gw-front-desk"],
        catalogue_url=url["catalogue"],
        registry_url=url["registry"],
        servers=servers,
    )
