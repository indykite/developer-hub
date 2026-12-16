# Copyright (c) 2026 IndyKite
"""The people and the workflows, read from the knowledge graph.

The console draws who can ask, which workflows each person can trigger and the gateways each workflow
invokes. It reads them with three knowledge queries of the delegated-token dataset, as the application
(the app agent credential, no person's token):

    get-people           every Person node
    get-trigger-edges    every Person -CAN_TRIGGER-> Workflow edge
    get-workflow-paths   every INVOKES path from a Workflow, as the list of the Agent nodes on it

An Agent node is a gateway, known by the subject of its own token; the console shows it as the service
behind that gateway. The answer is kept for a few seconds, so a page does not ask the platform on every
click and a change in the graph still shows quickly. A failure is kept for a shorter time.

Without the three query ids, or when the platform does not answer, the reader falls back to the file
shipped with the console, which mirrors the dataset, and says so.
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


def _title(names: list[str]) -> str:
    """Say in a few words what a person may use, from the names of their workflows."""
    if not names:
        return "nothing"
    return " and ".join(name[0].lower() + name[1:] for name in names)


def _triggers(edge_rows: list[dict[str, Any]]) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Read the CAN_TRIGGER rows: the workflows of each person, and the name of each workflow."""
    triggers: dict[str, list[str]] = {}
    names: dict[str, str] = {}
    for row in edge_rows:
        nodes = row.get("nodes") or {}
        person, workflow = nodes.get("p.external_id"), nodes.get("wf.external_id")
        if not person or not workflow:
            continue
        triggers.setdefault(str(person), []).append(str(workflow))
        if nodes.get("wf.property.name"):
            names[str(workflow)] = str(nodes["wf.property.name"])
    return triggers, names


def _paths(path_rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Read the INVOKES rows: one row per workflow and path length, the longest list being the whole path."""
    paths: dict[str, list[str]] = {}
    for row in path_rows:
        values = row.get("aggregate_values") or {}
        workflow, agents = values.get("workflow"), values.get("agent_list")
        if not workflow or not isinstance(agents, list):
            continue
        if len(agents) > len(paths.get(str(workflow), [])):
            paths[str(workflow)] = [str(agent) for agent in agents]
    return paths


def _person(nodes: dict[str, Any], workflows: list[str], names: dict[str, str]) -> dict[str, Any]:
    """Describe one Person row with the workflows they can trigger."""
    sub = str(nodes["p.external_id"])
    return {
        "sub": sub,
        "name": str(nodes.get("p.property.name") or sub),
        "email": str(nodes.get("p.property.email") or ""),
        "role": str(nodes.get("p.property.title") or ""),
        "workflows": workflows,
        "may": _title([names.get(w, w) for w in workflows]),
    }


def assemble(
    people_rows: list[dict[str, Any]],
    edge_rows: list[dict[str, Any]],
    path_rows: list[dict[str, Any]],
    services: dict[str, str],
) -> dict[str, Any]:
    """Build the people and the workflows from the rows of the three queries.

    `services` maps the external id of an Agent node to the service behind that gateway. An Agent the
    console does not know keeps its external id, so a path is never silently shortened.
    """
    triggers, names = _triggers(edge_rows)
    paths = _paths(path_rows)
    workflows = [
        {"id": workflow, "name": names.get(workflow, workflow), "path": [services.get(a, a) for a in agents]}
        for workflow, agents in sorted(paths.items(), key=lambda item: (len(item[1]), item[0]))
    ]
    order = {workflow["id"]: index for index, workflow in enumerate(workflows)}

    people = []
    for row in people_rows:
        nodes = row.get("nodes") or {}
        if not nodes.get("p.external_id"):
            continue
        # A workflow without a path is left out: no gateway could admit anyone over it.
        mine = sorted({w for w in triggers.get(str(nodes["p.external_id"]), []) if w in order}, key=order.__getitem__)
        people.append(_person(nodes, mine, names))
    people.sort(key=lambda person: (-len(person["workflows"]), person["name"]))
    return {"people": people, "workflows": workflows}


@dataclass
class GraphReader:
    """Reads the people and the workflows, from the platform when it can and from the shipped file otherwise."""

    client: httpx.AsyncClient
    base_url: str
    credential: str
    query_ids: dict[str, str]
    services: dict[str, str]
    fallback_file: Path
    ttl_seconds: float = 15.0
    # How long a failed read is answered from the file before the platform is asked again: readers that
    # waited for a slow failure share its answer and do not each wait for the platform in turn.
    failure_ttl_seconds: float = 5.0
    _kept: dict[str, Any] | None = field(default=None, repr=False)
    _kept_at: float = field(default=0.0, repr=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    @property
    def configured(self) -> bool:
        """Whether the platform, the credential and the three query ids are all set."""
        return bool(self.base_url and self.credential and all(self.query_ids.values()))

    def _from_file(self, reason: str) -> dict[str, Any]:
        shipped = json.loads(self.fallback_file.read_text(encoding="utf-8"))
        return {"people": shipped["people"], "workflows": shipped["workflows"], "source": FILE, "reason": reason}

    async def _execute(self, query_id: str) -> list[dict[str, Any]]:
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
        people, edges, paths = await asyncio.gather(
            self._execute(self.query_ids["people"]),
            self._execute(self.query_ids["edges"]),
            self._execute(self.query_ids["paths"]),
        )
        return {**assemble(people, edges, paths, self.services), "source": LIVE, "reason": ""}

    async def read(self) -> dict[str, Any]:
        """Return the people and the workflows, with where they came from."""
        if not self.configured:
            return self._from_file("the console has no query ids for the graph (PEOPLE_QUERY_ID and the two others)")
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
