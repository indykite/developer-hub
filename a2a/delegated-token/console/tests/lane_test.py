# Copyright (c) 2026 IndyKite
from app import lane

SUBJECTS = {"c1@clients": "iag-concierge", "c2@clients": "iag-customs", "c3@clients": "iag-tracking"}


def token(*chain):
    """A token as a service reports it, with the given chain, newest gateway first."""
    return {"present": True, "fingerprint": "abc", "sub": "auth0|1", "exp": 1796665288.0, "chain": list(chain)}


def call(target, *, mode="package", ok=True, status=200.0, hop=None, protocol="mcp"):
    """One call of a trace, as the fleet reports it."""
    made = {"target": target, "protocol": protocol, "mode": mode, "ok": ok, "status": status, "error": "", "reply": "r"}
    if hop is not None:
        made["hop"] = hop
    return made


def node(received, *calls):
    """One service of a trace: the token it received and the calls it made."""
    return {"service": "x", "kind": "x", "received": received, "calls": list(calls)}


def build(trace, *, http_status=200, error="", sent_token=True):
    """Build the lane for a trace with the test's gateway names."""
    return lane.build(http_status=http_status, error=error, trace=trace, sent_token=sent_token, subjects=SUBJECTS)


def test_three_hops_become_three_steps_with_a_growing_named_chain():
    """Three hops become three steps with a growing named chain."""
    tracking = node(token("c3@clients", "c2@clients", "c1@clients"))
    customs = node(token("c2@clients", "c1@clients"), call("tracking", hop=tracking))
    steps = build(node(token("c1@clients"), call("customs", hop=customs, protocol="a2a")))
    assert [(s["from"], s["to"], s["gateway"], s["outcome"]) for s in steps] == [
        ("console", "concierge", "iag-concierge", "delivered"),
        ("concierge", "customs", "iag-customs", "delivered"),
        ("customs", "tracking", "iag-tracking", "delivered"),
    ]
    assert [c["name"] for c in steps[2]["token"]["chain"]] == ["iag-tracking", "iag-customs", "iag-concierge"]
    assert steps[2]["token"]["exp"] == 1796665288
    assert steps[2]["status"] == 200
    summary = lane.summarize(steps)
    assert (summary["tone"], summary["depth"], summary["hops"]) == ("good", 3, 3)


def test_a_call_without_the_package_is_refused_at_the_next_gateway():
    """A call without the package is refused at the next gateway."""
    steps = build(node(token("c1@clients"), call("tracking", mode="plain", ok=False, status=401.0)))
    assert (steps[1]["outcome"], steps[1]["status"], steps[1]["token"]) == ("refused", 401, {"present": False})
    summary = lane.summarize(steps)
    assert summary["tone"] == "bad"
    assert "iag-tracking refused the call with HTTP 401" in summary["headline"]


def test_a_refusal_by_policy_is_a_warning_not_a_broken_chain():
    """A refusal by policy is a warning not a broken chain."""
    steps = build(node(token("c1@clients"), call("customs", ok=False, status=403.0, protocol="a2a")))
    summary = lane.summarize(steps)
    assert (steps[1]["outcome"], summary["tone"]) == ("refused", "warn")
    assert "policy" in summary["headline"]


def test_a_partner_without_a_gateway_keeps_or_leaks():
    """A partner without a gateway keeps or leaks."""
    kept = build(node(token("c1@clients"), call("partner-rates", hop=node({"present": False}), protocol="http")))
    assert (kept[1]["gateway"], kept[1]["outcome"]) == (None, "kept")
    assert lane.summarize(kept)["tone"] == "good"
    leaked = build(
        node(token("c1@clients"), call("partner-rates", mode="plain", hop=node(token("c1@clients")), protocol="http")),
    )
    assert leaked[1]["outcome"] == "leaked"
    assert lane.summarize(leaked)["tone"] == "bad"


def test_the_entry_gateway_refusing_is_the_only_step():
    """The entry gateway refusing is the only step."""
    steps = build(None, http_status=401, error="missing bearer token", sent_token=False)
    assert len(steps) == 1
    assert (steps[0]["outcome"], steps[0]["mode"], steps[0]["error"]) == ("refused", "no-token", "missing bearer token")
    assert lane.summarize(steps)["tone"] == "bad"


def test_an_unknown_gateway_subject_is_shown_as_it_is():
    """An unknown gateway subject is shown as it is."""
    steps = build(node(token("other@clients")))
    assert steps[0]["token"]["chain"] == [{"sub": "other@clients", "name": "other@clients"}]
