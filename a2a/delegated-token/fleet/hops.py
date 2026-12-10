# Copyright (c) 2026 IndyKite
"""What every service of the fleet shares: reading the delegated token for display, and the three outbound calls.

Each call exists twice. `package` uses the clients of `indykite-delegated-token`: the token of the request being
handled goes to a target that announces the delegated token extension, and to no other. `plain` uses the SDKs'
own clients, as code written without the package would: nothing is sent to a gateway, which refuses the call, and a
header set by hand goes wherever the request goes.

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
from indykite_delegated_token import DELEGATED_TOKEN_HEADER, get_delegated_token
from indykite_delegated_token.client.a2a import DelegatedTokenInterceptor
from indykite_delegated_token.client.httpx2 import http_client
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

if TYPE_CHECKING:
    from indykite_delegated_token.client import ExtensionRegistry


@dataclass(frozen=True)
class Target:
    """A service this one calls: its name in the trace, and the URL the operator configured for it."""

    name: str
    url: str


PACKAGE = "package"
PLAIN = "plain"
CALL_TIMEOUT = 30.0
_ERROR_CHARS = 300


def token_view(token: str | None) -> dict[str, Any]:
    """Describe a delegated token without showing it: who it is for, who acts, and through which gateways."""
    if not token:
        return {"present": False}
    view: dict[str, Any] = {"present": True, "fingerprint": hashlib.sha256(token.encode()).hexdigest()[:12]}
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        view["error"] = "not a JWT"
        return view
    chain = []
    act = claims.get("act")
    while isinstance(act, dict):
        chain.append(str(act.get("sub", "")))
        act = act.get("act")
    view.update(
        sub=claims.get("sub"),
        iss=claims.get("iss"),
        aud=claims.get("aud"),
        iat=claims.get("iat"),
        exp=claims.get("exp"),
        # The newest hop first, as the token nests it: act.sub, act.act.sub, ...
        chain=chain,
    )
    return view


def received() -> dict[str, Any]:
    """Describe the delegated token of the request being handled, as `token_view` does."""
    return token_view(get_delegated_token())


def hop(service: str, kind: str, *, calls: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """One entry of the trace: a service, the token it received, and the calls it made with it."""
    return {"service": service, "kind": kind, "received": received(), "calls": calls or []}


def _flatten(exc: BaseException) -> list[BaseException]:
    """List the exceptions inside an exception group, or the exception itself, causes included."""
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


def _call(target: Target, protocol: str, mode: str) -> dict[str, Any]:
    made = {"target": target.name, "protocol": protocol, "url": target.url, "mode": mode}
    return {**made, "ok": True, "status": 200, "error": ""}


async def call_mcp_tool(
    target: Target,
    tool: str,
    arguments: dict[str, Any],
    *,
    mode: str,
    registry: ExtensionRegistry,
) -> dict[str, Any]:
    """Call a tool of the MCP server behind the gateway at `target.url`, and report what happened."""
    url = target.url
    call = _call(target, "mcp", mode)
    # The one line that differs: the package's client adds X-IK-Token for a target that announces the extension.
    client = http_client(registry=registry) if mode == PACKAGE else httpx2.AsyncClient()
    refused: list[int] = []

    async def note_refusal(response: httpx2.Response) -> None:
        if response.status_code >= httpx2.codes.BAD_REQUEST:
            refused.append(response.status_code)

    # The MCP client reports a refused request as a protocol error, without the HTTP status the gateway answered.
    client.event_hooks["response"].append(note_refusal)
    try:
        async with (
            client,
            streamable_http_client(url, http_client=client) as (read, write),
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
        answer = json.loads(text)
    except ValueError:
        answer = {"reply": text}
    return {**call, "reply": answer.get("reply", ""), "hop": answer.get("trace")}


def _same_origin(card_urls: list[str], url: str) -> bool:
    expected = urlsplit(url)
    return all((urlsplit(u).scheme, urlsplit(u).netloc) == (expected.scheme, expected.netloc) for u in card_urls)


async def ask_agent(
    target: Target,
    text: str,
    request: dict[str, Any],
    *,
    mode: str,
    allow_http: bool,
) -> dict[str, Any]:
    """Send a message to the A2A agent behind the gateway at `target.url`, and report what happened."""
    url = target.url
    call = _call(target, "a2a", mode)
    # The one line that differs: the interceptor adds X-IK-Token for an agent whose card lists the extension.
    interceptors = [DelegatedTokenInterceptor(allow_http=allow_http)] if mode == PACKAGE else []
    reply: list[str] = []
    trace = None
    try:
        async with httpx.AsyncClient(timeout=CALL_TIMEOUT) as http:
            card = await A2ACardResolver(http, url).get_agent_card()
            if not _same_origin([interface.url for interface in card.supported_interfaces], url):
                return {**call, "ok": False, "error": "the target's card lists an interface on another origin"}
            client = ClientFactory(ClientConfig(streaming=False, httpx_client=http)).create(
                card,
                interceptors=interceptors,
            )
            message = Message(
                role=ROLE_USER,
                message_id=str(uuid.uuid4()),
                parts=[new_text_part(text), new_data_part(request)],
            )
            # Without a configuration the gateway asks the agent to return at once, and the reply is a submitted
            # task: the answer and its trace would be missing.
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
                    reply.extend(part.text for part in artifact.parts if part.text)
                    for data in get_data_parts(artifact.parts):
                        if isinstance(data, dict) and "trace" in data:
                            trace = data["trace"]
    except Exception as exc:  # every failure of the call is reported, none is fatal
        return {**call, **describe_error(exc)}
    return {**call, "reply": "\n".join(reply), "hop": trace}


async def ask_partner(target: Target, *, mode: str, registry: ExtensionRegistry) -> dict[str, Any]:
    """Call a service that is not behind a gateway, with the token set by hand, and report whether it arrived.

    The header is set on purpose, as a developer in a hurry would. The package's client removes it, because the
    target does not announce the extension. A plain client sends it.
    """
    url = target.url
    call = _call(target, "http", mode)
    token = get_delegated_token()
    headers = {DELEGATED_TOKEN_HEADER: token} if token else {}
    client = http_client(registry=registry) if mode == PACKAGE else httpx2.AsyncClient()
    try:
        async with client:
            response = await client.get(url, headers=headers, timeout=CALL_TIMEOUT)
            response.raise_for_status()
            answer = response.json()
    except Exception as exc:  # every failure of the call is reported, none is fatal
        return {**call, **describe_error(exc)}
    return {**call, "reply": answer.get("reply", ""), "hop": answer.get("trace")}
