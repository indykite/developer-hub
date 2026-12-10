# Copyright (c) 2026 IndyKite
from app import gateway


def answer(status):
    return gateway.Answer(url="http://gw/", http_status=status)


def test_the_body_carries_the_text_and_the_request_and_waits_for_the_task():
    body = gateway.build_body(text="hi", request={"route": "track"}, message_id="m1")
    assert body["method"] == "SendMessage"
    assert body["params"]["message"]["parts"] == [{"text": "hi"}, {"data": {"route": "track"}}]
    assert body["params"]["configuration"] == {"returnImmediately": False}


def test_a_task_gives_the_reply_and_the_trace():
    trace = {"service": "concierge", "calls": []}
    task = {
        "status": {"state": "TASK_STATE_COMPLETED"},
        "artifacts": [{"parts": [{"text": "ok"}, {"data": {"trace": trace}}]}],
    }
    for result in ({"task": task}, task):
        read = gateway.read(answer(200), {"result": result}, "")
        assert (read.reply, read.trace, read.error) == ("ok", trace, "")


def test_a_refusal_gives_the_gateway_s_text():
    assert gateway.read(answer(401), {"message": "missing bearer token"}, "").error == "missing bearer token"
    assert (
        gateway.read(answer(403), {"error": {"code": -31403, "message": "not authorized"}}, "").error
        == "not authorized"
    )
    assert gateway.read(answer(502), None, "bad gateway").error == "bad gateway"


def test_a_task_without_a_trace_is_an_error():
    read = gateway.read(
        answer(200),
        {"result": {"task": {"status": {"state": "TASK_STATE_FAILED"}, "artifacts": []}}},
        "",
    )
    assert read.trace is None
    assert "TASK_STATE_FAILED" in read.error
