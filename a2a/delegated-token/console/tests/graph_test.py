# Copyright (c) 2026 IndyKite
import json
from pathlib import Path

import httpx
import pytest
from app.graph import FILE, LIVE, GraphReader, assemble

SHIPPED = Path(__file__).resolve().parent.parent / "data" / "people.json"
SERVICES = {"c1@clients": "concierge", "c2@clients": "customs", "c3@clients": "tracking"}
IDS = {"people": "gid:people", "edges": "gid:edges", "paths": "gid:paths"}


def person(sub, name, email, title):
    """One row of get-people."""
    nodes = {"p.external_id": sub, "p.property.name": name, "p.property.email": email, "p.property.title": title}
    return {"nodes": nodes}


def edge(sub, workflow, name):
    """One row of get-trigger-edges."""
    return {"nodes": {"p.external_id": sub, "wf.external_id": workflow, "wf.property.name": name}}


def path(workflow, *agents):
    """One row of get-workflow-paths."""
    return {"aggregate_values": {"workflow": workflow, "agent_list": list(agents)}}


PEOPLE = [person("auth0|p", "Percival", "p@x.com", "Warehouse"), person("auth0|m", "Millicent", "m@x.com", "Desk")]
EDGES = [
    edge("auth0|m", "wf-customs", "Customs clearance"),
    edge("auth0|m", "wf-track", "Track a shipment"),
    edge("auth0|p", "wf-track", "Track a shipment"),
]
PATHS = [
    path("wf-track", "c1@clients"),
    path("wf-track", "c1@clients", "c3@clients"),
    path("wf-customs", "c1@clients", "c2@clients", "c3@clients"),
    path("wf-customs", "c1@clients", "c2@clients"),
    path("wf-customs", "c1@clients"),
]
ROWS = {"gid:people": PEOPLE, "gid:edges": EDGES, "gid:paths": PATHS}


def test_the_longest_path_of_a_workflow_is_its_whole_path():
    """The longest path of a workflow is its whole path."""
    graph = assemble(PEOPLE, EDGES, PATHS, SERVICES)
    assert graph["workflows"] == [
        {"id": "wf-track", "name": "Track a shipment", "path": ["concierge", "tracking"]},
        {"id": "wf-customs", "name": "Customs clearance", "path": ["concierge", "customs", "tracking"]},
    ]


def test_people_carry_their_workflows_and_the_one_with_more_comes_first():
    """People carry their workflows and the one with more comes first."""
    people = assemble(PEOPLE, EDGES, PATHS, SERVICES)["people"]
    assert [(p["name"], p["workflows"], p["may"]) for p in people] == [
        ("Millicent", ["wf-track", "wf-customs"], "track a shipment and customs clearance"),
        ("Percival", ["wf-track"], "track a shipment"),
    ]
    assert people[1]["email"] == "p@x.com"
    assert people[1]["role"] == "Warehouse"


def test_a_person_without_an_edge_may_use_nothing():
    """A person without an edge may use nothing."""
    people = assemble([person("auth0|v", "Preston", "v@x.com", "Visitor")], EDGES, PATHS, SERVICES)["people"]
    assert (people[0]["workflows"], people[0]["may"]) == ([], "nothing")


def test_an_agent_the_console_does_not_know_keeps_its_id():
    """An agent the console does not know keeps its id."""
    graph = assemble(PEOPLE, EDGES, [path("wf-track", "c1@clients", "other@clients")], SERVICES)
    assert graph["workflows"][0]["path"] == ["concierge", "other@clients"]


def test_an_edge_to_a_workflow_without_a_path_is_left_out():
    """An edge to a workflow without a path is left out: no gateway could admit over it."""
    people = assemble(PEOPLE, [*EDGES, edge("auth0|p", "wf-ghost", "Ghost")], PATHS, SERVICES)["people"]
    workflows = {p["name"]: p["workflows"] for p in people}
    assert workflows["Percival"] == ["wf-track"]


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


def platform(calls):
    """A platform that answers the three queries and counts the calls."""

    def handler(request):
        calls.append(request)
        body = json.loads(request.content)
        return httpx.Response(200, json={"data": ROWS[body["id"]]})

    return handler


@pytest.mark.asyncio
async def test_the_reader_asks_the_platform_as_the_application_and_keeps_the_answer():
    """The reader asks the platform as the application and keeps the answer."""
    calls = []
    graph = reader(platform(calls))
    first = await graph.read()
    assert first["source"] == LIVE
    assert [p["name"] for p in first["people"]] == ["Millicent", "Percival"]
    assert len(calls) == 3
    assert {c.url.path for c in calls} == {"/contx-iq/v1/execute"}
    assert all(c.headers["X-IK-ClientKey"] == "app-agent" and "Authorization" not in c.headers for c in calls)
    assert await graph.read() is first
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_without_query_ids_the_reader_shows_the_shipped_file_and_says_so():
    """Without query ids the reader shows the shipped file and says so."""
    calls = []
    answer = await reader(platform(calls), query_ids={**IDS, "paths": ""}).read()
    assert answer["source"] == FILE
    assert "query ids" in answer["reason"]
    assert len(answer["people"]) == 4
    assert calls == []


def refusing(calls):
    """A platform that refuses every query and counts the calls."""

    def handler(request):
        calls.append(request)
        return httpx.Response(403, json={"message": "forbidden"})

    return handler


@pytest.mark.asyncio
async def test_a_platform_error_falls_back_and_is_asked_again_once_the_failure_is_old():
    """A platform error falls back and is asked again once the failure is old."""
    calls = []
    graph = reader(refusing(calls), failure_ttl_seconds=0)
    answer = await graph.read()
    assert (answer["source"], "HTTPStatusError" in answer["reason"]) == (FILE, True)
    asked = len(calls)
    await graph.read()
    assert len(calls) > asked


@pytest.mark.asyncio
async def test_readers_share_a_recent_failure_and_do_not_each_ask_the_platform():
    """Readers share a recent failure and do not each ask the platform."""
    calls = []
    graph = reader(refusing(calls), failure_ttl_seconds=60)
    first = await graph.read()
    asked = len(calls)
    assert await graph.read() is first
    assert len(calls) == asked


@pytest.mark.asyncio
async def test_an_empty_graph_is_not_shown_as_the_truth():
    """An empty graph is not shown as the truth."""
    answer = await reader(lambda _: httpx.Response(200, json={"data": []})).read()
    assert answer["source"] == FILE
    assert "provisioned" in answer["reason"]
