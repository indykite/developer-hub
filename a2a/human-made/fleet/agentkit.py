# Copyright (c) 2026 IndyKite
"""What the two A2A agents share: reading a request, answering with a result and the trace, serving the card.

An agent of this fleet has no model. A request is the data part `{"action": ..., ...}` of the message, so every
run takes the same path. The Agent Gateway in front of the agent sends the delegated token in `X-IK-Token`; the
ASGI middleware of `indykite-delegated-token` makes it available to the handler.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import hops
from a2a.helpers import get_data_parts, get_message_text, new_data_part, new_task, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.request_handlers.response_helpers import agent_card_to_dict
from a2a.server.routes import create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types.a2a_pb2 import AgentCapabilities, AgentCard, AgentInterface, AgentSkill, TaskState
from a2a.utils.constants import AGENT_CARD_WELL_KNOWN_PATH
from indykite_delegated_token.server.asgi import DelegatedTokenASGIMiddleware
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route
from tokens import TokenGuard

if TYPE_CHECKING:
    from a2a.server.events import EventQueue
    from starlette.requests import Request
    from tokens import TokenCheck

# What a handler returns: the sentence for the person, the result, and the calls it made.
Handled = tuple[str, dict[str, Any], list[dict[str, Any]]]
Handler = Callable[[dict[str, Any], str], Awaitable[Handled]]


@dataclass(frozen=True)
class Skill:
    """One skill of an agent's card, with the actions on a track it is for.

    The actions are published on the card as the skill's `x-coaz-mappings`. A gateway with the intent check on
    compares what a person asked for with them, and refuses a message no skill of the card covers.
    """

    id: str
    name: str
    description: str
    actions: tuple[str, ...] = ()
    examples: tuple[str, ...] = ()

    def mappings(self) -> list[dict[str, Any]]:
        """Write the skill's actions as a coarse-authorization mapping: a Person, a Track, these actions."""
        if not self.actions:
            return []
        return [
            {
                "subject": [{"type": "Person"}],
                "resource": [{"type": "Track"}],
                "action": [{"name": action} for action in self.actions],
            },
        ]


@dataclass(frozen=True)
class Agent:
    """An agent of the fleet: its name in the trace, its card, and the function that handles a request."""

    service: str
    name: str
    description: str
    skills: tuple[Skill, ...]
    handle: Handler


class Executor(AgentExecutor):
    """Hands each message to the agent's handler and answers with a completed task."""

    def __init__(self, agent: Agent) -> None:
        """Keep the agent this executor runs."""
        self.agent = agent

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Answer the message: a text reply, and the result with the trace of the hops as a data part."""
        task_id, context_id = context.task_id or "", context.context_id or ""
        if context.current_task is None:
            await event_queue.enqueue_event(new_task(task_id, context_id, TaskState.TASK_STATE_SUBMITTED))
        updater = TaskUpdater(event_queue, task_id, context_id)
        message = context.message
        text = get_message_text(message) if message is not None else ""
        request: dict[str, Any] = {}
        for data in get_data_parts(message.parts) if message is not None else []:
            if isinstance(data, dict) and "action" in data:
                request = dict(data)
                break
        reply, result, calls = await self.agent.handle(request, text)
        trace = hops.hop(self.agent.service, "a2a-agent", calls=calls)
        await updater.add_artifact([new_text_part(reply), new_data_part({"result": result, "trace": trace})])
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Tasks complete within their request: there is nothing to cancel."""
        raise NotImplementedError


async def healthz(_: Request) -> PlainTextResponse:
    """Liveness probe for the container's health check."""
    return PlainTextResponse("ok")


def card_route(card: AgentCard, agent: Agent) -> Route:
    """Serve the card with each skill's mappings added: the SDK's skill type has no field for them."""
    published = agent_card_to_dict(card)
    mappings = {skill.id: skill.mappings() for skill in agent.skills}
    for skill in published.get("skills") or []:
        if mappings.get(skill.get("id")):
            skill["x-coaz-mappings"] = mappings[skill["id"]]

    async def get_card(_: Request) -> JSONResponse:
        """Serve the agent card."""
        return JSONResponse(published)

    return Route(AGENT_CARD_WELL_KNOWN_PATH, endpoint=get_card, methods=["GET"])


def build_app(agent: Agent, public_url: str, check: TokenCheck) -> Starlette:
    """Build the agent as a Starlette app, with JSON-RPC at `/`, behind the check of the delegated token."""
    card = AgentCard(
        name=agent.name,
        description=agent.description,
        version="1.0.0",
        capabilities=AgentCapabilities(streaming=True),
        supported_interfaces=[
            AgentInterface(url=f"{public_url.rstrip('/')}/", protocol_binding="JSONRPC", protocol_version="1.0"),
        ],
        skills=[
            AgentSkill(id=s.id, name=s.name, description=s.description, tags=["music"], examples=list(s.examples))
            for s in agent.skills
        ],
        default_input_modes=["text/plain", "application/json"],
        default_output_modes=["text/plain", "application/json"],
    )
    handler = DefaultRequestHandler(agent_executor=Executor(agent), task_store=InMemoryTaskStore(), agent_card=card)
    routes = [card_route(card, agent), *create_jsonrpc_routes(handler, "/"), Route("/healthz", healthz)]
    # The check comes first: a token that fails it reaches nothing. Then strip_header: only
    # get_delegated_token() reaches the token, never the SDK's logs.
    middleware = [
        Middleware(TokenGuard, check=check),
        Middleware(DelegatedTokenASGIMiddleware, strip_header=True),
    ]
    return Starlette(routes=routes, middleware=middleware)
