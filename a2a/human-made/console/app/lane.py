# Copyright (c) 2026 IndyKite
"""The hop lane: the fleet's nested trace, flattened into the steps the page draws.

Every service of the fleet answers with the delegated token it received and the calls it made; a call that
reached its target carries that target's own trace. The lane walks this tree and writes one step per call: who
called whom, through which gateway, what the gateway or the service answered, and the token that arrived.
"""

from __future__ import annotations

from typing import Any

# The gateway in front of each service of the fleet.
GATEWAYS = {
    "front-desk": "iag-front-desk",
    "verifier": "iag-verifier",
    "catalogue": "iag-catalogue",
    "registry": "iag-registry",
}
LABELS = {
    "console": "Console",
    "front-desk": "Front Desk",
    "verifier": "Verifier",
    "catalogue": "Catalogue",
    "registry": "Registry",
}
KINDS = {"front-desk": "a2a-agent", "verifier": "a2a-agent", "catalogue": "mcp-server", "registry": "mcp-server"}

DELIVERED = "delivered"  # the token arrived and the service answered
REFUSED = "refused"  # the gateway, or the service asking the platform, said no
FAILED = "failed"  # anything else went wrong

_UNAUTHORIZED, _FORBIDDEN = 401, 403


def _int(value: object) -> int | None:
    """Numbers cross an A2A data part as floats; a status or a timestamp is an integer."""
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def token_card(received: object, subjects: dict[str, str]) -> dict[str, Any]:
    """Describe the token a service received, with each gateway of its chain shown by name."""
    if not isinstance(received, dict) or not received.get("present"):
        return {"present": False}
    chain = [str(sub) for sub in received.get("chain") or []]
    return {
        "present": True,
        "fingerprint": received.get("fingerprint"),
        "sub": received.get("sub"),
        "aud": received.get("aud"),
        "exp": _int(received.get("exp")),
        # Newest hop first, as the token nests it.
        "chain": [{"sub": sub, "name": subjects.get(sub, sub)} for sub in chain],
    }


def _step(source: str, call: dict[str, Any], child: dict[str, Any] | None, subjects: dict[str, str]) -> dict[str, Any]:
    """Describe one call of the trace as a step of the lane: who called whom, and how it ended."""
    target = str(call.get("target", ""))
    status = _int(call.get("status"))
    refused = REFUSED if status in (_UNAUTHORIZED, _FORBIDDEN) else FAILED
    outcome = DELIVERED if call.get("ok") else refused
    return {
        "from": source,
        "from_label": LABELS.get(source, source),
        "to": target,
        "to_label": LABELS.get(target, target),
        "to_kind": KINDS.get(target, "service"),
        "gateway": GATEWAYS.get(target),
        "protocol": call.get("protocol"),
        "what": str(call.get("what") or ""),
        "outcome": outcome,
        "status": status,
        # A refusal that carries the service's own trace was made by the service, after the gateway admitted.
        "refused_by": ("service" if child else "gateway") if outcome == REFUSED else None,
        "error": str(call.get("error") or ""),
        "token": token_card(child.get("received") if child else None, subjects),
    }


def _walk(service: str, node: dict[str, Any], subjects: dict[str, str], steps: list[dict[str, Any]]) -> None:
    """Add the steps of a service's calls to the lane, and those of the services it called, in order."""
    for call in node.get("calls") or []:
        if not isinstance(call, dict):
            continue
        child = call.get("hop") if isinstance(call.get("hop"), dict) else None
        steps.append({"n": len(steps) + 1, **_step(service, call, child, subjects)})
        if child:
            _walk(str(call.get("target", "")), child, subjects, steps)


def build(
    *,
    http_status: int | None,
    error: str,
    trace: dict[str, Any] | None,
    intent_refused: bool,
    subjects: dict[str, str],
) -> list[dict[str, Any]]:
    """Write the lane of one request: the console's call to the entry gateway, then every call of the trace."""
    if trace:
        outcome = DELIVERED
    elif intent_refused or http_status in (_UNAUTHORIZED, _FORBIDDEN):
        outcome = REFUSED
    else:
        outcome = FAILED
    first = {
        "n": 1,
        "from": "console",
        "from_label": LABELS["console"],
        "to": "front-desk",
        "to_label": LABELS["front-desk"],
        "to_kind": KINDS["front-desk"],
        "gateway": GATEWAYS["front-desk"],
        "protocol": "a2a",
        "what": "the person's request",
        "outcome": outcome,
        "status": http_status,
        "refused_by": "intent" if intent_refused else ("gateway" if outcome == REFUSED else None),
        "error": "" if trace else error,
        "token": token_card(trace.get("received") if trace else None, subjects),
    }
    steps: list[dict[str, Any]] = [first]
    if trace:
        _walk("front-desk", trace, subjects, steps)
    return steps
