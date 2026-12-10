# Copyright (c) 2026 IndyKite
"""The hop lane: the fleet's nested trace, flattened into the steps the page draws.

Every service of the fleet answers with the delegated token it received and the calls it made; a call that
reached its target carries that target's own trace. The lane walks this tree and writes one step per call: who
called whom, through which gateway, with or without the package, what the gateway or the target answered, and
the token that arrived.
"""

from __future__ import annotations

from typing import Any

# The gateway in front of each service of the fleet. A service that is not listed has none.
GATEWAYS = {"concierge": "iag-concierge", "customs": "iag-customs", "tracking": "iag-tracking"}
LABELS = {
    "console": "Console",
    "concierge": "Freight Concierge",
    "customs": "Customs Agent",
    "tracking": "Tracking MCP server",
    "partner-rates": "Partner rates service",
}
KINDS = {"concierge": "a2a-agent", "customs": "a2a-agent", "tracking": "mcp-server", "partner-rates": "partner"}

DELIVERED = "delivered"  # the token arrived at a service behind a gateway
REFUSED = "refused"  # the gateway answered 401 or 403
FAILED = "failed"  # anything else went wrong
KEPT = "kept"  # a target outside the gateways got no token
LEAKED = "leaked"  # a target outside the gateways got the token

_REFUSALS = (401, 403)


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
        "iss": received.get("iss"),
        "aud": received.get("aud"),
        "iat": _int(received.get("iat")),
        "exp": _int(received.get("exp")),
        # Newest hop first, as the token nests it.
        "chain": [{"sub": sub, "name": subjects.get(sub, sub)} for sub in chain],
        "error": received.get("error"),
    }


def _outcome(call: dict[str, Any], token: dict[str, Any], gateway: str | None) -> str:
    if not call.get("ok"):
        return REFUSED if _int(call.get("status")) in _REFUSALS else FAILED
    if gateway is None:
        return LEAKED if token["present"] else KEPT
    return DELIVERED


def _walk(service: str, node: dict[str, Any], subjects: dict[str, str], steps: list[dict[str, Any]]) -> None:
    for call in node.get("calls") or []:
        if not isinstance(call, dict):
            continue
        target = str(call.get("target", ""))
        gateway = GATEWAYS.get(target)
        child = call.get("hop") if isinstance(call.get("hop"), dict) else None
        token = token_card(child.get("received") if child else None, subjects)
        steps.append(
            {
                "n": len(steps) + 1,
                "from": service,
                "from_label": LABELS.get(service, service),
                "to": target,
                "to_label": LABELS.get(target, target),
                "to_kind": KINDS.get(target, "service"),
                "gateway": gateway,
                "protocol": call.get("protocol"),
                "mode": call.get("mode"),
                "outcome": _outcome(call, token, gateway),
                "status": _int(call.get("status")),
                "error": str(call.get("error") or ""),
                "reply": str(call.get("reply") or ""),
                "token": token,
            },
        )
        if child:
            _walk(target, child, subjects, steps)


def build(
    *,
    http_status: int | None,
    error: str,
    trace: dict[str, Any] | None,
    sent_token: bool,
    subjects: dict[str, str],
) -> list[dict[str, Any]]:
    """Write the lane of one request: the console's call to the entry gateway, then every call of the trace."""
    token = token_card(trace.get("received") if trace else None, subjects)
    if trace:
        outcome = DELIVERED
    elif http_status in _REFUSALS:
        outcome = REFUSED
    else:
        outcome = FAILED
    steps: list[dict[str, Any]] = [
        {
            "n": 1,
            "from": "console",
            "from_label": LABELS["console"],
            "to": "concierge",
            "to_label": LABELS["concierge"],
            "to_kind": KINDS["concierge"],
            "gateway": GATEWAYS["concierge"],
            "protocol": "a2a",
            # The first hop carries the person's own token; the delegated token is born at this gateway.
            "mode": "person-token" if sent_token else "no-token",
            "outcome": outcome,
            "status": http_status,
            "error": "" if trace else error,
            "reply": "",
            "token": token,
        },
    ]
    if trace:
        _walk("concierge", trace, subjects, steps)
    return steps


def summarize(steps: list[dict[str, Any]]) -> dict[str, Any]:
    """One line for the page: how far the token went, and where it stopped."""
    delivered = [step for step in steps if step["outcome"] == DELIVERED]
    last = steps[-1]
    depth = max((len(step["token"].get("chain") or []) for step in delivered), default=0)
    if last["outcome"] == DELIVERED:
        headline = f"The token reached {last['to_label']} with {depth} gateway{'s' if depth != 1 else ''} in its chain."
        tone = "good"
    elif last["outcome"] == KEPT:
        headline = f"{last['to_label']} is outside the gateways and got no token: the package kept it."
        tone = "good"
    elif last["outcome"] == LEAKED:
        headline = f"The token leaked to {last['to_label']}, a service outside the gateways."
        tone = "bad"
    elif last["outcome"] == REFUSED:
        who = last["gateway"] or last["to_label"]
        why = "no valid token arrived" if last["status"] == _REFUSALS[0] else "the policy does not allow this path"
        headline = f"{who} refused the call with HTTP {last['status']}: {why}."
        tone = "bad" if last["mode"] in ("plain", "no-token") else "warn"
    else:
        headline = f"The call to {last['to_label']} failed."
        tone = "bad"
    return {"headline": headline, "tone": tone, "depth": depth, "hops": len(delivered)}
