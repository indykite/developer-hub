# Copyright (c) 2026 IndyKite
"""The Verifier agent, behind an Agent Gateway: checks a file against the registry.

It reads the file, separates the mark from the audio, and asks the registry for the record the mark names. A
file without a mark is looked up by its fingerprint. The answer is one of four outcomes, with the evidence: the
record, whether the signature checks out, whether the audio still matches. At ingest it also asks the catalogue
for the evidence pack, which the catalogue gives only to those the track was licensed to.

It hands over evidence, never a verdict: a valid record says who signed which recording and when, not who owns
it or who may release it.

Environment:
    PUBLIC_URL              base URL of this agent in its card
    REGISTRY_MCP_URL        MCP endpoint of the registry, through its gateway
    CATALOGUE_MCP_URL       MCP endpoint of the catalogue, through its gateway
    MEDIA_DIR               where the audio files are (see library.py)
    ALLOW_HTTP              set to 1 to send the token over plain HTTP inside a private network
    HOST, PORT              where this agent listens (default 0.0.0.0:8000)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import agentkit
import authz
import hops
import marks
import uvicorn
from indykite_delegated_token.client import ExtensionRegistry
from library import Library
from tokens import TokenCheck

SERVICE = "verifier"
_PUBLIC_RECORD = ("id", "track", "signer_name", "signed_at", "status")


@dataclass(frozen=True)
class Config:
    """Where the registry and the catalogue are, and where the files are."""

    registry: hops.Target
    catalogue: hops.Target
    library: Library
    allow_http: bool

    @classmethod
    def from_env(cls) -> Config:
        """Read the configuration from the environment."""
        return cls(
            registry=hops.Target("registry", os.environ["REGISTRY_MCP_URL"]),
            catalogue=hops.Target("catalogue", os.environ["CATALOGUE_MCP_URL"]),
            library=Library.from_env(),
            allow_http=os.environ.get("ALLOW_HTTP") == "1",
        )


def verifier(config: Config) -> agentkit.Agent:
    """Build the Verifier agent for a configuration."""
    registry = ExtensionRegistry(allow_http=config.allow_http)

    async def handle(request: dict[str, Any], _: str) -> agentkit.Handled:
        """Check one file: read its mark, ask the registry for the record, and compare."""
        file = str(request.get("file") or "")
        data = config.library.read(file)
        if data is None:
            return f"There is no file {file or '(none named)'} to check.", {"file": file, "known": False}, []
        audio, mark_id = marks.split(data)
        fingerprint = marks.fingerprint(audio)
        if mark_id:
            lookup = await hops.call_mcp_tool(config.registry, "get_record", {"record": mark_id}, registry=registry)
        else:
            arguments = {"fingerprint": fingerprint}
            lookup = await hops.call_mcp_tool(config.registry, "find_record", arguments, registry=registry)
        calls = [lookup]
        by_mark = bool(mark_id and (lookup.get("result") or {}).get("record"))
        if mark_id and lookup["ok"] and not by_mark:
            # The mark names a record the registry does not have: the audio may still be a registered recording.
            arguments = {"fingerprint": fingerprint}
            lookup = await hops.call_mcp_tool(config.registry, "find_record", arguments, registry=registry)
            calls.append(lookup)
        if not lookup["ok"]:
            return "The registry could not be asked.", {"file": file, "known": True, "outcome": None}, calls
        record = (lookup.get("result") or {}).get("record")
        found = marks.outcome(audio, record)
        result: dict[str, Any] = {
            "file": file,
            "known": True,
            "outcome": found,
            "headline": marks.HEADLINES[found],
            "mark": mark_id,
            "found_by": "mark" if by_mark else ("fingerprint" if record else None),
            "fingerprint": fingerprint,
            "signature_valid": marks.signature_valid(record) if record else None,
            "audio_matches": fingerprint == record["fingerprint"] if record else None,
            "record": {key: record[key] for key in _PUBLIC_RECORD} if record else None,
        }
        reply = f"{marks.HEADLINES[found]}."
        if record:
            reply += f" Signed by {record['signer_name']} on {record['signed_at'][:10]}."
        if request.get("action") == "ingest":
            evidence = await hops.call_mcp_tool(config.catalogue, "get_evidence", {"file": file}, registry=registry)
            calls.append(evidence)
            result["evidence"] = evidence.get("result") if evidence["ok"] else None
            result["evidence_refused"] = evidence.get("status") == hops.FORBIDDEN
            reply += " Evidence pack attached." if evidence["ok"] else " The evidence pack was not released to you."
        return reply, result, calls

    return agentkit.Agent(
        service=SERVICE,
        name="Verifier",
        description="Checks a music file against the provenance registry and hands over the evidence.",
        skills=(
            agentkit.Skill(
                "check-file",
                "Check a file",
                "Say what a check of a music file finds, with the evidence.",
                actions=(authz.VERIFY, authz.VIEW_PUBLIC_RECORD),
            ),
            agentkit.Skill(
                "verify-at-ingest",
                "Verify at ingest",
                "Check a file and attach the evidence pack.",
                actions=(authz.VERIFY, authz.GET_EVIDENCE),
            ),
        ),
        handle=handle,
    )


if __name__ == "__main__":
    uvicorn.run(
        agentkit.build_app(
            verifier(Config.from_env()),
            os.environ.get("PUBLIC_URL", "http://localhost:8000"),
            TokenCheck.from_env(),
        ),
        host=os.environ.get("HOST", "0.0.0.0"),  # nosec B104  # noqa: S104 - listens in a container
        port=int(os.environ.get("PORT", "8000")),
    )
