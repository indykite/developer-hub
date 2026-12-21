# Copyright (c) 2026 IndyKite
"""Where the catalogue's metadata comes from: the knowledge graph, or the file shipped with the demo.

A Track node carries its metadata as properties: what everyone may read, and what only its creator and its
distributors may. The catalogue reads them with three knowledge queries of the human-made dataset, as the
application:

    get-tracks           every track with its public metadata and its creator
    get-track-private    the private metadata of one track
    get-licences         which distributor was granted which track

Reading is not deciding: the catalogue hands a person the private metadata only after the platform allowed it.
Without the query ids, or when the platform does not answer, the metadata comes from `catalogue/tracks.json`,
which the dataset builder writes from the same data, and every answer says which of the two it was.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
    from library import Library

logger = logging.getLogger("catalogue.source")

GRAPH = "graph"
FILE = "file"
PUBLIC = ("title", "artist", "album", "genre", "duration", "released", "licence", "licence_url", "source_url")
PRIVATE = ("isrc_demo", "master_format", "royalty_split", "rights_contact", "session_notes")
Rows = list[dict[str, Any]]


def tracks_from_rows(rows: Rows) -> dict[str, dict[str, Any]]:
    """Build the catalogue's tracks from the rows of get-tracks."""
    tracks = {}
    for row in rows:
        nodes = row.get("nodes") or {}
        track_id = nodes.get("t.external_id")
        if not track_id:
            continue
        track = {name: str(nodes.get(f"t.property.{name}") or "") for name in PUBLIC}
        listens = nodes.get("t.property.listens")
        tracks[str(track_id)] = {
            "id": str(track_id),
            **track,
            "listens": int(listens) if str(listens or "").isdigit() else 0,
            "creator": str(nodes.get("p.external_id") or ""),
            "creator_name": str(nodes.get("p.property.name") or ""),
            # The audio of a track is the file named after it.
            "file": f"{track_id}.mp3",
        }
    return tracks


def private_from_rows(rows: Rows, licences: Rows, track_id: str) -> dict[str, Any] | None:
    """Build the private metadata of one track from the rows of get-track-private and get-licences."""
    nodes = next((r.get("nodes") or {} for r in rows if (r.get("nodes") or {}).get("t.external_id") == track_id), None)
    if nodes is None:
        return None
    private: dict[str, Any] = {name: str(nodes.get(f"t.property.{name}") or "") for name in PRIVATE}
    granted = [r.get("nodes") or {} for r in licences]
    private["licensed_to"] = sorted(
        str(n.get("d.property.name")) for n in granted if n.get("t.external_id") == track_id
    )
    return private


def _split(private: dict[str, Any]) -> dict[str, Any]:
    """Write the file's royalty split as the graph does: one line of text."""
    split = private.get("royalty_split")
    if isinstance(split, dict):
        return {**private, "royalty_split": " / ".join(f"{who} {share}%" for who, share in split.items())}
    return private


@dataclass
class Catalogue:
    """Reads the tracks from the graph when it can, from the shipped file otherwise, and says which."""

    library: Library
    base_url: str = ""
    credential: str = ""
    query_ids: dict[str, str] = field(default_factory=dict)
    ttl_seconds: float = 15.0
    transport: httpx.AsyncBaseTransport | None = None
    _kept: tuple[dict[str, dict[str, Any]], str] | None = field(default=None, repr=False)
    _kept_at: float = field(default=0.0, repr=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    @classmethod
    def from_env(cls, library: Library) -> Catalogue:
        """Read the platform, the credential and the three query ids from the environment."""
        return cls(
            library=library,
            base_url=os.environ.get("INDYKITE_BASE_URL", ""),
            credential=os.environ.get("APP_AGENT_CREDENTIALS_TOKEN", ""),
            query_ids={
                "tracks": os.environ.get("TRACKS_QUERY_ID", ""),
                "private": os.environ.get("TRACK_PRIVATE_QUERY_ID", ""),
                "licences": os.environ.get("LICENCES_QUERY_ID", ""),
            },
        )

    @property
    def configured(self) -> bool:
        """Whether the platform, the credential and the three query ids are all set."""
        ids = self.query_ids
        return bool(
            self.base_url and self.credential and ids.get("tracks") and ids.get("private") and ids.get("licences"),
        )

    async def _execute(self, name: str, params: dict[str, Any]) -> Rows:
        """Run one of the knowledge queries as the application and return its rows."""
        async with httpx.AsyncClient(timeout=20.0, transport=self.transport) as client:
            response = await client.post(
                f"{self.base_url.rstrip('/')}/contx-iq/v1/execute",
                headers={"Content-Type": "application/json", "X-IK-ClientKey": self.credential},
                json={"id": self.query_ids[name], "input_params": params},
            )
            response.raise_for_status()
            data = (response.json() or {}).get("data")
            return data if isinstance(data, list) else []

    def _from_file(self) -> tuple[dict[str, dict[str, Any]], str]:
        """Return the tracks of the shipped file."""
        return self.library.tracks(), FILE

    async def tracks(self) -> tuple[dict[str, dict[str, Any]], str]:
        """Return the tracks by id, and where they were read from."""
        if not self.configured:
            return self._from_file()
        async with self._lock:
            if self._kept is not None and time.monotonic() - self._kept_at < self.ttl_seconds:
                return self._kept
            try:
                found = tracks_from_rows(await self._execute("tracks", {}))
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("reading the tracks from the graph failed: %s", exc)
                found = {}
            answer = (found, GRAPH) if found else self._from_file()
            self._kept, self._kept_at = answer, time.monotonic()
            return answer

    async def private(self, track_id: str) -> tuple[dict[str, Any] | None, str]:
        """Return the private metadata of one track, and where it was read from."""
        _, source = await self.tracks()
        if source == GRAPH:
            try:
                rows, licences = await asyncio.gather(
                    self._execute("private", {"track_id": track_id}),
                    self._execute("licences", {}),
                )
                found = private_from_rows(rows, licences, track_id)
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("reading the private metadata from the graph failed: %s", exc)
                found = None
            if found is not None:
                return found, GRAPH
        shipped = self.library.tracks().get(track_id)
        return (_split(shipped["private"]), FILE) if shipped else (None, FILE)
