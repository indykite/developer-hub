# Copyright (c) 2026 IndyKite
"""The human-made console: log in, ask about a track, see what you are given and why."""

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

# "auto" leaves the action to the Front Desk, which reads it from the person's own words.
Action = Literal["check", "ingest", "open", "list", "sign", "auto"]
AuthMode = Literal["delegation", "tampered", "none"]

# What the console says for each action when the person typed nothing: the prompt the Intent Agent reads.
PROMPTS = {
    "check": "Can I verify the track {track}?",
    "ingest": "Can I get the evidence for the track {track}?",
    "open": "Can I view the metadata of the track {track}?",
    "list": "Which tracks can I view the metadata of?",
    "sign": "Can I sign the track {track}?",
}
_PROMPT_CHARS = 400


class State:
    """Everything built once at startup, reached through `request.app.state.ctx`."""

    def __init__(self, settings: Settings) -> None:
        """Build the clients from validated settings."""
        self.settings = settings
        self.static = StaticFiles(directory=settings.static_dir)
        self.one_request = asyncio.Lock()
        self.http = httpx.AsyncClient(timeout=settings.request_timeout_seconds)
        self.audit = AuditHub(settings.audit_webhook_api_key.get_secret_value(), settings.audit_buffer_size)
        self.subjects = settings.gateway_subjects()
        # An Agent node is named by its gateway's subject; the page shows the service behind that gateway.
        behind = {gateway_name: service for service, gateway_name in lane.GATEWAYS.items()}
        self.graph = GraphReader(
            client=self.http,
            base_url=settings.indykite_base_url,
            credential=settings.app_agent_credentials_token.get_secret_value(),
            query_ids=settings.query_ids(),
            services={subject: behind[name] for subject, name in self.subjects.items()},
            fallback_file=settings.graph_file,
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


app = FastAPI(title="Human-made demo console", lifespan=lifespan, docs_url=None, redoc_url=None)
app.include_router(auth_router(lambda request: request.app.state.ctx.login))


def _ctx(request: Request) -> State:
    """Return the State built at startup."""
    return request.app.state.ctx


@app.get("/", include_in_schema=False)
async def index(request: Request) -> FileResponse:
    """Serve the page."""
    return FileResponse(_ctx(request).settings.static_dir / "index.html")


@app.get("/api/config")
async def config() -> dict[str, Any]:
    """Return what the page needs to draw itself: the names of the gateways and the default prompts."""
    return {"gateways": lane.GATEWAYS, "labels": lane.LABELS, "prompts": PROMPTS}


@app.get("/api/graph")
async def graph(request: Request) -> dict[str, Any]:
    """Return the people, the tracks and what links them as the graph holds them now."""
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
        """Say whether a URL answers 200."""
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


class AskRequest(BaseModel):
    """One request of the page: what to do, with which track, in which words."""

    action: Action = "open"
    track: str = Field(default="", pattern=r"^(trk-\d{1,8})?$")
    # The words sent to the gateway, which the Intent Agent reads. Empty takes the action's default.
    prompt: str = Field(default="", max_length=_PROMPT_CHARS)
    auth_mode: AuthMode = "delegation"


def intent_of(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Find what the Intent Agent understood, in the audit records of a request."""
    for entry in records:
        record = entry.get("record") or {}
        if entry.get("source") == "intent-agent":
            return {
                "outcome": record.get("outcome"),
                "prompt": record.get("prompt"),
                "evaluations": record.get("evaluations") or [],
                "reason": record.get("reason") or record.get("error") or "",
            }
    return None


@app.post("/api/ask")
async def ask(request: Request, body: AskRequest) -> dict[str, Any]:
    """Send the request to the entry gateway as the logged-in person and return what came back."""
    ctx = _ctx(request)
    session = require_session(ctx.login, request)
    bearer = bearer_for(session, body.auth_mode)
    words = body.prompt.strip()
    if body.action == "auto" and not words:
        raise HTTPException(status_code=422, detail="ask something, or pick an action")
    prompt = words or PROMPTS[body.action].format(track=body.track)
    # The file of a track is named after it; an action left to the Front Desk may turn out to need it.
    asked: dict[str, Any] = {
        "action": "" if body.action == "auto" else body.action,
        "track": body.track,
        "file": f"{body.track}.mp3" if body.track else "",
    }
    # The audit records carry nothing that names the request they belong to, so requests go one at a time:
    # everything published between the bookmark and the end of the wait belongs to this one.
    async with ctx.one_request:
        seq_before = ctx.audit.last_seq
        answer = await gateway.send(
            ctx.http,
            f"{str(ctx.settings.entry_gateway_url).rstrip('/')}/",
            gateway.build_body(text=prompt, request=asked, message_id=uuid.uuid4().hex),
            bearer=bearer,
        )
        # The gateways, the Token Service and the Intent Agent deliver their records asynchronously.
        await asyncio.sleep(ctx.settings.audit_wait_seconds)
        records = ctx.audit.since(seq_before)
    steps = lane.build(
        http_status=answer.http_status,
        error=answer.error,
        trace=answer.trace,
        intent_refused=bool(answer.intent_error),
        subjects=ctx.subjects,
    )
    told = asdict(answer)
    return {
        "request": asked,
        "prompt": prompt,
        "auth_mode": body.auth_mode,
        "person": {"sub": session.sub, "name": session.name},
        "answer": {key: told[key] for key in ("http_status", "latency_ms", "reply", "error", "intent_error")},
        "result": answer.result,
        "steps": steps,
        "intent": intent_of(records),
        "records": records,
    }


@app.get("/api/stream/{ticket}")
async def stream(request: Request, ticket: str) -> Response:
    """Play the audio a ticket is for. The catalogue gave the ticket after the platform allowed it."""
    ctx = _ctx(request)
    require_session(ctx.login, request)
    url = f"{str(ctx.settings.catalogue_stream_url).rstrip('/')}/{ticket}"
    try:
        played = await ctx.http.get(url, timeout=30.0)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="the catalogue could not be reached") from exc
    if played.status_code != httpx.codes.OK:
        raise HTTPException(status_code=403, detail="the ticket is not valid any more")
    return Response(played.content, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@app.post("/audit/webhook", include_in_schema=False)
@app.put("/audit/webhook", include_in_schema=False)
async def audit_webhook(
    request: Request,
    x_api_key: Annotated[str | None, Header()] = None,
) -> Response:
    """Receive one audit record from a gateway, the Token Service or the Intent Agent; X-API-Key must match."""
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
        """Yield every new audit record as a server-sent event, with a keepalive while there is none."""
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

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


@app.api_route("/static/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def static(request: Request, path: str) -> Response:
    """Serve the UI files from the configured directory, the one the page itself comes from."""
    return await _ctx(request).static.get_response(path, request.scope)


if __name__ == "__main__":
    import os

    uvicorn.run(
        app,
        host="0.0.0.0",  # nosec B104  # noqa: S104 - listens in a container
        port=int(os.environ.get("CONSOLE_PORT", "3400")),
        log_level=os.environ.get("LOG_LEVEL", "INFO").lower(),
    )
