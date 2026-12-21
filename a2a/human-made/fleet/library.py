# Copyright (c) 2026 IndyKite
"""The demo's data on disk: the catalogue, the provenance records and the audio files."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Library:
    """Where the catalogue, the records and the audio are, and how to read them."""

    tracks_file: Path
    records_file: Path
    media_dir: Path

    @classmethod
    def from_env(cls) -> Library:
        """Read the three locations from the environment, defaulting to the app's own folders."""
        app = _HERE.parent
        return cls(
            tracks_file=Path(os.environ.get("TRACKS_FILE", app / "catalogue" / "tracks.json")),
            records_file=Path(os.environ.get("RECORDS_FILE", app / "registry" / "records.json")),
            media_dir=Path(os.environ.get("MEDIA_DIR", app / "media")),
        )

    def tracks(self) -> dict[str, dict[str, Any]]:
        """Return the catalogue by track id."""
        return {t["id"]: t for t in json.loads(self.tracks_file.read_text(encoding="utf-8"))["tracks"]}

    def records(self) -> dict[str, dict[str, Any]]:
        """Return the provenance records by record id."""
        return {r["id"]: r for r in json.loads(self.records_file.read_text(encoding="utf-8"))["records"]}

    def track_of_file(self, name: str) -> dict[str, Any] | None:
        """Find the track a file of the catalogue belongs to."""
        return next((t for t in self.tracks().values() if t["file"] == name), None)

    def read(self, name: str) -> bytes | None:
        """Read an audio file by its bare name; None when there is no such file in the media folder."""
        if not name or Path(name).name != name:
            return None
        path = self.media_dir / name
        return path.read_bytes() if path.is_file() else None
