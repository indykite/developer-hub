# Copyright (c) 2026 IndyKite
"""The policies of the dataset, worked out from its relationships: the stand-in for the platform in the tests.

The fleet asks an authorizer whether a person may perform an action on a track. In the running demo that is the
IndyKite platform. Here the same four track policies are read from `instant-stack/data/human-made`, so the tests need
no platform and still fail when the dataset and the fleet disagree.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import authz

DATASET = Path(__file__).resolve().parent.parent.parent.parent.parent / "instant-stack" / "data" / "human-made"
_OPEN = {authz.VERIFY, authz.VIEW_PUBLIC_RECORD, authz.LISTEN}
_USE = {authz.VIEW_METADATA, authz.GET_EVIDENCE}
_OWN = {authz.SIGN, authz.GRANT}


@dataclass(frozen=True)
class LocalAuthorizer:
    """Answers from the dataset's relationships, as the four track policies would."""

    edges: frozenset[tuple[str, str, str]]

    @classmethod
    def from_dataset(cls) -> LocalAuthorizer:
        """Read the relationships of the dataset."""
        told = json.loads((DATASET / "relationships.json").read_text(encoding="utf-8"))["relationships"]
        return cls(frozenset((e["source"]["external_id"], e["type"], e["target"]["external_id"]) for e in told))

    def _targets(self, source: str, kind: str) -> set[str]:
        """Return what a node points to with one kind of relationship."""
        return {target for start, relation, target in self.edges if start == source and relation == kind}

    async def allowed(self, person: str, action: str, track: str) -> bool:
        """Decide as the policy of the action would."""
        created = track in self._targets(person, "CREATED")
        if action in _OWN:  # creator-can-sign-and-grant
            return created
        if action in _USE:  # person-can-use-track
            licensed = any(track in self._targets(d, "LICENSED") for d in self._targets(person, "WORKS_FOR"))
            return created or licensed
        if action in _OPEN:  # anyone-can-check-track, anyone-can-listen
            audiences = self._targets(person, "MEMBER_OF")
            return bool(audiences & self._targets(track, "OPEN_TO"))
        return False
