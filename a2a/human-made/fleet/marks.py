# Copyright (c) 2026 IndyKite
"""The mark, the fingerprint and the signed record: what a check of a file is made of.

A real mark is inaudible and lives inside the audio. The demo's stand-in is a short trailer after the last audio
frame that names a provenance record. The fingerprint is the SHA-256 of the audio before the mark. A record is
signed with Ed25519 over its fields in a fixed order, and carries the public key to check it with.

A check has four outcomes, and hands over evidence, never a verdict: a valid record says who signed which
recording and when. It does not say who owns it or who may release it.
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

MARK_OPEN = b"\n<<HUMAN-MADE-MARK v1 "
MARK_CLOSE = b">>\n"
_SIGNED_FIELDS = ("id", "track", "signer", "signer_name", "signed_at", "fingerprint")

VERIFIED = "verified"  # the record stands, the signature checks out, the audio matches
CHANGED = "changed"  # the mark names a signed recording, but this is not that file
NOT_TRUSTED = "not-trusted"  # there is a record, but it cannot be relied on
NOTHING = "nothing-found"  # no mark and no known fingerprint: never proof of anything about the track

HEADLINES = {
    VERIFIED: "Verified registered master",
    CHANGED: "Registered, but changed",
    NOT_TRUSTED: "Claim not trusted",
    NOTHING: "Nothing found",
}


def mark(record_id: str) -> bytes:
    """Build the trailer that names a provenance record."""
    return MARK_OPEN + record_id.encode() + MARK_CLOSE


def split(data: bytes) -> tuple[bytes, str | None]:
    """Separate a file into its audio and the id of the record its mark names, if it has a mark."""
    start = data.rfind(MARK_OPEN)
    if start < 0 or not data.endswith(MARK_CLOSE):
        return data, None
    return data[:start], data[start + len(MARK_OPEN) : -len(MARK_CLOSE)].decode(errors="replace")


def fingerprint(audio: bytes) -> str:
    """Fingerprint a recording: the SHA-256 of its audio, without the mark."""
    return hashlib.sha256(audio).hexdigest()


def canonical(record: dict[str, Any]) -> bytes:
    """Return the bytes of a record that are signed: every field but the signature, in a fixed order."""
    signed = {key: record[key] for key in _SIGNED_FIELDS}
    return json.dumps(signed, sort_keys=True, separators=(",", ":")).encode()


def signature_valid(record: dict[str, Any]) -> bool:
    """Check the record's signature with the public key it carries."""
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(record["public_key"]))
        key.verify(base64.b64decode(record["signature"]), canonical(record))
    except (InvalidSignature, KeyError, ValueError):
        return False
    return True


def outcome(audio: bytes, record: dict[str, Any] | None) -> str:
    """Decide what a check found, from the audio of the file and the record it resolved to."""
    if record is None:
        return NOTHING
    if record.get("status") != "valid" or not signature_valid(record):
        return NOT_TRUSTED
    if fingerprint(audio) != record.get("fingerprint"):
        return CHANGED
    return VERIFIED
