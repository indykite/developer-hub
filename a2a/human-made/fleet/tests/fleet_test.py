# Copyright (c) 2026 IndyKite
"""Every role against the running fleet: what a check finds, and what each person is given."""

import asyncio
import uuid

import authz
import catalogue_mcp
import front_desk
import httpx
import jwt
import marks
import pytest
import registry_mcp
import rig
from cryptography.hazmat.primitives.asymmetric import rsa

VERIFIED, CHANGED, REVOKED, UNSIGNED = "trk-42377", "trk-126666", "trk-54470", "trk-54033"
COOKIE_UNLICENSED = "trk-51006"


@pytest.fixture(scope="module")
def fleet():
    """Run the fleet behind stand-in gateways for the tests of this module."""
    running = rig.start()
    yield running
    running.stop()


def ask(fleet, who, **request):
    """Send one request to the entry gateway as a person and return (http status, reply text, result, trace)."""
    body = {
        "jsonrpc": "2.0",
        "id": "1",
        "method": "SendMessage",
        "params": {
            "message": {
                "role": "ROLE_USER",
                "messageId": uuid.uuid4().hex,
                "parts": [{"text": str(request.get("action"))}, {"data": request}],
            },
            "configuration": {"returnImmediately": False},
        },
    }
    headers = {"A2A-Version": "1.0"}
    if who:
        headers["Authorization"] = f"Bearer {rig.TOKENS[who]}"
    response = httpx.post(f"{fleet.entry_url}/", json=body, headers=headers, timeout=60)
    if response.status_code != 200:
        return response.status_code, "", None, None
    parts = [part for artifact in response.json()["result"]["task"]["artifacts"] for part in artifact["parts"]]
    text = " ".join(part["text"] for part in parts if "text" in part)
    data = next((part["data"] for part in parts if "data" in part), None)
    assert data is not None, "the agent answered without a result"
    return 200, text, data["result"], data["trace"]


def chain_of(trace, *path):
    """The gateways in the token a service down the path received, newest first."""
    node = trace
    for target in path:
        hops_to_target = [call["hop"] for call in node["calls"] if call["target"] == target]
        assert hops_to_target, f"no call to {target} in the trace"
        node = hops_to_target[0]
    return node["received"]["chain"]


@pytest.mark.parametrize(
    ("track", "outcome"),
    [(VERIFIED, marks.VERIFIED), (CHANGED, marks.CHANGED), (REVOKED, marks.NOT_TRUSTED), (UNSIGNED, marks.NOTHING)],
)
def test_a_check_has_four_outcomes(fleet, track, outcome):
    """A check has four outcomes."""
    _, text, result, _ = ask(fleet, "preston", action="check", file=f"{track}.mp3")
    assert result["outcome"] == outcome
    assert marks.HEADLINES[outcome] in text


def test_anyone_can_check_and_gets_the_evidence_not_the_private_data(fleet):
    """Anyone can check and gets the evidence, not the private data."""
    _, text, result, trace = ask(fleet, "preston", action="check", file=f"{VERIFIED}.mp3")
    assert (result["signature_valid"], result["audio_matches"], result["found_by"]) == (True, True, "mark")
    assert result["record"]["signer_name"] == "Millicent Contextsworth"
    assert "public_key" not in result["record"]
    assert "evidence" not in result
    assert "Signed by Millicent Contextsworth" in text
    assert chain_of(trace, "verifier", "registry") == ["gw-registry", "gw-verifier", "gw-front-desk"]


def test_a_changed_file_still_points_at_its_record(fleet):
    """A changed file still points at its record."""
    _, _, result, _ = ask(fleet, "preston", action="check", file=f"{CHANGED}.mp3")
    assert (result["signature_valid"], result["audio_matches"]) == (True, False)
    assert result["record"]["track"] == CHANGED


def test_the_creator_gets_everything_about_their_own_track(fleet):
    """The creator gets everything about their own track."""
    _, text, result, trace = ask(fleet, "millicent", action="open", track=VERIFIED)
    assert result["private"]["rights_contact"] == "millicent@contextsworth.com"
    assert (result["withheld"], bool(result["ticket"])) == ([], True)
    assert "full metadata" in text
    assert chain_of(trace, "catalogue") == ["gw-catalogue", "gw-front-desk"]


def test_a_listener_can_listen_gets_the_public_metadata_and_sees_what_was_withheld(fleet):
    """A listener can listen, gets the public metadata and sees what was withheld."""
    _, text, result, _ = ask(fleet, "preston", action="open", track=VERIFIED)
    assert result["track"]["title"] == "Night Owl"
    assert result["private"] is None
    assert httpx.get(f"{fleet.catalogue_url}/stream/{result['ticket']}", timeout=30).status_code == 200
    assert "royalty_split" in result["withheld"]
    assert "public metadata only" in text


def test_a_distributor_gets_the_private_data_only_when_the_track_was_licensed_to_them(fleet):
    """A distributor gets the private data only when the track was licensed to them; both can listen."""
    _, _, harbour, _ = ask(fleet, "vivienne", action="open", track=VERIFIED)
    _, _, lumen, _ = ask(fleet, "cornelius", action="open", track=VERIFIED)
    assert harbour["private"] is not None
    assert lumen["private"] is None
    assert harbour["ticket"]
    assert lumen["ticket"]


def test_a_creator_does_not_get_another_creator_s_private_data(fleet):
    """A creator does not get another creator's private data."""
    _, _, result, _ = ask(fleet, "millicent", action="open", track=COOKIE_UNLICENSED)
    assert result["private"] is None


def test_a_ticket_plays_the_track_and_a_forged_one_does_not(fleet):
    """A ticket plays the track and a forged one does not."""
    _, _, result, _ = ask(fleet, "millicent", action="open", track=VERIFIED)
    played = httpx.get(f"{fleet.catalogue_url}/stream/{result['ticket']}", timeout=30)
    assert (played.status_code, played.headers["content-type"]) == (200, "audio/mpeg")
    assert marks.split(played.content)[1] == "rec-42377"
    forged = result["ticket"][:-6] + "AAAAAA"
    assert httpx.get(f"{fleet.catalogue_url}/stream/{forged}", timeout=30).status_code == 403


def test_the_evidence_pack_at_ingest_is_for_the_licensed_distributor_only(fleet):
    """The evidence pack at ingest is for the licensed distributor only."""
    _, text, harbour, trace = ask(fleet, "vivienne", action="ingest", file=f"{VERIFIED}.mp3")
    assert harbour["outcome"] == marks.VERIFIED
    assert harbour["evidence"]["private"]["isrc_demo"].startswith("ZZ-HMD")
    assert harbour["evidence"]["file"]["mark"] == "rec-42377"
    assert "Evidence pack attached" in text
    assert chain_of(trace, "verifier", "catalogue") == ["gw-catalogue", "gw-verifier", "gw-front-desk"]
    _, text, lumen, _ = ask(fleet, "cornelius", action="ingest", file=f"{VERIFIED}.mp3")
    assert (lumen["outcome"], lumen["evidence"], lumen["evidence_refused"]) == (marks.VERIFIED, None, True)
    assert "not released" in text


def test_only_the_creator_can_sign_and_the_signed_file_is_then_found_by_its_fingerprint(fleet):
    """Only the creator can sign, and the signed file is then found by its fingerprint."""
    _, text, refused, _ = ask(fleet, "cookie", action="sign", track=UNSIGNED)
    assert refused["ok"] is False
    assert "not allowed" in text
    _, _, before, _ = ask(fleet, "preston", action="check", file=f"{UNSIGNED}.mp3")
    assert before["outcome"] == marks.NOTHING
    _, text, signed, _ = ask(fleet, "millicent", action="sign", track=UNSIGNED)
    assert signed["signed"] is True
    assert "signed and registered" in text
    _, _, after, _ = ask(fleet, "preston", action="check", file=f"{UNSIGNED}.mp3")
    assert (after["outcome"], after["found_by"]) == (marks.VERIFIED, "fingerprint")
    _, _, again, _ = ask(fleet, "millicent", action="sign", track=UNSIGNED)
    assert (again["signed"], again["reason"]) == (False, "this recording is already signed")


def test_the_list_says_what_each_person_may_do(fleet):
    """The list says what each person may do."""
    _, text, result, _ = ask(fleet, "vivienne", action="list")
    may = {t["id"]: t["can"] for t in result["tracks"]}
    assert len(may) == 12
    assert sum(can["CAN_VIEW_METADATA"] for can in may.values()) == 6
    assert all(can["CAN_LISTEN"] for can in may.values())
    assert "12 tracks" in text
    _, _, listener, _ = ask(fleet, "preston", action="list")
    assert all(t["can"]["CAN_LISTEN"] for t in listener["tracks"])
    assert not any(t["can"]["CAN_VIEW_METADATA"] for t in listener["tracks"])


def test_a_file_that_does_not_exist_or_escapes_the_folder_is_not_read(fleet):
    """A file that does not exist or escapes the folder is not read."""
    for name in ("nope.mp3", "../catalogue/tracks.json"):
        _, _, result, _ = ask(fleet, "preston", action="check", file=name)
        assert result["known"] is False


def test_the_entry_gateway_refuses_a_call_without_a_token(fleet):
    """The entry gateway refuses a call without a token."""
    status, _, _, _ = ask(fleet, None, action="list")
    assert status == 401


def test_the_cards_publish_what_each_skill_is_for(fleet):
    """The cards publish what each skill is for."""
    card = httpx.get(f"{fleet.entry_url}/.well-known/agent-card.json", timeout=30).json()
    mapped = {s["id"]: [a["name"] for a in s["x-coaz-mappings"][0]["action"]] for s in card["skills"]}
    assert mapped["check-file"] == ["CAN_VERIFY", "CAN_VIEW_PUBLIC_RECORD"]
    assert mapped["sign-master"] == ["CAN_SIGN", "CAN_GRANT"]
    assert card["skills"][0]["x-coaz-mappings"][0]["resource"] == [{"type": "Track"}]


@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("Who signed this recording?", "check"),
        ("Who signed the track trk-42377?", "check"),
        ("Is this file a verified recording?", "check"),
        ("Can I listen to the track trk-42377?", "open"),
        ("Show me the metadata of the track trk-42377.", "open"),
        ("Can I get the evidence for the track trk-42377?", "ingest"),
        ("Can I sign the track trk-54033?", "sign"),
        ("Please design a cover", "open"),
        ("List the catalogue", "list"),
        ("Which tracks can I view the metadata of?", "list"),
    ],
)
def test_the_words_of_a_request_are_read_as_whole_words(text, action):
    """A question about a signature is a check, and "listen" is not "list"."""
    assert front_desk.action_of({}, text) == action


def test_a_named_action_wins_over_the_words():
    """The action a request names is taken, whatever its words say."""
    assert front_desk.action_of({"action": "open"}, "sign this") == "open"


def test_a_file_whose_record_was_revoked_is_not_signed_again(fleet):
    """A file that names a revoked record is refused, and a check keeps finding that record."""
    _, text, result, _ = ask(fleet, "cookie", action="sign", track=REVOKED)
    assert result["signed"] is False
    assert "needs a new master" in text
    assert result["record"]["status"] == "revoked"
    _, _, checked, _ = ask(fleet, "preston", action="check", file=f"{REVOKED}.mp3")
    assert checked["outcome"] == marks.NOT_TRUSTED


def test_an_opened_track_says_where_each_part_of_its_metadata_came_from(fleet):
    """The private metadata names its own source, and none when it was withheld."""
    _, _, own, _ = ask(fleet, "millicent", action="open", track=VERIFIED)
    assert (own["source"], own["private_source"]) == ("file", "file")
    _, _, other, _ = ask(fleet, "preston", action="open", track=VERIFIED)
    assert (other["private"], other["private_source"]) == (None, None)


@pytest.mark.parametrize(
    ("request_data", "text", "target"),
    [
        ({}, "Can I listen to the track trk-42377?", ("trk-42377", "trk-42377.mp3")),
        ({}, "Who signed the track TRK-42377?", ("trk-42377", "trk-42377.mp3")),
        ({}, "Check trk-54033.mp3 please", ("trk-54033", "trk-54033.mp3")),
        ({"track": "trk-1"}, "open trk-2", ("trk-1", "trk-1.mp3")),
        ({}, "Is this file a verified recording?", ("", "")),
    ],
)
def test_the_track_and_the_file_are_read_from_the_text_when_the_request_names_none(request_data, text, target):
    """A request in words alone still says which track and file it is about."""
    assert front_desk.target_of(request_data, text) == target


def test_a_question_in_words_alone_opens_the_track_it_names(fleet):
    """A text-only message, as the card's examples are, reaches the catalogue with the track."""
    _, _, result, _ = ask(fleet, "preston", action="Can I listen to the track trk-42377?")
    assert (result["action"], result["track"]["id"]) == ("open", VERIFIED)


def test_the_catalogue_refuses_an_empty_ticket_key():
    """An empty key would let anyone write a ticket."""
    with pytest.raises(ValueError, match="STREAM_TICKET_KEY"):
        catalogue_mcp.configure(None, None, b"")


def test_the_platform_is_asked_over_one_client_a_few_questions_at_a_time():
    """Many decisions share one client, and no more are in flight than the bound."""
    seen = {"now": 0, "most": 0, "calls": 0}

    async def platform(_request):
        seen["now"] += 1
        seen["calls"] += 1
        seen["most"] = max(seen["most"], seen["now"])
        await asyncio.sleep(0.01)
        seen["now"] -= 1
        return httpx.Response(200, json={"decision": True})

    async def many():
        asking = authz.PlatformAuthorizer("https://x", "k", concurrency=3, transport=httpx.MockTransport(platform))
        return await asyncio.gather(*(authz.decide(asking, "p", f"trk-{n}", ["A", "B", "C"]) for n in range(12)))

    answers = asyncio.run(many())
    assert all(all(can.values()) for can in answers)
    assert (seen["calls"], seen["most"]) == (36, 3)


def call_registry(fleet, token):
    """Call the registry itself, past its gateway, with a delegated token; return the HTTP status."""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "sign_master", "arguments": {}}}
    headers = {"X-IK-Token": token, "Accept": "application/json, text/event-stream"}
    return httpx.post(f"{fleet.registry_url}/mcp", json=body, headers=headers, timeout=30).status_code


def forged(key, **changed):
    """A token naming a creator, signed with `key`."""
    claims = {"sub": rig.PEOPLE["millicent"], "iss": rig.ISSUER, "aud": rig.AUDIENCE, "exp": 4102444800, **changed}
    return jwt.encode(claims, key, algorithm="RS256")


def test_a_service_refuses_a_token_the_token_service_did_not_sign(fleet):
    """A caller that reaches a service past its gateway cannot name a person with a token of its own."""
    own_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert call_registry(fleet, forged(own_key)) == 401
    assert call_registry(fleet, jwt.encode({"sub": rig.PEOPLE["millicent"]}, "", algorithm="none")) == 401
    assert call_registry(fleet, "not-a-token") == 401


@pytest.mark.parametrize("changed", [{"iss": "https://elsewhere"}, {"aud": "others"}, {"exp": 1}])
def test_a_service_refuses_a_signed_token_that_is_not_for_it(fleet, changed):
    """The right key is not enough: the issuer, the audience and the expiry are checked too."""
    assert call_registry(fleet, forged(rig.SIGNING_KEY, **changed)) == 401
    assert call_registry(fleet, forged(rig.SIGNING_KEY)) != 401


def test_a_mark_the_registry_does_not_know_falls_back_to_the_fingerprint(fleet):
    """A file whose mark names an unknown record is still found by its audio."""
    records = registry_mcp.State.records
    named = next(key for key, record in records.items() if record["track"] == VERIFIED)
    records["rec-elsewhere"] = records.pop(named)
    try:
        _, _, result, _ = ask(fleet, "preston", action="check", file=f"{VERIFIED}.mp3")
    finally:
        records[named] = records.pop("rec-elsewhere")
    assert (result["mark"], result["found_by"], result["outcome"]) == (named, "fingerprint", marks.VERIFIED)
