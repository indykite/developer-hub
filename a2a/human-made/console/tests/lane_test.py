# Copyright (c) 2026 IndyKite
from app import gateway, lane
from app.main import intent_of

SUBJECTS = {"c1@clients": "iag-front-desk", "c2@clients": "iag-verifier", "c3@clients": "iag-registry"}


def token(*chain):
    """A token as a service reports it, with the given chain, newest gateway first."""
    return {"present": True, "fingerprint": "abc", "sub": "auth0|1", "exp": 1796665288.0, "chain": list(chain)}


def call(target, *, ok=True, status=200.0, hop=None, protocol="mcp", what="tool"):
    """One call of a trace, as the fleet reports it."""
    made = {"target": target, "protocol": protocol, "what": what, "ok": ok, "status": status, "error": ""}
    if hop is not None:
        made["hop"] = hop
    return made


def node(received, *calls):
    """One service of a trace: the token it received and the calls it made."""
    return {"service": "x", "kind": "x", "received": received, "calls": list(calls)}


def build(trace, *, http_status=200, error="", intent_refused=False):
    """Build the lane for a trace with the test's gateway names."""
    return lane.build(
        http_status=http_status,
        error=error,
        trace=trace,
        intent_refused=intent_refused,
        subjects=SUBJECTS,
    )


def test_a_check_is_three_steps_with_a_growing_named_chain():
    """A check is three steps with a growing named chain."""
    registry = node(token("c3@clients", "c2@clients", "c1@clients"))
    verifier = node(token("c2@clients", "c1@clients"), call("registry", hop=registry, what="get_record"))
    steps = build(node(token("c1@clients"), call("verifier", hop=verifier, protocol="a2a", what="check")))
    assert [(s["n"], s["from"], s["to"], s["gateway"], s["outcome"]) for s in steps] == [
        (1, "console", "front-desk", "iag-front-desk", "delivered"),
        (2, "front-desk", "verifier", "iag-verifier", "delivered"),
        (3, "verifier", "registry", "iag-registry", "delivered"),
    ]
    assert [c["name"] for c in steps[2]["token"]["chain"]] == ["iag-registry", "iag-verifier", "iag-front-desk"]
    assert (steps[2]["status"], steps[2]["what"]) == (200, "get_record")


def test_a_service_s_own_no_is_told_from_a_gateway_s():
    """A service's own no is told from a gateway's: the service answered, with its trace."""
    served = build(node(token("c1@clients"), call("catalogue", ok=False, status=403.0, hop=node(token("x")))))
    gated = build(node(token("c1@clients"), call("catalogue", ok=False, status=403.0)))
    assert (served[1]["outcome"], served[1]["refused_by"]) == ("refused", "service")
    assert (gated[1]["outcome"], gated[1]["refused_by"]) == ("refused", "gateway")


def test_a_branching_request_keeps_both_branches():
    """A branching request keeps both branches: the verifier asks the registry and the catalogue."""
    verifier = node(
        token("c2@clients"),
        call("registry", hop=node(token("c3@clients"))),
        call("catalogue", ok=False, status=403.0),
    )
    steps = build(node(token("c1@clients"), call("verifier", hop=verifier, protocol="a2a")))
    assert [(s["from"], s["to"], s["outcome"]) for s in steps[2:]] == [
        ("verifier", "registry", "delivered"),
        ("verifier", "catalogue", "refused"),
    ]


def test_the_entry_gateway_refusing_is_the_only_step():
    """The entry gateway refusing is the only step, and an intent refusal says so."""
    door = build(None, http_status=401, error="missing bearer token")
    assert (len(door), door[0]["outcome"], door[0]["refused_by"]) == (1, "refused", "gateway")
    intent = build(None, http_status=200, error="no intent", intent_refused=True)
    assert (intent[0]["outcome"], intent[0]["refused_by"], intent[0]["error"]) == ("refused", "intent", "no intent")


def test_the_gateway_s_answers_are_read():
    """The gateway's answers are read: a task with a result, a refusal, an intent refusal."""
    trace = {"service": "front-desk", "calls": []}
    parts = [{"text": "ok"}, {"data": {"result": {"action": "open"}, "trace": trace}}]
    task = {"status": {"state": "TASK_STATE_COMPLETED"}, "artifacts": [{"parts": parts}]}
    read = gateway.read(gateway.Answer(url="u", http_status=200), {"result": {"task": task}}, "")
    assert (read.reply, read.result, read.trace) == ("ok", {"action": "open"}, trace)
    refused = gateway.read(gateway.Answer(url="u", http_status=401), {"message": "missing bearer token"}, "")
    assert refused.error == "missing bearer token"
    message = {
        "message": {"parts": [{"text": "I could not tell"}], "metadata": {"intent_error": {"reason": "no intent"}}},
    }
    unclear = gateway.read(gateway.Answer(url="u", http_status=200), {"result": message}, "")
    assert (unclear.intent_error, unclear.trace) == ("no intent", None)


def test_the_intent_is_found_in_the_intent_agent_s_record():
    """The intent is found in the Intent Agent's record."""
    evaluations = [{"action": {"name": "CAN_VERIFY"}, "resource": {"type": "Track", "id": "trk-1"}}]
    records = [
        {"source": "agent-gateway", "record": {"decision": "AUTHORIZED"}},
        {"source": "intent-agent", "record": {"outcome": "success", "prompt": "p", "evaluations": evaluations}},
    ]
    assert intent_of(records) == {"outcome": "success", "prompt": "p", "evaluations": evaluations, "reason": ""}
    assert intent_of(records[:1]) is None
