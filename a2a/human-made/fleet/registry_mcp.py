# Copyright (c) 2026 IndyKite
"""The registry MCP server, behind an Agent Gateway: the provenance records.

A record says who signed which recording and when. Anyone may read one. Only the creator of a track may sign its
master, and the server asks the platform before it does.

The signing here is a stand-in: the registry keeps an identity key for each creator and signs with it, where a
real creator would sign with a key only they hold. Records signed while the server runs live in memory.

Environment:
    INDYKITE_BASE_URL, APP_AGENT_CREDENTIALS_TOKEN   the platform, and the credential to ask it with
    TRACKS_FILE, RECORDS_FILE, MEDIA_DIR             the data (see library.py)
    HOST, PORT              where this server listens (default 0.0.0.0:8000)
"""

from __future__ import annotations

import base64
import os
import time
from typing import TYPE_CHECKING, Any

import authz
import hops
import marks
import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from indykite_delegated_token import install
from library import Library
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import PlainTextResponse

if TYPE_CHECKING:
    from starlette.applications import Starlette
    from starlette.requests import Request

NAME = "registry"
KIND = "mcp-server"

server = MCPServer("provenance-registry")
install(server)  # the tools see the delegated token of the request they handle


class State:
    """What the tools work with; set once by `configure`."""

    library: Library
    authorizer: authz.Authorizer
    records: dict[str, dict[str, Any]]
    keys: dict[str, Ed25519PrivateKey]


def configure(library: Library, authorizer: authz.Authorizer) -> None:
    """Give the tools their data and the authorizer they ask; load the records that were signed before."""
    State.library, State.authorizer = library, authorizer
    State.records = library.records()
    State.keys = {}


def _sign(track: dict[str, Any], audio: bytes) -> dict[str, Any]:
    key = State.keys.setdefault(track["creator"], Ed25519PrivateKey.generate())
    record = {
        "id": f"rec-{track['id'].removeprefix('trk-')}-{int(time.time())}",
        "track": track["id"],
        "signer": track["creator"],
        "signer_name": track["creator_name"],
        "signed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "fingerprint": marks.fingerprint(audio),
        "status": "valid",
    }
    record["signature"] = base64.b64encode(key.sign(marks.canonical(record))).decode()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    record["public_key"] = base64.b64encode(public).decode()
    return record


@server.tool()
async def get_record(record: str) -> str:
    """Read a provenance record by the id a mark names."""
    found = State.records.get(record)
    if found is None:
        return hops.answer(NAME, KIND, {"record": None})
    if not await State.authorizer.allowed(hops.person(), authz.VIEW_PUBLIC_RECORD, found["track"]):
        return hops.refusal(NAME, KIND, authz.VIEW_PUBLIC_RECORD, found["track"])
    return hops.answer(NAME, KIND, {"record": found})


@server.tool()
async def find_record(fingerprint: str) -> str:
    """Find the record of a recording by its fingerprint, for a file whose mark is gone."""
    found = next((r for r in State.records.values() if r["fingerprint"] == fingerprint), None)
    if found is not None and not await State.authorizer.allowed(
        hops.person(),
        authz.VIEW_PUBLIC_RECORD,
        found["track"],
    ):
        return hops.refusal(NAME, KIND, authz.VIEW_PUBLIC_RECORD, found["track"])
    return hops.answer(NAME, KIND, {"record": found})


@server.tool()
async def sign_master(track: str) -> str:
    """Sign the master of a track as its creator, and register the record."""
    found = State.library.tracks().get(track)
    if found is None or not await State.authorizer.allowed(hops.person(), authz.SIGN, track):
        return hops.refusal(NAME, KIND, authz.SIGN, track)
    data = State.library.read(found["file"])
    if data is None:
        return hops.answer(NAME, KIND, {"signed": False, "reason": "the master is not in the media folder"})
    audio, _ = marks.split(data)
    existing = next((r for r in State.records.values() if r["fingerprint"] == marks.fingerprint(audio)), None)
    if existing is not None and existing["status"] == "valid":
        return hops.answer(
            NAME,
            KIND,
            {"signed": False, "reason": "this recording is already signed", "record": existing},
        )
    record = _sign(found, audio)
    State.records[record["id"]] = record
    return hops.answer(NAME, KIND, {"signed": True, "record": record})


@server.custom_route("/healthz", methods=["GET"])
async def healthz(_: Request) -> PlainTextResponse:
    """Liveness probe for the container's health check."""
    return PlainTextResponse("ok")


def app() -> Starlette:
    """Build the ASGI app. The SDK's default accepts only loopback Host headers, which would refuse the gateway."""
    return server.streamable_http_app(
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )


if __name__ == "__main__":
    configure(
        Library.from_env(),
        authz.PlatformAuthorizer(os.environ["INDYKITE_BASE_URL"], os.environ["APP_AGENT_CREDENTIALS_TOKEN"]),
    )
    uvicorn.run(
        app(),
        host=os.environ.get("HOST", "0.0.0.0"),  # nosec B104  # noqa: S104 - listens in a container
        port=int(os.environ.get("PORT", "8000")),
    )
