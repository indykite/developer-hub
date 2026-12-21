# Copyright (c) 2026 IndyKite
"""The catalogue reads its metadata from the graph, and from its file when the graph cannot be read."""

import asyncio
import json
from pathlib import Path

import httpx
from catalogue_source import FILE, GRAPH, PRIVATE, PUBLIC, Catalogue
from library import Library

APP = Path(__file__).resolve().parent.parent.parent
DATASET = APP.parent.parent / "instant-stack" / "data" / "human-made"
IDS = {"tracks": "gid:tracks", "private": "gid:private", "licences": "gid:licences"}


def dataset_rows():
    """The rows the three queries would answer, worked out from the dataset's own files."""
    nodes = {n["external_id"]: n for n in json.loads((DATASET / "nodes.json").read_text())["nodes"]}
    rels = json.loads((DATASET / "relationships.json").read_text())["relationships"]

    def props(external_id, alias, names):
        found = {p["type"]: p["value"] for p in nodes[external_id]["properties"]}
        return {f"{alias}.property.{name}": found.get(name) for name in names}

    def edges(kind):
        return [(r["source"]["external_id"], r["target"]["external_id"]) for r in rels if r["type"] == kind]

    tracks = [
        {
            "nodes": {
                "p.external_id": p,
                "t.external_id": t,
                **props(p, "p", ["name"]),
                **props(t, "t", [*PUBLIC, "listens"]),
            },
        }
        for p, t in edges("CREATED")
    ]
    private = {t: [{"nodes": {"t.external_id": t, **props(t, "t", PRIVATE)}}] for _, t in edges("CREATED")}
    licences = [
        {"nodes": {"d.external_id": d, "t.external_id": t, **props(d, "d", ["name"])}} for d, t in edges("LICENSED")
    ]
    return tracks, private, licences


def platform(calls):
    """A platform that answers the three queries from the dataset and counts the calls."""
    tracks, private, licences = dataset_rows()

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        if body["id"] == IDS["private"]:
            return httpx.Response(200, json={"data": private.get(body["input_params"]["track_id"], [])})
        return httpx.Response(200, json={"data": tracks if body["id"] == IDS["tracks"] else licences})

    return httpx.MockTransport(handler)


def catalogue(transport, **overrides):
    """A catalogue whose platform is the given transport."""
    settings = {"library": Library.from_env(), "base_url": "https://platform.example", "credential": "app-agent"}
    return Catalogue(**{**settings, "query_ids": IDS, "transport": transport, **overrides})


def test_the_graph_and_the_file_say_the_same_about_every_track():
    """The graph and the file say the same about every track."""
    shipped = Library.from_env().tracks()
    found, source = asyncio.run(catalogue(platform([])).tracks())
    assert source == GRAPH
    assert set(found) == set(shipped)
    for track_id, track in found.items():
        for name in (*PUBLIC, "listens", "creator", "creator_name", "file"):
            assert track[name] == shipped[track_id][name], (track_id, name)


def test_the_private_metadata_comes_from_the_graph_with_the_distributors_it_was_licensed_to():
    """The private metadata comes from the graph, with the distributors it was licensed to."""
    calls = []
    source = catalogue(platform(calls))
    private, where = asyncio.run(source.private("trk-95722"))
    assert where == GRAPH
    assert private["rights_contact"] == "millicent@contextsworth.com"
    assert private["licensed_to"] == ["Harbour Music Distribution", "Lumen Digital"]
    assert {"id": IDS["private"], "input_params": {"track_id": "trk-95722"}} in calls
    shipped = Library.from_env().tracks()["trk-95722"]["private"]
    assert private["isrc_demo"] == shipped["isrc_demo"]
    assert private["royalty_split"] == " / ".join(f"{who} {share}%" for who, share in shipped["royalty_split"].items())


def test_the_tracks_are_kept_for_a_while_and_not_asked_for_on_every_call():
    """The tracks are kept for a while and not asked for on every call."""
    calls = []
    source = catalogue(platform(calls))

    async def twice():
        await source.tracks()
        await source.tracks()

    asyncio.run(twice())
    assert len(calls) == 1


def test_without_the_query_ids_the_file_is_read_and_the_answer_says_so():
    """Without the query ids the file is read and the answer says so."""
    calls = []
    source = catalogue(platform(calls), query_ids={**IDS, "private": ""})
    tracks, where = asyncio.run(source.tracks())
    private, where_private = asyncio.run(source.private("trk-42377"))
    assert (where, where_private, len(tracks), calls) == (FILE, FILE, 12, [])
    assert private["royalty_split"] == "creator 100%"


def test_a_platform_that_refuses_falls_back_to_the_file():
    """A platform that refuses falls back to the file."""
    refuse = httpx.MockTransport(lambda _: httpx.Response(403, json={"message": "forbidden"}))
    tracks, where = asyncio.run(catalogue(refuse).tracks())
    assert (where, len(tracks)) == (FILE, 12)


def test_a_track_the_graph_does_not_know_has_no_private_metadata():
    """A track the graph does not know has no private metadata."""
    private, _ = asyncio.run(catalogue(platform([])).private("trk-0"))
    assert private is None
