# Copyright (c) 2026 IndyKite
"""The delegated-token console: log in, send one request to the entry gateway, see the token at every hop."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Annotated, Any, Literal

import httpx
import uvicorn
from app import gateway, lane
from app.audit import AuditHub
from app.auth import Auth0Login, bearer_for, require_session
from app.auth import router as auth_router
from app.config import Settings
from app.graph import GraphReader
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

logger = logging.getLogger("console")

Route = Literal["track", "customs", "rates"]
AuthMode = Literal["delegation", "tampered", "none"]
Service = Literal["concierge", "customs"]

_ASK = {
    "track": "Where is shipment {shipment}?",
    "customs": "What is the customs status of shipment {shipment}?",
    "rates": "What is the partner's EUR to CAD rate?",
}


class State:
    """Everything built once at startup, reached through `request.app.state.ctx`."""

    def __init__(self, settings: Settings) -> None:
        """Build the clients from validated settings."""
        self.settings = settings
        self.http = httpx.AsyncClient(timeout=settings.request_timeout_seconds)
        self.audit = AuditHub(settings.audit_webhook_api_key.get_secret_value(), settings.audit_buffer_size)
        self.subjects = settings.gateway_subjects()
        # Who can trigger which workflow, and the gateways each workflow invokes: read from the graph. An
        # Agent node is named by its gateway's subject; the page shows the service behind that gateway.
        behind = {gateway: service for service, gateway in lane.GATEWAYS.items()}
        self.graph = GraphReader(
            client=self.http,
            base_url=settings.indykite_base_url,
            credential=settings.app_agent_credentials_token.get_secret_value(),
            query_ids={
                "people": settings.people_query_id,
                "edges": settings.trigger_edges_query_id,
                "paths": settings.workflow_paths_query_id,
            },
            services={subject: behind[gateway] for subject, gateway in self.subjects.items()},
            fallback_file=settings.people_file,
            ttl_seconds=settings.graph_ttl_seconds,
        )
        self.login = Auth0Login(
            domain=settings.auth0_domain,
            client_id=settings.console_idp_client_id,
            client_secret=settings.console_idp_client_secret.get_secret_value(),
            audience=settings.auth0_people_audience,
            public_url=str(settings.console_public_url),
        )


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Build the State once at startup, after Settings validated the environment."""
    settings = Settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    application.state.ctx = State(settings)
    logger.info("console up: entry gateway %s", settings.entry_gateway_url)
    yield
    await application.state.ctx.http.aclose()


app = FastAPI(title="Delegated token demo console", lifespan=lifespan, docs_url=None, redoc_url=None)
app.include_router(auth_router(lambda request: request.app.state.ctx.login))


def _ctx(request: Request) -> State:
    return request.app.state.ctx


@app.get("/", include_in_schema=False)
async def index(request: Request) -> FileResponse:
    """Serve the page."""
    return FileResponse(_ctx(request).settings.static_dir / "index.html")


@app.get("/api/config")
async def config(request: Request) -> dict[str, Any]:
    """Return what the page needs to draw itself: the fleet and the names of the gateways."""
    ctx = _ctx(request)
    return {
        "entry_gateway": str(ctx.settings.entry_gateway_url),
        "gateways": lane.GATEWAYS,
        "labels": lane.LABELS,
        "issuer": ctx.login.issuer,
        "people_audience": ctx.settings.auth0_people_audience,
    }


@app.get("/api/graph")
async def graph(request: Request) -> dict[str, Any]:
    """Return the people and the workflows as the graph holds them now, and where the answer came from."""
    return await _ctx(request).graph.read()


@app.get("/api/health/console")
async def health_console() -> dict[str, str]:
    """Liveness of the console itself."""
    return {"status": "ok"}


@app.get("/api/health")
async def health(request: Request) -> dict[str, Any]:
    """Whether the entry gateway and the Token Service answer."""
    ctx = _ctx(request)

    async def answers(url: str) -> bool:
        try:
            response = await ctx.http.get(url, timeout=3.0)
        except httpx.HTTPError:
            return False
        return response.status_code == httpx.codes.OK

    entry = str(ctx.settings.entry_gateway_url).rstrip("/")
    token_service = str(ctx.settings.token_service_url).rstrip("/")
    gateway_ok, token_service_ok = await asyncio.gather(
        answers(f"{entry}/.well-known/agent-card.json"),
        answers(f"{token_service}/.well-known/openid-configuration"),
    )
    return {"console": True, "entry_gateway": gateway_ok, "token_service": token_service_ok}


class RunRequest(BaseModel):
    """One request of the page: the route, the shipment, and what to break on the way."""

    route: Route = "track"
    shipment: str = Field(default="KX-1042", pattern=r"^KX-\d{4}$")
    # The services that make their outbound call without the package.
    plain_at: list[Service] = Field(default_factory=list)
    auth_mode: AuthMode = "delegation"


@app.post("/api/run")
async def run(request: Request, body: RunRequest) -> dict[str, Any]:
    """Send the request to the entry gateway as the logged-in person and return the lane of its hops."""
    ctx = _ctx(request)
    session = require_session(ctx.login, request)
    bearer = bearer_for(session, body.auth_mode)
    seq_before = ctx.audit.last_seq
    asked = {"route": body.route, "shipment": body.shipment, "plain_at": list(body.plain_at)}
    answer = await gateway.send(
        ctx.http,
        f"{str(ctx.settings.entry_gateway_url).rstrip('/')}/",
        gateway.build_body(
            text=_ASK[body.route].format(shipment=body.shipment),
            request=asked,
            message_id=uuid.uuid4().hex,
        ),
        bearer=bearer,
    )
    steps = lane.build(
        http_status=answer.http_status,
        error=answer.error,
        trace=answer.trace,
        sent_token=bearer is not None,
        subjects=ctx.subjects,
    )
    # The gateways and the Token Service deliver their records asynchronously: give them a moment.
    await asyncio.sleep(ctx.settings.audit_wait_seconds)
    return {
        "request": asked,
        "auth_mode": body.auth_mode,
        "person": {"sub": session.sub, "name": session.name},
        "answer": {**asdict(answer), "trace": None},
        "steps": steps,
        "summary": lane.summarize(steps),
        "records": ctx.audit.since(seq_before),
    }


@app.post("/audit/webhook", include_in_schema=False)
@app.put("/audit/webhook", include_in_schema=False)
async def audit_webhook(
    request: Request,
    x_api_key: Annotated[str | None, Header()] = None,
) -> Response:
    """Receive one audit record from a gateway or the Token Service; X-API-Key must match."""
    ctx = _ctx(request)
    if not ctx.audit.authorized(x_api_key):
        raise HTTPException(status_code=401, detail="bad or missing X-API-Key")
    try:
        record = json.loads(await request.body())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="body is not JSON") from exc
    if not isinstance(record, dict):
        raise HTTPException(status_code=400, detail="record must be a JSON object")
    await ctx.audit.publish(record)
    return Response(status_code=204)


@app.get("/api/audit/recent")
async def audit_recent(request: Request, limit: int = 100) -> dict[str, Any]:
    """Return the newest audit entries, oldest first."""
    return {"entries": _ctx(request).audit.recent(limit)}


@app.get("/api/audit/stream")
async def audit_stream(request: Request) -> StreamingResponse:
    """Server-sent events: every audit entry as it arrives, with keepalives."""
    hub = _ctx(request).audit

    async def events():
        queue = hub.subscribe()
        try:
            yield "event: hello\ndata: {}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    entry = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"event: audit\ndata: {json.dumps(entry)}\n\n"
        finally:
            hub.unsubscribe(queue)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


def mount_static(application: FastAPI, static_dir: str) -> None:
    """Serve the UI files under /static (mounted last so API routes win)."""
    application.mount("/static", StaticFiles(directory=static_dir), name="static")


mount_static(app, str(Settings.model_fields["static_dir"].default))


if __name__ == "__main__":
    import os

    uvicorn.run(
        app,
        host="0.0.0.0",  # nosec B104  # noqa: S104 - listens in a container
        port=int(os.environ.get("CONSOLE_PORT", "3400")),
        log_level=os.environ.get("LOG_LEVEL", "INFO").lower(),
    )
