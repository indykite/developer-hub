# Copyright (c) 2026 IndyKite
"""The delegated token reaches every hop behind a gateway, and nothing else."""

import uuid

import httpx
import pytest
import rig


@pytest.fixture(scope="module")
def fleet():
    """Run the fleet behind stand-in gateways for the tests of this module."""
    running = rig.start()
    yield running
    running.stop()


def send(fleet, route, *, plain_at=(), token=rig.PERSON_TOKEN, shipment="KX-2210"):
    """Send one request to the entry gateway and return (http status, reply text, trace)."""
    request = {"route": route, "shipment": shipment, "plain_at": list(plain_at)}
    body = {
        "jsonrpc": "2.0",
        "id": "1",
        "method": "SendMessage",
        "params": {
            "message": {
                "role": "ROLE_USER",
                "messageId": uuid.uuid4().hex,
                "parts": [{"text": f"{route} {shipment}"}, {"data": request}],
            },
            "configuration": {"returnImmediately": False},
        },
    }
    headers = {"A2A-Version": "1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    response = httpx.post(f"{fleet.entry_url}/", json=body, headers=headers, timeout=60)
    if response.status_code != 200:
        return response.status_code, "", None
    task = response.json()["result"]["task"]
    assert task["status"]["state"] == "TASK_STATE_COMPLETED"
    parts = [part for artifact in task["artifacts"] for part in artifact["parts"]]
    text = " ".join(part["text"] for part in parts if "text" in part)
    trace = next((part["data"]["trace"] for part in parts if "data" in part), None)
    assert trace is not None, "the agent answered without a trace"
    return 200, text, trace


def test_the_token_reaches_the_mcp_server_with_both_gateways_in_its_chain(fleet):
    """The token reaches the MCP server with both gateways in its chain."""
    status, text, trace = send(fleet, "track")
    assert status == 200
    assert "KX-2210" in text
    assert trace["service"] == "concierge"
    assert trace["received"]["sub"] == rig.PERSON
    assert trace["received"]["chain"] == ["gw-concierge"]
    call = trace["calls"][0]
    assert (call["target"], call["protocol"], call["mode"], call["ok"]) == ("tracking", "mcp", "package", True)
    assert call["hop"]["service"] == "tracking"
    assert call["hop"]["received"]["sub"] == rig.PERSON
    assert call["hop"]["received"]["chain"] == ["gw-tracking", "gw-concierge"]


def test_the_chain_grows_by_one_gateway_on_every_hop(fleet):
    """The chain grows by one gateway on every hop."""
    status, text, trace = send(fleet, "customs")
    assert status == 200
    assert "commercial invoice missing" in text
    customs = trace["calls"][0]["hop"]
    assert customs["service"] == "customs"
    assert customs["received"]["chain"] == ["gw-customs", "gw-concierge"]
    tracking = customs["calls"][0]["hop"]
    assert tracking["received"]["chain"] == ["gw-tracking", "gw-customs", "gw-concierge"]
    assert tracking["received"]["sub"] == rig.PERSON


def test_without_the_package_the_next_gateway_refuses_the_call(fleet):
    """Without the package the next gateway refuses the call."""
    status, text, trace = send(fleet, "track", plain_at=["concierge"])
    assert status == 200
    call = trace["calls"][0]
    assert (call["mode"], call["ok"], call["status"]) == ("plain", False, 401)
    assert "hop" not in call
    assert "HTTP 401" in text


def test_a_plain_a2a_call_is_refused_too(fleet):
    """A plain A2A call is refused too."""
    _, _, trace = send(fleet, "customs", plain_at=["concierge"])
    call = trace["calls"][0]
    assert (call["protocol"], call["mode"], call["ok"], call["status"]) == ("a2a", "plain", False, 401)


def test_the_break_can_be_at_the_second_hop(fleet):
    """The break can be at the second hop."""
    _, _, trace = send(fleet, "customs", plain_at=["customs"])
    first = trace["calls"][0]
    assert first["ok"]
    second = first["hop"]["calls"][0]
    assert (second["mode"], second["ok"], second["status"]) == ("plain", False, 401)


def test_the_package_keeps_the_token_from_a_target_that_does_not_announce(fleet):
    """The package keeps the token from a target that does not announce."""
    _, _, trace = send(fleet, "rates")
    call = trace["calls"][0]
    assert (call["target"], call["mode"], call["ok"]) == ("partner-rates", "package", True)
    assert call["hop"]["received"] == {"present": False}


def test_a_plain_client_leaks_a_token_set_by_hand(fleet):
    """A plain client leaks a token set by hand."""
    _, _, trace = send(fleet, "rates", plain_at=["concierge"])
    leaked = trace["calls"][0]["hop"]["received"]
    assert leaked["present"]
    assert leaked["chain"] == ["gw-concierge"]


def test_the_entry_gateway_refuses_a_call_without_a_token(fleet):
    """The entry gateway refuses a call without a token."""
    status, _, _ = send(fleet, "track", token=None)
    assert status == 401
