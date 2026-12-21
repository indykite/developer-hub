# Copyright (c) 2026 IndyKite
"""The Front Desk agent, behind an Agent Gateway: the entry point of every request.

It takes what a person asks and hands it to the service that can answer: the Verifier agent for a check, the
catalogue for a track and the list of tracks, the registry to sign a master. It decides nothing about rights:
each service asks the platform for the person the delegated token names.

A request is the data part `{"action": ..., "file": ..., "track": ...}` of the message:

    check     check a file                          -> Verifier agent
    ingest    check a file and get the evidence     -> Verifier agent
    list      list the catalogue                    -> catalogue
    open      open one track                        -> catalogue
    sign      sign the master of a track            -> registry

Environment:
    PUBLIC_URL              base URL of this agent in its card
    VERIFIER_AGENT_URL      base URL of the Verifier agent, through its gateway
    CATALOGUE_MCP_URL       MCP endpoint of the catalogue, through its gateway
    REGISTRY_MCP_URL        MCP endpoint of the registry, through its gateway
    ALLOW_HTTP              set to 1 to send the token over plain HTTP inside a private network
    HOST, PORT              where this agent listens (default 0.0.0.0:8000)
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

import agentkit
import authz
import hops
import uvicorn
from indykite_delegated_token.client import ExtensionRegistry
from tokens import TokenCheck

SERVICE = "front-desk"
ACTIONS = ("check", "ingest", "list", "open", "sign")
# What a text without a named action is taken to ask for, by the first of these words it contains.
# What the words of a request ask for, read in this order. Whole words only: "listen" is not "list". A question
# about a signature ("who signed", "is it signed") is a check; only the verb itself asks to sign.
_WORDS = tuple(
    (re.compile(pattern), action)
    for pattern, action in (
        (r"\b(ingest|evidence)\b", "ingest"),
        (r"\bwho\s+(made|signed|created)\b|\b(signed|signer|signature)\b", "check"),
        (r"\bsign\b", "sign"),
        (r"\b(check|verify|verified|verification|genuine|authentic)\b", "check"),
        (r"\b(list|catalogue|catalog)\b|\bwhich\s+tracks\b", "list"),
    )
)


@dataclass(frozen=True)
class Config:
    """The services the front desk hands work to. Targets come only from the operator."""

    verifier: hops.Target
    catalogue: hops.Target
    registry: hops.Target
    allow_http: bool

    @classmethod
    def from_env(cls) -> Config:
        """Read the configuration from the environment."""
        return cls(
            verifier=hops.Target("verifier", os.environ["VERIFIER_AGENT_URL"]),
            catalogue=hops.Target("catalogue", os.environ["CATALOGUE_MCP_URL"]),
            registry=hops.Target("registry", os.environ["REGISTRY_MCP_URL"]),
            allow_http=os.environ.get("ALLOW_HTTP") == "1",
        )


def action_of(request: dict[str, Any], text: str) -> str:
    """Read the action of a request: the one it names, otherwise what its text asks for."""
    if request.get("action") in ACTIONS:
        return str(request["action"])
    lowered = text.lower()
    for words, action in _WORDS:
        if words.search(lowered):
            return action
    return "open"


_TRACK = re.compile(r"\btrk-\d{1,8}\b")
_FILE = re.compile(r"\b[\w-]+\.mp3\b")


def target_of(request: dict[str, Any], text: str) -> tuple[str, str]:
    """Read the track and the file a request is about: the ones it names, otherwise the ones in its text.

    The file of a track is named after it, so a text that names only one of the two gives both.
    """
    lowered = text.lower()
    named_track, named_file = _TRACK.search(lowered), _FILE.search(lowered)
    track = str(request.get("track") or "") or (named_track.group() if named_track else "")
    file = str(request.get("file") or "") or (named_file.group() if named_file else "")
    if not file and track:
        file = f"{track}.mp3"
    if not track and _TRACK.fullmatch(file.removesuffix(".mp3")):
        track = file.removesuffix(".mp3")
    return track, file


def _refused(call: dict[str, Any], what: str) -> str:
    """Say why a call did not go through: a no, or a service that could not be reached."""
    if call.get("status") == hops.FORBIDDEN:
        return f"You are not allowed to {what}."
    return f"The {call['target']} could not be reached ({call.get('status') or 'no answer'})."


def front_desk(config: Config) -> agentkit.Agent:
    """Build the Front Desk agent for a configuration."""
    registry = ExtensionRegistry(allow_http=config.allow_http)

    async def handle(request: dict[str, Any], text: str) -> agentkit.Handled:
        """Hand the request to the service that can answer it, and say what came back."""
        action = action_of(request, text)
        track, file = target_of(request, text)
        if action in ("check", "ingest"):
            asked = {"action": action, "file": file}
            call = await hops.ask_agent(config.verifier, f"{action} {file}", asked, allow_http=config.allow_http)
            what = "have this file verified at ingest" if action == "ingest" else "check this file"
        elif action == "list":
            call = await hops.call_mcp_tool(config.catalogue, "list_tracks", {}, registry=registry)
            what = "list the catalogue"
        elif action == "sign":
            call = await hops.call_mcp_tool(config.registry, "sign_master", {"track": track}, registry=registry)
            what = "sign this master"
        else:
            call = await hops.call_mcp_tool(config.catalogue, "get_track", {"track": track}, registry=registry)
            what = "open this track"
        result = {"action": action, "ok": call["ok"], **(call.get("result") or {})}
        if not call["ok"]:
            return _refused(call, what), result, [call]
        return _sentence(action, result), result, [call]

    return agentkit.Agent(
        service=SERVICE,
        name="Front Desk",
        description="The entry point: hands a question about a music file to the service that can answer it.",
        skills=(
            agentkit.Skill(
                "check-file",
                "Check a file",
                "Say whether a music file carries a valid proof of origin.",
                actions=(authz.VERIFY, authz.VIEW_PUBLIC_RECORD),
                examples=("Is this file a verified recording?", "Who signed the track trk-42377?"),
            ),
            agentkit.Skill(
                "open-track",
                "Open a track",
                "Show a track's metadata and play it, as far as allowed.",
                actions=(authz.VIEW_PUBLIC_RECORD, authz.VIEW_METADATA, authz.LISTEN),
                examples=("Show me the metadata of the track trk-42377.", "Can I listen to the track trk-42377?"),
            ),
            agentkit.Skill(
                "verify-at-ingest",
                "Verify at ingest",
                "Check a file and hand over the evidence pack.",
                actions=(authz.VERIFY, authz.GET_EVIDENCE),
                examples=("Can I get the evidence for the track trk-42377?",),
            ),
            agentkit.Skill(
                "sign-master",
                "Sign a master",
                "Sign the master of a track as its creator.",
                actions=(authz.SIGN, authz.GRANT),
                examples=("Can I sign the track trk-54033?",),
            ),
        ),
        handle=handle,
    )


def _sentence(action: str, result: dict[str, Any]) -> str:
    """Say in one sentence what came back."""
    if action in ("check", "ingest"):
        if not result.get("known"):
            return "There is no such file to check."
        record = result.get("record")
        said = f"{result.get('headline', 'Checked')}."
        if record:
            said += f" Signed by {record['signer_name']} on {record['signed_at'][:10]}."
        if action == "ingest":
            said += " Evidence pack attached." if result.get("evidence") else " The evidence pack was not released."
        return said
    if action == "list":
        return f"{len(result.get('tracks', []))} tracks in the catalogue."
    if action == "sign":
        return (
            "The master is signed and registered." if result.get("signed") else f"Not signed: {result.get('reason')}."
        )
    track = result.get("track") or {}
    shown = "with its full metadata" if result.get("private") else "with its public metadata only"
    return f"{track.get('title', 'The track')} by {track.get('artist', 'unknown')}, {shown}."


if __name__ == "__main__":
    uvicorn.run(
        agentkit.build_app(
            front_desk(Config.from_env()),
            os.environ.get("PUBLIC_URL", "http://localhost:8000"),
            TokenCheck.from_env(),
        ),
        host=os.environ.get("HOST", "0.0.0.0"),  # nosec B104  # noqa: S104 - listens in a container
        port=int(os.environ.get("PORT", "8000")),
    )
