# Copyright (c) 2026 IndyKite
"""Build the demo's data from the Free Music Archive dataset.

    python tools/build_dataset.py --fma-small ~/Downloads/fma_small --fma-metadata ~/Downloads/fma_metadata

From `tools/selection.json` and the dataset it writes

  catalogue/tracks.json       what the catalogue knows about each track: the public metadata, taken from
                              the dataset, and the private metadata, made up for the demo
  registry/records.json       the provenance records: who signed which recording, when, its fingerprint,
                              the signature and the public key to check it with
  media/<track>.mp3           the audio, with the mark appended (not in git)
  ../../instant-stack/data/human-made/nodes.json and relationships.json

The mark is a stand-in for an inaudible mark inside the audio. It is a short trailer after the last audio frame,
which players ignore, naming the provenance record: it travels with the file through a rename or a copy, and a file
without it is just a file. The fingerprint is the SHA-256 of the audio before the mark. The signature is a real
Ed25519 signature over the record, made with a key generated for the run; the private key is thrown away, the
record keeps the public one.

`--media-only` rebuilds the media from the records already in `registry/records.json`, without signing again.
`--keep-records` rewrites the catalogue and the platform dataset too, still without signing again.
"""

from __future__ import annotations

import argparse
import ast
import base64
import csv
import json
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

APP = Path(__file__).resolve().parent.parent
# The mark and the signed bytes of a record are defined once, with the fleet that checks them.
sys.path.insert(0, str(APP / "fleet"))
import marks  # noqa: E402 - needs the path above

DATASET = APP.parent.parent / "instant-stack" / "data" / "human-made"
SIGNED_AT = "2026-11-18T10:00:00Z"
# The gateways as Agent nodes: each is named by the subject of its own token, set in instant-stack's .env.
AGENTS = {
    "front-desk": ("${AUTH0_SUB_HM_FRONT_DESK}", "Front Desk agent", "The entry agent, behind iag-front-desk."),
    "verifier": (
        "${AUTH0_SUB_HM_VERIFIER}",
        "Verifier agent",
        "Checks a file against the registry, behind iag-verifier.",
    ),
    "catalogue": ("${AUTH0_SUB_HM_CATALOGUE}", "Catalogue MCP server", "Metadata and audio, behind iag-catalogue."),
    "registry": ("${AUTH0_SUB_HM_REGISTRY}", "Registry MCP server", "Provenance records, behind iag-registry."),
}
# Each workflow is a tree of gateways from the front desk; `who` are the people who can trigger it.
WORKFLOWS = {
    "wf-check": ("Check a file", [("front-desk", "verifier"), ("verifier", "registry")], "everyone"),
    "wf-library": ("Open a track", [("front-desk", "catalogue")], "everyone"),
    "wf-ingest": (
        "Verify at ingest",
        [("front-desk", "verifier"), ("verifier", "registry"), ("verifier", "catalogue")],
        "distributors",
    ),
    "wf-sign": ("Sign and grant", [("front-desk", "registry")], "creators"),
}


def read_fma(metadata: Path, wanted: set[int]) -> dict[int, dict]:
    """Read the dataset's rows of the wanted tracks."""
    csv.field_size_limit(10**9)
    rows = {}
    with (metadata / "raw_tracks.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["track_id"].isdigit() and int(row["track_id"]) in wanted:
                rows[int(row["track_id"])] = row
    missing = wanted - set(rows)
    if missing:
        sys.exit(f"not in raw_tracks.csv: {sorted(missing)}")
    return rows


def source_file(small: Path, fma_id: int) -> Path:
    name = f"{fma_id:06d}"
    return small / name[:3] / f"{name}.mp3"


def prop(kind: str, value: object) -> dict:
    return {"type": kind, "value": value}


def node(external_id: str, kind: str, properties: list[dict], *, identity: bool = False) -> dict:
    return {"external_id": external_id, "type": kind, "is_identity": identity, "properties": properties}


def edge(source: tuple[str, str], kind: str, target: tuple[str, str], properties: list[dict] | None = None) -> dict:
    return {
        "source": {"type": source[0], "external_id": source[1]},
        "target": {"type": target[0], "external_id": target[1]},
        "type": kind,
        "properties": properties or [],
    }


def public_metadata(row: dict, track_id: str) -> dict:
    genres = ast.literal_eval(row["track_genres"] or "[]")
    return {
        "id": track_id,
        "title": row["track_title"],
        # The real artist of the recording, as the dataset credits it.
        "artist": row["artist_name"],
        "album": row["album_title"],
        "genre": genres[0]["genre_title"] if genres else "",
        "duration": row["track_duration"],
        "released": row["track_date_created"].split(" ")[0],
        "licence": row["license_title"].strip(),
        "licence_url": row["license_url"],
        "source_url": row["track_url"],
        "listens": int(row["track_listens"] or 0),
    }


# The metadata a Track node carries: what everyone may read, and what only some may. The catalogue reads both
# from the graph; which of them a person is given is decided by the policies.
PUBLIC_PROPERTIES = (
    "title",
    "artist",
    "album",
    "genre",
    "duration",
    "released",
    "licence",
    "licence_url",
    "source_url",
    "listens",
)
PRIVATE_PROPERTIES = ("isrc_demo", "master_format", "royalty_split", "rights_contact", "session_notes")


def track_properties(public: dict, private: dict) -> list[dict]:
    """Write a track's metadata as the properties of its node."""
    split = " / ".join(f"{who} {share}%" for who, share in private["royalty_split"].items())
    values = {**public, **private, "royalty_split": split}
    return [prop(name, values[name]) for name in (*PUBLIC_PROPERTIES, *PRIVATE_PROPERTIES)]


def private_metadata(index: int, creator: dict, licensed_to: list[str], distributors: dict[str, str]) -> dict:
    """Made up for the demo: the kind of thing only the creator and their distributors should read."""
    return {
        "isrc_demo": f"ZZ-HMD-26-{index + 1:05d}",
        "master_format": "MP3 clip, 30 seconds (the dataset's excerpt)",
        "royalty_split": {"creator": 80, "producer": 20} if index % 2 else {"creator": 100},
        "rights_contact": creator["email"],
        "session_notes": "Bounced from the final mix; no generated stems.",
        "licensed_to": [distributors[d] for d in licensed_to],
    }


def build(args: argparse.Namespace) -> None:  # noqa: PLR0915 - one pass over the selection, written top to bottom
    selection = json.loads((APP / "tools" / "selection.json").read_text(encoding="utf-8"))
    people, distributors = selection["people"], selection["distributors"]
    rows = read_fma(args.fma_metadata, {t["fma_id"] for t in selection["tracks"]})
    (APP / "media").mkdir(exist_ok=True)
    kept = {}
    if args.media_only or args.keep_records:
        kept = {
            r["track"]: r
            for r in json.loads((APP / "registry" / "records.json").read_text(encoding="utf-8"))["records"]
        }
    # A creator is a person a track of the selection is assigned to; each gets a signing key for the run.
    keys = {name: Ed25519PrivateKey.generate() for name in sorted({t["creator"] for t in selection["tracks"]})}

    tracks, records = [], []
    nodes = [
        node(
            p["sub"],
            "Person",
            [prop("name", p["name"]), prop("email", p["email"]), prop("title", p["title"])],
            identity=True,
        )
        for p in people.values()
    ]
    nodes += [node(f"dist-{key}", "Distributor", [prop("name", name)]) for key, name in distributors.items()]
    nodes.append(node("everyone", "Audience", [prop("name", "Everyone")]))
    nodes += [node(status, "RecordStatus", [prop("name", status)]) for status in ("valid", "revoked")]
    nodes += [
        node(sub, "Agent", [prop("name", name), prop("description", text)]) for sub, name, text in AGENTS.values()
    ]
    nodes += [node(wf, "Workflow", [prop("name", name)]) for wf, (name, _, _) in WORKFLOWS.items()]
    rels = [edge(("Person", p["sub"]), "MEMBER_OF", ("Audience", "everyone")) for p in people.values()]
    rels += [
        edge(("Person", p["sub"]), "WORKS_FOR", ("Distributor", f"dist-{p['works_for']}"))
        for p in people.values()
        if "works_for" in p
    ]

    for index, chosen in enumerate(selection["tracks"]):
        row, creator = rows[chosen["fma_id"]], people[chosen["creator"]]
        track_id = f"trk-{chosen['fma_id']}"
        audio = source_file(args.fma_small, chosen["fma_id"]).read_bytes()
        public = public_metadata(row, track_id)
        tracks.append(
            {
                **public,
                "creator": creator["sub"],
                "creator_name": creator["name"],
                "file": f"{track_id}.mp3",
                "private": private_metadata(index, creator, chosen["licensed_to"], distributors),
            },
        )
        nodes.append(node(track_id, "Track", track_properties(public, tracks[-1]["private"])))
        rels.append(edge(("Person", creator["sub"]), "CREATED", ("Track", track_id)))
        rels.append(edge(("Track", track_id), "OPEN_TO", ("Audience", "everyone")))
        rels += [edge(("Distributor", f"dist-{d}"), "LICENSED", ("Track", track_id)) for d in chosen["licensed_to"]]

        out = APP / "media" / f"{track_id}.mp3"
        if chosen["state"] == "unsigned":
            out.write_bytes(audio)
            continue
        record_id = f"rec-{chosen['fma_id']}"
        record = kept.get(track_id)
        if record is None:
            record = {
                "id": record_id,
                "track": track_id,
                "signer": creator["sub"],
                "signer_name": creator["name"],
                "signed_at": SIGNED_AT,
                "fingerprint": marks.fingerprint(audio),
                "status": "revoked" if chosen["state"] == "revoked" else "valid",
            }
            key = keys[chosen["creator"]]
            record["signature"] = base64.b64encode(key.sign(marks.canonical(record))).decode()
            record["public_key"] = base64.b64encode(
                key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw),
            ).decode()
        records.append(record)
        # A changed file is the signed recording cut short: the mark names the record, the audio no longer matches.
        shipped = audio[: len(audio) * 2 // 3] if chosen["state"] == "changed" else audio
        out.write_bytes(shipped + marks.mark(record["id"]))
        nodes.append(node(record["id"], "ProvenanceRecord", [prop("signed_at", record["signed_at"])]))
        rels.append(edge(("Person", creator["sub"]), "SIGNED", ("ProvenanceRecord", record["id"])))
        rels.append(edge(("ProvenanceRecord", record["id"]), "ATTESTS", ("Track", track_id)))
        rels.append(edge(("ProvenanceRecord", record["id"]), "HAS_STATUS", ("RecordStatus", record["status"])))

    groups = {
        "everyone": list(people.values()),
        "distributors": [p for p in people.values() if "works_for" in p],
        "creators": [p for name, p in people.items() if name in keys],
    }
    for wf, (_, steps, who) in WORKFLOWS.items():
        rels += [edge(("Person", p["sub"]), "CAN_TRIGGER", ("Workflow", wf)) for p in groups[who]]
        name = [prop("workflow_name", wf), prop("discriminating_property", "workflow_name")]
        rels.append(edge(("Workflow", wf), "INVOKES", ("Agent", AGENTS["front-desk"][0]), name))
        rels += [edge(("Agent", AGENTS[a][0]), "INVOKES", ("Agent", AGENTS[b][0]), name) for a, b in steps]

    if args.media_only:
        sys.stdout.write(f"media rebuilt for {len(tracks)} tracks from the existing records\n")
        return
    write(APP / "catalogue" / "tracks.json", {"tracks": tracks})
    write(APP / "registry" / "records.json", {"records": records})
    DATASET.mkdir(parents=True, exist_ok=True)
    write(DATASET / "nodes.json", {"nodes": nodes})
    write(DATASET / "relationships.json", {"relationships": rels})
    write(APP / "console" / "data" / "graph.json", console_graph(selection, tracks, records, groups))
    sys.stdout.write(f"{len(tracks)} tracks, {len(records)} records, {len(nodes)} nodes, {len(rels)} relationships\n")


def leaf_paths(steps: list[tuple[str, str]]) -> list[list[str]]:
    """Return every path of a workflow's tree, from the front desk to a service that calls no other."""
    children: dict[str, list[str]] = {}
    for parent, child in steps:
        children.setdefault(parent, []).append(child)

    def walk(service: str) -> list[list[str]]:
        if service not in children:
            return [[service]]
        return [[service, *rest] for child in children[service] for rest in walk(child)]

    return walk("front-desk")


def console_graph(selection: dict, tracks: list[dict], records: list[dict], groups: dict[str, list[dict]]) -> dict:
    """Describe the graph as the console draws it: what it shows when the platform cannot be read."""
    people = selection["people"]
    creators = {p["sub"] for p in groups["creators"]}
    record_of = {r["track"]: r["id"] for r in records}
    names = {name: key for key, name in selection["distributors"].items()}
    return {
        "people": [
            {
                "sub": p["sub"],
                "name": p["name"],
                "email": p["email"],
                "role": p["title"],
                "kind": "creator" if p["sub"] in creators else ("distributor" if "works_for" in p else "listener"),
                "distributor": f"dist-{p['works_for']}" if "works_for" in p else None,
            }
            for p in people.values()
        ],
        "distributors": [{"id": f"dist-{key}", "name": name} for key, name in selection["distributors"].items()],
        "tracks": [
            {
                "id": t["id"],
                "title": t["title"],
                "artist": t["artist"],
                "genre": t["genre"],
                "creator": t["creator"],
                "licensed_to": [f"dist-{names[name]}" for name in t["private"]["licensed_to"]],
                "record": record_of.get(t["id"]),
            }
            for t in tracks
        ],
        "records": [
            {
                "id": r["id"],
                "track": r["track"],
                "signer": r["signer"],
                "signed_at": r["signed_at"],
                "status": r["status"],
            }
            for r in records
        ],
        "workflows": [
            {"id": wf, "name": name, "paths": leaf_paths(steps), "who": [p["sub"] for p in groups[who]]}
            for wf, (name, steps, who) in WORKFLOWS.items()
        ],
    }


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fma-small", type=Path, required=True, help="the fma_small folder")
    parser.add_argument("--fma-metadata", type=Path, required=True, help="the fma_metadata folder")
    parser.add_argument("--media-only", action="store_true", help="rebuild media/ from the existing records")
    parser.add_argument("--keep-records", action="store_true", help="rewrite everything but keep the existing records")
    build(parser.parse_args())
