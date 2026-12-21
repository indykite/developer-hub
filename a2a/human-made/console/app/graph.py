# Copyright (c) 2026 IndyKite
"""The people, the tracks and what links them, read from the knowledge graph.

The console draws who made which track, who signed which record, which distributor was granted what, and which
gateways each workflow reaches. It reads all of it with seven knowledge queries of the human-made dataset, as the
application (the app agent credential, no person's token), and keeps the answer for a few seconds.

Without the query ids, or when the platform does not answer, the reader falls back to the file shipped with the
console, which the dataset builder writes from the same data, and says so.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger("console.graph")

LIVE = "graph"
FILE = "file"
_ERROR_CHARS = 200
Rows = list[dict[str, Any]]


def _nodes(rows: Rows) -> list[dict[str, Any]]:
    """Return the nodes of each row of a query's answer."""
    return [row.get("nodes") or {} for row in rows]


def _leaf_paths(paths: list[list[str]]) -> list[list[str]]:
    """Keep the paths that are not the beginning of a longer one: each ends at a service that calls no other."""
    return [p for p in paths if not any(len(q) > len(p) and q[: len(p)] == p for q in paths)]


def _workflows(triggers: Rows, paths: Rows, services: dict[str, str]) -> list[dict[str, Any]]:
    """Build each workflow from the rows: its name, who may trigger it and the paths through its services."""
    names: dict[str, str] = {}
    who: dict[str, list[str]] = {}
    for nodes in _nodes(triggers):
        workflow = str(nodes.get("wf.external_id") or "")
        if workflow and nodes.get("p.external_id"):
            who.setdefault(workflow, []).append(str(nodes["p.external_id"]))
            names[workflow] = str(nodes.get("wf.property.name") or workflow)
    found: dict[str, list[list[str]]] = {}
    for row in paths:
        values = row.get("aggregate_values") or {}
        if values.get("workflow") and isinstance(values.get("agent_list"), list):
            path = [services.get(str(agent), str(agent)) for agent in values["agent_list"]]
            found.setdefault(str(values["workflow"]), []).append(path)
    return [
        {"id": wf, "name": names.get(wf, wf), "paths": sorted(_leaf_paths(all_paths)), "who": sorted(who.get(wf, []))}
        for wf, all_paths in sorted(found.items())
    ]


def _distributors(employment: Rows, licences: Rows) -> tuple[dict[str, str], dict[str, str], dict[str, list[str]]]:
    """Read who works for which distributor, the distributors' names, and which of them each track is licensed to."""
    employer: dict[str, str] = {}
    names: dict[str, str] = {}
    licensed: dict[str, list[str]] = {}
    for nodes in _nodes(employment):
        distributor = str(nodes.get("d.external_id") or "")
        if distributor:
            names[distributor] = str(nodes.get("d.property.name") or distributor)
        if nodes.get("p.external_id"):
            employer[str(nodes["p.external_id"])] = distributor
    for nodes in _nodes(licences):
        distributor, track = str(nodes.get("d.external_id") or ""), str(nodes.get("t.external_id") or "")
        if distributor and track:
            names[distributor] = str(nodes.get("d.property.name") or distributor)
            licensed.setdefault(track, []).append(distributor)
    return employer, names, licensed


def _records(rows: Rows) -> list[dict[str, Any]]:
    """Build the provenance records: which track, who signed, when, and the status."""
    return [
        {
            "id": str(n["r.external_id"]),
            "track": str(n.get("t.external_id") or ""),
            "signer": str(n.get("p.external_id") or ""),
            "signed_at": str(n.get("r.property.signed_at") or ""),
            "status": str(n.get("st.external_id") or ""),
        }
        for n in _nodes(rows)
        if n.get("r.external_id")
    ]


def _tracks(rows: Rows, licensed: dict[str, list[str]], record_of: dict[str, str]) -> list[dict[str, Any]]:
    """Build the tracks: what they are, who created them, who they are licensed to and their record."""
    return [
        {
            "id": str(n["t.external_id"]),
            "title": str(n.get("t.property.title") or n["t.external_id"]),
            "artist": str(n.get("t.property.artist") or ""),
            "genre": str(n.get("t.property.genre") or ""),
            "creator": str(n.get("p.external_id") or ""),
            "licensed_to": sorted(licensed.get(str(n["t.external_id"]), [])),
            "record": record_of.get(str(n["t.external_id"])),
        }
        for n in _nodes(rows)
        if n.get("t.external_id")
    ]


def _kind(sub: str, creators: set[str], employer: dict[str, str]) -> str:
    """Say what a person is in the demo: a creator, someone of a distributor, or a listener."""
    if sub in creators:
        return "creator"
    return "distributor" if sub in employer else "listener"


def _people(rows: Rows, creators: set[str], employer: dict[str, str]) -> list[dict[str, Any]]:
    """Build the people, each with their kind and the distributor they work for."""
    return [
        {
            "sub": str(n["p.external_id"]),
            "name": str(n.get("p.property.name") or n["p.external_id"]),
            "email": str(n.get("p.property.email") or ""),
            "role": str(n.get("p.property.title") or ""),
            "kind": _kind(str(n["p.external_id"]), creators, employer),
            "distributor": employer.get(str(n["p.external_id"])),
        }
        for n in _nodes(rows)
        if n.get("p.external_id")
    ]


def assemble(rows: dict[str, Rows], services: dict[str, str]) -> dict[str, Any]:
    """Build the graph the console draws from the rows of the seven queries.

    `services` maps the external id of an Agent node to the service behind that gateway.
    """
    employer, distributors, licensed = _distributors(rows["employment"], rows["licences"])
    records = _records(rows["records"])
    tracks = _tracks(rows["creations"], licensed, {record["track"]: record["id"] for record in records})
    people = _people(rows["people"], {track["creator"] for track in tracks}, employer)
    order = {"creator": 0, "distributor": 1, "listener": 2}
    return {
        "people": sorted(people, key=lambda p: (order[p["kind"]], p["name"])),
        "distributors": [{"id": key, "name": name} for key, name in sorted(distributors.items())],
        "tracks": sorted(tracks, key=lambda t: t["id"]),
        "records": sorted(records, key=lambda r: r["id"]),
        "workflows": _workflows(rows["triggers"], rows["paths"], services),
    }


@dataclass
class GraphReader:
    """Reads the graph the console draws, from the platform when it can and from the shipped file otherwise."""

    client: httpx.AsyncClient
    base_url: str
    credential: str
    query_ids: dict[str, str]
    services: dict[str, str]
    fallback_file: Path
    ttl_seconds: float = 15.0
    # How long a failed read is answered from the file before the platform is asked again.
    failure_ttl_seconds: float = 5.0
    _kept: dict[str, Any] | None = field(default=None, repr=False)
    _kept_at: float = field(default=0.0, repr=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    @property
    def configured(self) -> bool:
        """Whether the platform, the credential and every query id are set."""
        return bool(self.base_url and self.credential and all(self.query_ids.values()))

    def _from_file(self, reason: str) -> dict[str, Any]:
        """Return the graph shipped with the demo, with the reason the live one was not read."""
        shipped = json.loads(self.fallback_file.read_text(encoding="utf-8"))
        return {**shipped, "source": FILE, "reason": reason}

    async def _execute(self, query_id: str) -> Rows:
        """Run one knowledge query as the application and return its rows."""
        response = await self.client.post(
            f"{self.base_url.rstrip('/')}/contx-iq/v1/execute",
            headers={"Content-Type": "application/json", "X-IK-ClientKey": self.credential},
            json={"id": query_id, "input_params": {}},
            timeout=20.0,
        )
        response.raise_for_status()
        data = (response.json() or {}).get("data")
        return data if isinstance(data, list) else []

    async def _from_graph(self) -> dict[str, Any]:
        """Run every query at once and assemble the graph from their rows."""
        names = list(self.query_ids)
        answers = await asyncio.gather(*(self._execute(self.query_ids[name]) for name in names))
        return {**assemble(dict(zip(names, answers, strict=True)), self.services), "source": LIVE, "reason": ""}

    async def read(self) -> dict[str, Any]:
        """Return the graph, with where it came from."""
        if not self.configured:
            return self._from_file("the console has no query ids for the graph (PEOPLE_QUERY_ID and the six others)")
        async with self._lock:
            if self._kept is not None:
                ttl = self.ttl_seconds if self._kept["source"] == LIVE else self.failure_ttl_seconds
                if time.monotonic() - self._kept_at < ttl:
                    return self._kept
            try:
                answer = await self._from_graph()
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("reading the graph failed: %s", exc)
                answer = self._from_file(f"the platform did not answer: {type(exc).__name__}: {exc}"[:_ERROR_CHARS])
            else:
                if not answer["people"]:
                    answer = self._from_file("the graph answered no Person: is the dataset provisioned?")
            self._kept, self._kept_at = answer, time.monotonic()
            return answer
