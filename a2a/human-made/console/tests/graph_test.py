# Copyright (c) 2026 IndyKite
import json
from pathlib import Path

import httpx
import pytest
from app.graph import FILE, LIVE, GraphReader, assemble

CONSOLE = Path(__file__).resolve().parent.parent
SHIPPED = CONSOLE / "data" / "graph.json"
DATASET = CONSOLE.parent.parent.parent / "instant-stack" / "data" / "human-made"
# The Agent nodes of the dataset are placeholders for the gateways' subjects.
SERVICES = {
    "${AUTH0_SUB_HM_FRONT_DESK}": "front-desk",
    "${AUTH0_SUB_HM_VERIFIER}": "verifier",
    "${AUTH0_SUB_HM_CATALOGUE}": "catalogue",
    "${AUTH0_SUB_HM_REGISTRY}": "registry",
}
IDS = {
    name: f"gid:{name}" for name in ("people", "employment", "creations", "licences", "records", "triggers", "paths")
}


def dataset_rows():
    """The rows the seven queries would answer, worked out from the dataset's own files."""
    nodes = {n["external_id"]: n for n in json.loads((DATASET / "nodes.json").read_text())["nodes"]}
    rels = json.loads((DATASET / "relationships.json").read_text())["relationships"]

    def prop(external_id, name):
        return next((p["value"] for p in nodes[external_id]["properties"] if p["type"] == name), None)

    def edges(kind):
        return [(r["source"]["external_id"], r["target"]["external_id"]) for r in rels if r["type"] == kind]

    people = [
        {
            "nodes": {
                "p.external_id": i,
                "p.property.name": prop(i, "name"),
                "p.property.email": prop(i, "email"),
                "p.property.title": prop(i, "title"),
            },
        }
        for i, n in nodes.items()
        if n["type"] == "Person"
    ]
    employment = [
        {"nodes": {"p.external_id": p, "d.external_id": d, "d.property.name": prop(d, "name")}}
        for p, d in edges("WORKS_FOR")
    ]
    creations = [
        {
            "nodes": {
                "p.external_id": p,
                "t.external_id": t,
                "t.property.title": prop(t, "title"),
                "t.property.artist": prop(t, "artist"),
                "t.property.genre": prop(t, "genre"),
            },
        }
        for p, t in edges("CREATED")
    ]
    licences = [
        {"nodes": {"d.external_id": d, "d.property.name": prop(d, "name"), "t.external_id": t}}
        for d, t in edges("LICENSED")
    ]
    attests, status = dict(edges("ATTESTS")), dict(edges("HAS_STATUS"))
    records = [
        {
            "nodes": {
                "p.external_id": p,
                "r.external_id": r,
                "r.property.signed_at": prop(r, "signed_at"),
                "t.external_id": attests[r],
                "st.external_id": status[r],
            },
        }
        for p, r in edges("SIGNED")
    ]
    triggers = [
        {"nodes": {"p.external_id": p, "wf.external_id": w, "wf.property.name": prop(w, "name")}}
        for p, w in edges("CAN_TRIGGER")
    ]
    invokes = [
        (r["source"]["external_id"], r["target"]["external_id"], r["properties"][0]["value"])
        for r in rels
        if r["type"] == "INVOKES"
    ]
    paths = []
    for workflow in {w for _, _, w in invokes}:
        frontier = [[target] for source, target, w in invokes if w == workflow and source == workflow]
        while frontier:
            path = frontier.pop()
            paths.append({"aggregate_values": {"workflow": workflow, "agent_list": path}})
            frontier += [[*path, target] for source, target, w in invokes if w == workflow and source == path[-1]]
    names = ("people", "employment", "creations", "licences", "records", "triggers", "paths")
    return dict(zip(names, (people, employment, creations, licences, records, triggers, paths), strict=True))


def by_id(items, key="id"):
    return {item[key]: item for item in items}


def test_the_shipped_file_says_what_the_dataset_says():
    """The shipped file says what the dataset says: the queries' rows assemble into the same graph."""
    live = assemble(dataset_rows(), SERVICES)
    shipped = json.loads(SHIPPED.read_text())
    assert by_id(live["people"], "sub") == by_id(shipped["people"], "sub")
    assert by_id(live["distributors"]) == by_id(shipped["distributors"])
    assert {k: {**t, "licensed_to": sorted(t["licensed_to"])} for k, t in by_id(shipped["tracks"]).items()} == by_id(
        live["tracks"],
    )
    assert by_id(live["records"]) == by_id(shipped["records"])
    for workflow in shipped["workflows"]:
        found = by_id(live["workflows"])[workflow["id"]]
        assert sorted(found["paths"]) == sorted(workflow["paths"])
        assert found["who"] == sorted(workflow["who"])


def test_people_are_sorted_creators_first_and_carry_their_kind():
    """People are sorted creators first and carry their kind."""
    people = assemble(dataset_rows(), SERVICES)["people"]
    assert [p["kind"] for p in people] == ["creator", "creator", "distributor", "distributor", "listener"]
    assert next(p for p in people if p["name"].startswith("Vivienne"))["distributor"] == "dist-harbour"


def test_a_workflow_keeps_its_branches():
    """A workflow keeps its branches: the ingest workflow reaches the registry and the catalogue."""
    ingest = by_id(assemble(dataset_rows(), SERVICES)["workflows"])["wf-ingest"]
    assert ingest["paths"] == [["front-desk", "verifier", "catalogue"], ["front-desk", "verifier", "registry"]]


def reader(handler, **overrides):
    """A reader whose platform is the given handler."""
    settings = {
        "client": httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        "base_url": "https://platform.example",
        "credential": "app-agent",
        "query_ids": IDS,
        "services": SERVICES,
        "fallback_file": SHIPPED,
    }
    return GraphReader(**{**settings, **overrides})


@pytest.mark.asyncio
async def test_the_reader_asks_the_platform_as_the_application_and_keeps_the_answer():
    """The reader asks the platform as the application and keeps the answer."""
    rows, calls = dataset_rows(), []

    def platform(request):
        calls.append(request)
        return httpx.Response(200, json={"data": rows[json.loads(request.content)["id"].removeprefix("gid:")]})

    graph = reader(platform)
    first = await graph.read()
    assert (first["source"], len(first["tracks"]), len(calls)) == (LIVE, 12, 7)
    assert all(c.headers["X-IK-ClientKey"] == "app-agent" and "Authorization" not in c.headers for c in calls)
    assert await graph.read() is first
    assert len(calls) == 7


@pytest.mark.asyncio
async def test_without_query_ids_the_reader_shows_the_shipped_file_and_says_so():
    """Without query ids the reader shows the shipped file and says so."""
    answer = await reader(lambda _: httpx.Response(500), query_ids={**IDS, "paths": ""}).read()
    assert (answer["source"], len(answer["people"])) == (FILE, 5)
    assert "query ids" in answer["reason"]


@pytest.mark.asyncio
async def test_a_platform_error_falls_back_and_readers_share_the_recent_failure():
    """A platform error falls back and readers share the recent failure."""
    calls = []

    def refuse(request):
        calls.append(request)
        return httpx.Response(403, json={"message": "forbidden"})

    graph = reader(refuse, failure_ttl_seconds=60)
    first = await graph.read()
    assert (first["source"], "HTTPStatusError" in first["reason"]) == (FILE, True)
    asked = len(calls)
    assert await graph.read() is first
    assert len(calls) == asked
