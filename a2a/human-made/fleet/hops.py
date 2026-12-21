# Copyright (c) 2026 IndyKite
"""What every service of the fleet shares: the delegated token of the request, and the calls to the next hop.

The gateway in front of a service sends the delegated token of the workflow in `X-IK-Token`. The token names the
person the workflow runs for, and every gateway the request went through. A service reads the person from it, and
hands it on to the next gateway with the clients of `indykite-delegated-token`.

A service never shows the token itself. It reports the claims, which are not secret, and a fingerprint.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx
import httpx2
import jwt
from a2a.client import A2ACardResolver, ClientConfig, ClientFactory
from a2a.helpers import get_data_parts, new_data_part, new_text_part
from a2a.types.a2a_pb2 import ROLE_USER, Message, SendMessageConfiguration, SendMessageRequest, TaskState
from indykite_delegated_token import get_delegated_token
from indykite_delegated_token.client.a2a import DelegatedTokenInterceptor
from indykite_delegated_token.client.httpx2 import http_client
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

if TYPE_CHECKING:
    from indykite_delegated_token.client import ExtensionRegistry

CALL_TIMEOUT = 30.0
_ERROR_CHARS = 300
FORBIDDEN = 403


@dataclass(frozen=True)
class Target:
    """A service this one calls: its name in the trace, and the URL the operator configured for it."""

    name: str
    url: str


def claims() -> dict[str, Any]:
    """Read the claims of the delegated token of the request being handled; empty without one.

    The token was checked before the request got here (see tokens.py), so its claims are only read.
    """
    token = get_delegated_token()
    if not token:
        return {}
    try:
        return jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return {}


def person() -> str:
    """Name the person the workflow runs for: the subject of the delegated token."""
    return str(claims().get("sub") or "")


def received() -> dict[str, Any]:
    """Describe the delegated token of the request without showing it."""
    token = get_delegated_token()
    if not token:
        return {"present": False}
    found = claims()
    chain = []
    act = found.get("act")
    while isinstance(act, dict):
        chain.append(str(act.get("sub", "")))
        act = act.get("act")
    return {
        "present": True,
        "fingerprint": hashlib.sha256(token.encode()).hexdigest()[:12],
        "sub": found.get("sub"),
        "iss": found.get("iss"),
        "aud": found.get("aud"),
        "exp": found.get("exp"),
        # The newest hop first, as the token nests it.
        "chain": chain,
    }


def hop(service: str, kind: str, *, calls: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Write one entry of the trace: a service, the token it received, and the calls it made with it."""
    return {"service": service, "kind": kind, "received": received(), "calls": calls or []}


def answer(service: str, kind: str, result: dict[str, Any], *, calls: list[dict[str, Any]] | None = None) -> str:
    """Write what a tool answers: its result, and the trace of this hop."""
    return json.dumps({"result": result, "trace": hop(service, kind, calls=calls)})


def refusal(service: str, kind: str, action: str, track: str) -> str:
    """Write the answer of a tool the person may not use on this track."""
    error = {"code": "forbidden", "action": action, "track": track}
    return json.dumps({"error": error, "trace": hop(service, kind)})


def _flatten(exc: BaseException) -> list[BaseException]:
    """List an exception with its causes, and the members of a group."""
    if isinstance(exc, BaseExceptionGroup):
        return [inner for sub in exc.exceptions for inner in _flatten(sub)]
    chain = [exc]
    if exc.__cause__ is not None:
        chain.extend(_flatten(exc.__cause__))
    return chain


def describe_error(exc: BaseException) -> dict[str, Any]:
    """Report the HTTP status a failed call ended with, when one of its exceptions carries it, and a short text."""
    status = None
    texts = []
    for inner in _flatten(exc):
        response = getattr(inner, "response", None)
        code = getattr(response, "status_code", None) or getattr(inner, "status_code", None)
        if isinstance(code, int) and status is None:
            status = code
        texts.append(f"{type(inner).__name__}: {inner}")
    return {"ok": False, "status": status, "error": " | ".join(texts)[:_ERROR_CHARS]}


def _call(target: Target, protocol: str, what: str) -> dict[str, Any]:
    """Start the trace entry of one call, as delivered until something says otherwise."""
    made = {"target": target.name, "protocol": protocol, "url": target.url, "what": what}
    return {**made, "ok": True, "status": 200, "error": ""}


async def call_mcp_tool(
    target: Target,
    tool: str,
    arguments: dict[str, Any],
    *,
    registry: ExtensionRegistry,
) -> dict[str, Any]:
    """Call a tool of the MCP server behind the gateway at `target.url`, and report what happened."""
    call = _call(target, "mcp", tool)
    client = http_client(registry=registry)
    refused: list[int] = []

    async def note_refusal(response: httpx2.Response) -> None:
        """Keep the HTTP status of an answer that is an error."""
        if response.status_code >= httpx2.codes.BAD_REQUEST:
            refused.append(response.status_code)

    # The MCP client reports a refused request as a protocol error, without the HTTP status the gateway answered.
    client.event_hooks["response"].append(note_refusal)
    try:
        async with (
            client,
            streamable_http_client(target.url, http_client=client) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            result = await session.call_tool(tool, arguments)
    except Exception as exc:  # every failure of the call is reported, none is fatal
        failure = describe_error(exc)
        return {**call, **failure, "status": failure["status"] or (refused[0] if refused else None)}
    text = "\n".join(getattr(content, "text", "") for content in result.content)
    if result.is_error:
        return {**call, "ok": False, "error": text[:_ERROR_CHARS]}
    try:
        told = json.loads(text)
    except ValueError:
        return {**call, "ok": False, "error": "the tool answered something that is not JSON"}
    if told.get("error"):
        # The server refused for this person: the token arrived, the policy said no.
        return {**call, "ok": False, "status": FORBIDDEN, "error": json.dumps(told["error"]), "hop": told.get("trace")}
    return {**call, "result": told.get("result"), "hop": told.get("trace")}


def _same_origin(card_urls: list[str], url: str) -> bool:
    """Say whether every URL of a card is on the origin the card was read from."""
    expected = urlsplit(url)
    return all((urlsplit(u).scheme, urlsplit(u).netloc) == (expected.scheme, expected.netloc) for u in card_urls)


async def ask_agent(target: Target, text: str, request: dict[str, Any], *, allow_http: bool) -> dict[str, Any]:
    """Send a message to the A2A agent behind the gateway at `target.url`, and report what happened."""
    call = _call(target, "a2a", str(request.get("action", "")))
    result = None
    trace = None
    try:
        async with httpx.AsyncClient(timeout=CALL_TIMEOUT) as http:
            card = await A2ACardResolver(http, target.url).get_agent_card()
            if not _same_origin([interface.url for interface in card.supported_interfaces], target.url):
                return {**call, "ok": False, "error": "the target's card lists an interface on another origin"}
            client = ClientFactory(ClientConfig(streaming=False, httpx_client=http)).create(
                card,
                interceptors=[DelegatedTokenInterceptor(allow_http=allow_http)],
            )
            message = Message(
                role=ROLE_USER,
                message_id=str(uuid.uuid4()),
                parts=[new_text_part(text), new_data_part(request)],
            )
            # Without a configuration the gateway asks the agent to return at once: the answer would be missing.
            outgoing = SendMessageRequest(
                message=message,
                configuration=SendMessageConfiguration(return_immediately=False),
            )
            async for response in client.send_message(outgoing):
                if not response.HasField("task"):
                    continue
                if response.task.status.state != TaskState.TASK_STATE_COMPLETED:
                    state = TaskState.Name(response.task.status.state)
                    return {**call, "ok": False, "error": f"the target's task ended in {state}"}
                for artifact in response.task.artifacts:
                    for data in get_data_parts(artifact.parts):
                        if isinstance(data, dict) and "trace" in data:
                            result, trace = data.get("result"), data["trace"]
    except Exception as exc:  # every failure of the call is reported, none is fatal
        return {**call, **describe_error(exc)}
    return {**call, "result": result, "hop": trace}
