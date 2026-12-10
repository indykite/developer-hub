# Copyright (c) 2026 IndyKite
"""An A2A agent of the freight desk, behind an Agent Gateway, that hands work on with the delegated token.

The gateway in front of the agent sends the delegated token of the workflow in `X-IK-Token`. The ASGI middleware
of `indykite-delegated-token` makes it available to the executor, and the package's clients send it on to the next
gateway. The agent needs no model: a request names its route, so every run of the demo takes the same path.

Two agents run from this file, told apart by AGENT_ID:

    concierge   the entry agent. Route `track` calls the tracking MCP server, route `customs` asks the customs
                agent, route `rates` calls a partner service that is not behind a gateway.
    customs     asks the tracking MCP server for the customs status of a shipment.

A request is the data part `{"route": ..., "shipment": ..., "plain_at": [...]}` of the message. An agent named in
`plain_at` makes its outbound call without the package, to show what the next gateway answers then.

Environment:
    AGENT_ID                concierge or customs
    PUBLIC_URL              base URL of this agent in its card (default http://localhost:<PORT>)
    TRACKING_MCP_URL        MCP endpoint of the tracking server, through its gateway
    CUSTOMS_AGENT_URL       base URL of the customs agent, through its gateway (concierge only)
    PARTNER_URL             URL of the partner rates service, not behind a gateway (concierge only)
    ALLOW_HTTP              set to 1 to send the token over plain HTTP inside a private network
    HOST, PORT              where this agent listens (default 0.0.0.0:8000)
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import hops
import uvicorn
from a2a.helpers import get_data_parts, get_message_text, new_data_part, new_task, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types.a2a_pb2 import AgentCapabilities, AgentCard, AgentInterface, AgentSkill, Message, TaskState
from indykite_delegated_token.client import ExtensionRegistry
from indykite_delegated_token.server.asgi import DelegatedTokenASGIMiddleware
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import PlainTextResponse
from starlette.routing import Route

if TYPE_CHECKING:
    from a2a.server.events import EventQueue
    from starlette.requests import Request

logger = logging.getLogger("freight_agent")

CONCIERGE = "concierge"
CUSTOMS = "customs"
ROUTES = ("track", "customs", "rates")
_SHIPMENT = re.compile(r"\bKX-\d{4}\b", re.IGNORECASE)
DEFAULT_SHIPMENT = "KX-1042"


@dataclass(frozen=True)
class Config:
    """Who the agent is, where it is reachable, and the targets it calls. Targets come only from the operator."""

    agent_id: str
    public_url: str
    tracking_mcp_url: str
    customs_agent_url: str
    partner_url: str
    allow_http: bool

    @classmethod
    def from_env(cls) -> Config:
        """Read the configuration from the environment."""
        port = os.environ.get("PORT", "8000")
        agent_id = os.environ["AGENT_ID"]
        if agent_id not in (CONCIERGE, CUSTOMS):
            msg = f"AGENT_ID must be {CONCIERGE} or {CUSTOMS}, not {agent_id!r}"
            raise SystemExit(msg)
        return cls(
            agent_id=agent_id,
            public_url=os.environ.get("PUBLIC_URL", f"http://localhost:{port}").rstrip("/"),
            tracking_mcp_url=os.environ["TRACKING_MCP_URL"],
            customs_agent_url=os.environ.get("CUSTOMS_AGENT_URL", ""),
            partner_url=os.environ.get("PARTNER_URL", ""),
            allow_http=os.environ.get("ALLOW_HTTP") == "1",
        )


def read_request(message: Message | None) -> dict[str, Any]:
    """Read the request of a message: its data part when it has one, otherwise what its text asks for."""
    if message is None:
        return {"route": "track", "shipment": DEFAULT_SHIPMENT, "plain_at": []}
    text = get_message_text(message)
    request: dict[str, Any] = {}
    for data in get_data_parts(message.parts):
        if isinstance(data, dict) and "route" in data:
            request = dict(data)
            break
    if request.get("route") not in ROUTES:
        lowered = text.lower()
        if "custom" in lowered or "clearance" in lowered:
            request["route"] = "customs"
        elif "rate" in lowered or "currency" in lowered:
            request["route"] = "rates"
        else:
            request["route"] = "track"
    found = _SHIPMENT.search(str(request.get("shipment") or text))
    request["shipment"] = found.group(0).upper() if found else DEFAULT_SHIPMENT
    plain_at = request.get("plain_at")
    request["plain_at"] = [str(name) for name in plain_at] if isinstance(plain_at, list) else []
    return request


class FreightExecutor(AgentExecutor):
    """Handles a message by making the one outbound call its route names, and replies with the trace of the hops."""

    def __init__(self, config: Config) -> None:
        """Keep the configuration and one registry of the targets' announcements for the process."""
        self.config = config
        self.registry = ExtensionRegistry(allow_http=config.allow_http)

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Answer the message with a completed task: a text reply and the trace as a data part."""
        task_id, context_id = context.task_id or "", context.context_id or ""
        if context.current_task is None:
            await event_queue.enqueue_event(new_task(task_id, context_id, TaskState.TASK_STATE_SUBMITTED))
        updater = TaskUpdater(event_queue, task_id, context_id)
        request = read_request(context.message)
        call = await self.call(request)
        trace = hops.hop(self.config.agent_id, "a2a-agent", calls=[call])
        await updater.add_artifact([new_text_part(self.reply(request, call)), new_data_part({"trace": trace})])
        await updater.complete()

    async def call(self, request: dict[str, Any]) -> dict[str, Any]:
        """Make the outbound call of the request, with the package or without it."""
        config = self.config
        mode = hops.PLAIN if config.agent_id in request["plain_at"] else hops.PACKAGE
        shipment = request["shipment"]
        tracking = hops.Target("tracking", config.tracking_mcp_url)
        if config.agent_id == CUSTOMS:
            return await hops.call_mcp_tool(
                tracking,
                "customs_status",
                {"shipment": shipment},
                mode=mode,
                registry=self.registry,
            )
        if request["route"] == "customs" and config.customs_agent_url:
            return await hops.ask_agent(
                hops.Target("customs", config.customs_agent_url),
                f"What is the customs status of shipment {shipment}?",
                request,
                mode=mode,
                allow_http=config.allow_http,
            )
        if request["route"] == "rates" and config.partner_url:
            partner = hops.Target("partner-rates", config.partner_url)
            return await hops.ask_partner(partner, mode=mode, registry=self.registry)
        return await hops.call_mcp_tool(
            tracking,
            "shipment_status",
            {"shipment": shipment},
            mode=mode,
            registry=self.registry,
        )

    def reply(self, request: dict[str, Any], call: dict[str, Any]) -> str:
        """One sentence for the person: the answer of the target, or why there is none."""
        if call["ok"]:
            return str(call.get("reply") or "The target answered without text.")
        status = f"HTTP {call['status']}" if call.get("status") else "no answer"
        return f"{self.config.agent_id} could not reach {call['target']} for {request['shipment']}: {status}."

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Tasks complete within their request: there is nothing to cancel."""
        raise NotImplementedError


_SKILLS = {
    CONCIERGE: [
        ("track-shipment", "Track a shipment", "Where a shipment is, from the tracking MCP server.", "mcp"),
        ("customs-clearance", "Customs clearance", "The customs status of a shipment, from the customs agent.", "a2a"),
        ("partner-rates", "Partner rates", "A currency rate from a partner service outside the gateways.", "http"),
    ],
    CUSTOMS: [
        ("customs-status", "Customs status", "The customs status of a shipment, from the tracking MCP server.", "mcp"),
    ],
}
_NAMES = {CONCIERGE: "Freight Concierge", CUSTOMS: "Customs Agent"}


def agent_card(config: Config) -> AgentCard:
    """Build the agent's card. It does not list the delegated token extension: its gateway does."""
    return AgentCard(
        name=_NAMES[config.agent_id],
        description="An agent of the freight desk that hands work on with the delegated token of the workflow.",
        version="1.0.0",
        capabilities=AgentCapabilities(streaming=True),
        supported_interfaces=[
            AgentInterface(url=f"{config.public_url}/", protocol_binding="JSONRPC", protocol_version="1.0"),
        ],
        skills=[
            AgentSkill(id=skill_id, name=name, description=description, tags=[tag])
            for skill_id, name, description, tag in _SKILLS[config.agent_id]
        ],
        default_input_modes=["text/plain", "application/json"],
        default_output_modes=["text/plain", "application/json"],
    )


async def healthz(_: Request) -> PlainTextResponse:
    """Liveness probe for the container's health check."""
    return PlainTextResponse("ok")


def build_app(config: Config) -> Starlette:
    """Build the agent as a Starlette app, with JSON-RPC at `/`."""
    card = agent_card(config)
    handler = DefaultRequestHandler(
        agent_executor=FreightExecutor(config),
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    routes = [*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/"), Route("/healthz", healthz)]
    # Outermost, and with strip_header: only get_delegated_token() reaches the token, never the SDK's logs.
    return Starlette(routes=routes, middleware=[Middleware(DelegatedTokenASGIMiddleware, strip_header=True)])


if __name__ == "__main__":
    uvicorn.run(
        build_app(Config.from_env()),
        host=os.environ.get("HOST", "0.0.0.0"),  # nosec B104  # noqa: S104 - listens in a container
        port=int(os.environ.get("PORT", "8000")),
    )
