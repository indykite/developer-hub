# Copyright (c) 2026 IndyKite
"""The console's call to the fleet: an A2A SendMessage to the gateway of the entry agent."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import httpx

A2A_VERSION = "1.0"
_BODY_CHARS = 400


@dataclass
class Answer:
    """What came back from the entry gateway for one request."""

    url: str
    http_status: int | None = None
    latency_ms: int = 0
    reply: str = ""
    trace: dict[str, Any] | None = None
    # What the agent answered: the outcome of a check, a track, a list.
    result: dict[str, Any] | None = None
    error: str = ""
    # Set when the gateway refused the message at the intent step, with the Intent Agent's reason.
    intent_error: str = ""
    headers_sent: dict[str, str] = field(default_factory=dict)


def build_body(*, text: str, request: dict[str, Any], message_id: str) -> dict[str, Any]:
    """Build the JSON-RPC envelope: the text for a reader, and the request as a data part for the agent."""
    return {
        "jsonrpc": "2.0",
        "id": message_id,
        "method": "SendMessage",
        "params": {
            "message": {"role": "ROLE_USER", "messageId": message_id, "parts": [{"text": text}, {"data": request}]},
            # Without a configuration the gateway asks the agent to return at once, and the reply is a submitted task.
            "configuration": {"returnImmediately": False},
        },
    }


def _error_text(envelope: object, body: str) -> str:
    """Read the reason out of an error answer, whatever shape it has."""
    if isinstance(envelope, dict):
        error = envelope.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error)
        for key in ("message", "error", "detail"):
            if envelope.get(key):
                return str(envelope[key])
    return body[:_BODY_CHARS]


def _intent_refusal(result: dict[str, Any]) -> str:
    """Return the reason of a message the gateway answered in place of the agent, when it refused the intent."""
    message = result.get("message") if isinstance(result.get("message"), dict) else result
    metadata = message.get("metadata") if isinstance(message, dict) else None
    refusal = metadata.get("intent_error") if isinstance(metadata, dict) else None
    if not refusal:
        return ""
    if isinstance(refusal, dict):
        return str(refusal.get("reason") or refusal.get("error") or "no intent was found in the prompt")
    return str(refusal)


def read(answer: Answer, envelope: object, body: str) -> Answer:
    """Fill the answer from the gateway's response: the agent's reply and trace, or the refusal."""
    result = envelope.get("result") if isinstance(envelope, dict) else None
    if answer.http_status != httpx.codes.OK or not isinstance(result, dict):
        answer.error = _error_text(envelope, body) or "the gateway answered without a result"
        return answer
    refused = _intent_refusal(result)
    if refused:
        # The gateway answered the person itself: the Intent Agent found no intent in the prompt.
        answer.intent_error = refused
        answer.error = refused
        return answer
    task = result.get("task") if isinstance(result.get("task"), dict) else result
    texts = []
    for artifact in task.get("artifacts") or []:
        for part in artifact.get("parts") or []:
            if not isinstance(part, dict):
                continue
            if part.get("text"):
                texts.append(str(part["text"]))
            data = part.get("data")
            if isinstance(data, dict) and isinstance(data.get("trace"), dict):
                answer.trace = data["trace"]
                answer.result = data.get("result") if isinstance(data.get("result"), dict) else None
    answer.reply = " ".join(texts)
    if answer.trace is None:
        state = (task.get("status") or {}).get("state", "no task")
        answer.error = f"the agent's answer carries no trace ({state})"
    return answer


async def send(
    client: httpx.AsyncClient,
    url: str,
    body: dict[str, Any],
    *,
    bearer: str | None,
) -> Answer:
    """Send one request to the entry gateway, with the person's token as Bearer when there is one."""
    request_id = str(body["id"])
    headers = {"Content-Type": "application/json", "A2A-Version": A2A_VERSION, "X-Request-ID": request_id}
    shown = dict(headers)
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
        shown["Authorization"] = f"Bearer {bearer[:12]}…"
    answer = Answer(url=url, headers_sent=shown)
    started = time.perf_counter()
    try:
        response = await client.post(url, json=body, headers=headers)
    except httpx.HTTPError as exc:
        answer.latency_ms = int((time.perf_counter() - started) * 1000)
        answer.error = f"the gateway is unreachable: {type(exc).__name__}"
        return answer
    answer.latency_ms = int((time.perf_counter() - started) * 1000)
    answer.http_status = response.status_code
    try:
        envelope = response.json()
    except ValueError:
        envelope = None
    return read(answer, envelope, response.text)
