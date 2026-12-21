# Copyright (c) 2026 IndyKite
"""The catalogue MCP server, behind an Agent Gateway: the metadata and the audio of every track.

What a person gets depends on what the platform allows them. The public metadata and a ticket to listen are for
everyone. The private metadata and the evidence pack are for the creator of the track and for the people of a
distributor the creator licensed it to. The server asks the platform for every decision.

Environment:
    INDYKITE_BASE_URL, APP_AGENT_CREDENTIALS_TOKEN   the platform, and the credential to ask it with
    TRACKS_QUERY_ID, TRACK_PRIVATE_QUERY_ID, LICENCES_QUERY_ID
                            the knowledge queries the metadata is read with (see catalogue_source.py)
    STREAM_TICKET_KEY       the key that signs the tickets to listen to a track
    TRACKS_FILE, RECORDS_FILE, MEDIA_DIR             the data (see library.py)
    HOST, PORT              where this server listens (default 0.0.0.0:8000)
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import time
from typing import TYPE_CHECKING, Any

import authz
import hops
import marks
import uvicorn
from catalogue_source import PRIVATE, PUBLIC, Catalogue
from indykite_delegated_token import install
from library import Library
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import PlainTextResponse, Response
from tokens import TokenCheck, TokenGuard

if TYPE_CHECKING:
    from starlette.requests import Request

NAME = "catalogue"
KIND = "mcp-server"
TICKET_SECONDS = 120
_PUBLIC = ("id", *PUBLIC)
PRIVATE_NAMES = (*PRIVATE, "licensed_to")

server = MCPServer("music-catalogue")
install(server)  # the tools see the delegated token of the request they handle


class State:
    """What the tools work with; set once by `configure`."""

    library: Library
    catalogue: Catalogue
    authorizer: authz.Authorizer
    ticket_key: bytes


def configure(
    library: Library,
    authorizer: authz.Authorizer,
    ticket_key: bytes,
    catalogue: Catalogue | None = None,
) -> None:
    """Give the tools their data, the authorizer they ask, and the key the tickets are signed with.

    Without a catalogue the metadata is read from the file of the library.
    """
    if not ticket_key:
        # The ticket is the only permission on /stream: a key anyone can guess would open every file.
        msg = "STREAM_TICKET_KEY must not be empty"
        raise ValueError(msg)
    State.library, State.authorizer, State.ticket_key = library, authorizer, ticket_key
    State.catalogue = catalogue or Catalogue(library=library)


def ticket(file: str, now: float | None = None) -> str:
    """Sign a short-lived ticket to listen to one file."""
    body = json.dumps({"file": file, "exp": int((now or time.time()) + TICKET_SECONDS)}).encode()
    signature = hmac.new(State.ticket_key, body, hashlib.sha256).digest()
    return f"{base64.urlsafe_b64encode(body).decode()}.{base64.urlsafe_b64encode(signature).decode()}"


def redeem(presented: str, now: float | None = None) -> str | None:
    """Return the file a ticket is for, or None when it is forged or expired."""
    try:
        body_part, signature_part = presented.split(".")
        body = base64.urlsafe_b64decode(body_part)
        signature = base64.urlsafe_b64decode(signature_part)
    except ValueError:
        return None
    if not hmac.compare_digest(signature, hmac.new(State.ticket_key, body, hashlib.sha256).digest()):
        return None
    told = json.loads(body)
    return told["file"] if told["exp"] > (now or time.time()) else None


def public(track: dict[str, Any]) -> dict[str, Any]:
    """Return the metadata of a track that everyone may read."""
    return {key: track[key] for key in _PUBLIC} | {"creator_name": track["creator_name"]}


@server.tool()
async def list_tracks() -> str:
    """List the catalogue, with what the person may do with each track."""
    person = hops.person()
    tracks, source = await State.catalogue.tracks()
    # Every track is asked about at once; the authorizer bounds how many questions are in flight.
    asked = [authz.VIEW_METADATA, authz.LISTEN, authz.SIGN]
    decisions = await asyncio.gather(*(authz.decide(State.authorizer, person, t["id"], asked) for t in tracks.values()))
    listed = [
        {**public(track), "file": track["file"], "can": can}
        for track, can in zip(tracks.values(), decisions, strict=True)
    ]
    return hops.answer(NAME, KIND, {"tracks": listed, "source": source})


@server.tool()
async def get_track(track: str) -> str:
    """Open one track: its public metadata, a ticket to listen, and the private metadata when the person may have it."""
    tracks, source = await State.catalogue.tracks()
    found = tracks.get(track)
    person = hops.person()
    if found is None or not await State.authorizer.allowed(person, authz.VIEW_PUBLIC_RECORD, track):
        return hops.refusal(NAME, KIND, authz.VIEW_PUBLIC_RECORD, track)
    can = await authz.decide(State.authorizer, person, track, [authz.VIEW_METADATA, authz.LISTEN, authz.GET_EVIDENCE])
    # The private metadata is read only for a person the platform allowed: nothing is fetched to be thrown away.
    private, private_source = await State.catalogue.private(track) if can[authz.VIEW_METADATA] else (None, None)
    result = {
        "track": public(found),
        "file": found["file"],
        "can": can,
        "private": private,
        # The names of what was held back, so a reader can see there is more than they were given.
        "withheld": [] if private else sorted(PRIVATE_NAMES),
        "ticket": ticket(found["file"]) if can[authz.LISTEN] else None,
        "source": source,
        # The private metadata is read on its own, so it says on its own where it came from.
        "private_source": private_source,
    }
    return hops.answer(NAME, KIND, result)


@server.tool()
async def get_evidence(file: str) -> str:
    """Hand over the evidence pack of a file at ingest: the full metadata and the facts of the file itself."""
    tracks, source = await State.catalogue.tracks()
    found = next((t for t in tracks.values() if t["file"] == file), None)
    data = State.library.read(file)
    if found is None or data is None:
        return hops.answer(NAME, KIND, {"known": False, "file": file})
    if not await State.authorizer.allowed(hops.person(), authz.GET_EVIDENCE, found["id"]):
        return hops.refusal(NAME, KIND, authz.GET_EVIDENCE, found["id"])
    audio, mark_id = marks.split(data)
    private, private_source = await State.catalogue.private(found["id"])
    result = {
        "known": True,
        "track": public(found),
        "private": private,
        "file": {"name": file, "bytes": len(data), "fingerprint": marks.fingerprint(audio), "mark": mark_id},
        "source": source,
        "private_source": private_source,
    }
    return hops.answer(NAME, KIND, result)


@server.custom_route("/stream/{presented}", methods=["GET"])
async def stream(request: Request) -> Response:
    """Serve the audio a ticket is for. The ticket is the permission: it was given after the platform said yes."""
    file = redeem(request.path_params["presented"])
    data = State.library.read(file) if file else None
    if data is None:
        return PlainTextResponse("the ticket is not valid", status_code=403)
    return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@server.custom_route("/healthz", methods=["GET"])
async def healthz(_: Request) -> PlainTextResponse:
    """Liveness probe for the container's health check."""
    return PlainTextResponse("ok")


def app(check: TokenCheck) -> TokenGuard:
    """Build the ASGI app, behind the check of the delegated token.

    The SDK's default accepts only loopback Host headers, which would refuse the gateway.
    """
    served = server.streamable_http_app(
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return TokenGuard(served, check)


if __name__ == "__main__":
    shipped = Library.from_env()
    configure(
        shipped,
        authz.PlatformAuthorizer(os.environ["INDYKITE_BASE_URL"], os.environ["APP_AGENT_CREDENTIALS_TOKEN"]),
        os.environ.get("STREAM_TICKET_KEY", "").strip().encode(),
        Catalogue.from_env(shipped),
    )
    uvicorn.run(
        app(TokenCheck.from_env()),
        host=os.environ.get("HOST", "0.0.0.0"),  # nosec B104  # noqa: S104 - listens in a container
        port=int(os.environ.get("PORT", "8000")),
    )
