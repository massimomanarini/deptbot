"""HTTP gateway (roadmap step P.5, ADR 0008): `pip install deptbot[server]`.

    deptbot serve configs/siti-veloci.yaml --port 8000

Endpoints, per tenant:

    POST   /v1/{tenant}/sessions                  -> {session_id, welcome}
    POST   /v1/{tenant}/sessions/{id}/messages    {"text": "..."} or {"action": "exit"}
                                                   -> server-sent events:
                                                      event: delta  {"text": ...}
                                                      event: final  {"department": ...}
    DELETE /v1/{tenant}/sessions/{id}
    GET    /v1/{tenant}/widget-config             -> title, welcome, privacy link
    GET    /widget.js                             -> the embeddable widget
    GET    /demo/{tenant}                         -> a test page (only with --demo)
    GET    /healthz

- Sessions live in memory, are deleted after `server.session_idle_minutes`
  without messages, and keep the last `server.history_messages` messages.
  Nothing is written to disk; transcripts are not stored.
- One message of a session is processed at a time.
- Per tenant: allowed origins, maximum message length, messages per minute
  per visitor. One log line per turn, without the message text.
"""

from __future__ import annotations

import html
import json
import logging
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict

from deptbot import bootstrap, load_tenant
from deptbot.config import TenantConfig
from deptbot.orchestrator import Orchestrator
from deptbot.session import Session

log = logging.getLogger("deptbot.server")

WIDGET = Path(__file__).resolve().parent / "static" / "widget.js"


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = None
    action: str | None = None


@dataclass
class _Entry:
    session: Session
    last_used: float
    lock: threading.Lock = field(default_factory=threading.Lock)


class SessionStore:
    """In-memory sessions with idle expiry. The tenant is part of every key."""

    def __init__(self, clock=time.monotonic):
        self._items: dict[tuple[str, str], _Entry] = {}
        self._lock = threading.Lock()
        self.clock = clock

    def create(self, tenant: str) -> Session:
        session = Session(session_id=secrets.token_urlsafe(18), tenant=tenant)
        with self._lock:
            self._items[(tenant, session.session_id)] = _Entry(session, self.clock())
        return session

    def get(self, tenant: str, session_id: str, idle_seconds: float) -> _Entry | None:
        now = self.clock()
        with self._lock:
            self._sweep(tenant, now, idle_seconds)
            entry = self._items.get((tenant, session_id))
            if entry is not None:
                entry.last_used = now
            return entry

    def delete(self, tenant: str, session_id: str) -> None:
        with self._lock:
            self._items.pop((tenant, session_id), None)

    def __len__(self) -> int:
        return len(self._items)

    def _sweep(self, tenant: str, now: float, idle_seconds: float) -> None:
        expired = [k for k, e in self._items.items()
                   if k[0] == tenant and now - e.last_used > idle_seconds]
        for key in expired:
            del self._items[key]


class RateLimiter:
    def __init__(self, clock=time.monotonic):
        self._hits: dict[tuple[str, str], deque] = defaultdict(deque)
        self._lock = threading.Lock()
        self.clock = clock

    def allow(self, tenant: str, client: str, per_minute: int) -> bool:
        now = self.clock()
        with self._lock:
            hits = self._hits[(tenant, client)]
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= per_minute:
                return False
            hits.append(now)
            return True


@dataclass
class _Tenant:
    config: TenantConfig
    orchestrator: Orchestrator


DEMO_PAGE = """<!DOCTYPE html>
<html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Prova del chatbot</title>
<style>body{{font-family:system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 16px;color:#222}}
code{{background:#f2f2f2;padding:2px 5px;border-radius:4px}}</style></head>
<body><h1>Pagina di prova</h1>
<p>Questa pagina simula il sito del cliente. Il chatbot è il pulsante in basso a destra.</p>
<p>Sul sito vero basta incollare questa riga prima di <code>&lt;/body&gt;</code>:</p>
<p><code>&lt;script src="INDIRIZZO-DEL-SERVER/widget.js" data-tenant="{tenant}" defer&gt;&lt;/script&gt;</code></p>
<script src="/widget.js" data-tenant="{tenant}" defer></script>
</body></html>"""


def create_app(configs: list[str | TenantConfig], *, clock=time.monotonic,
               demo: bool = False) -> FastAPI:
    tenants: dict[str, _Tenant] = {}
    for item in configs:
        config = load_tenant(item) if isinstance(item, str) else item
        tenants[config.tenant] = _Tenant(config, bootstrap(config))

    app = FastAPI(title="deptbot", docs_url=None, redoc_url=None)
    app.state.sessions = SessionStore(clock)
    app.state.rate = RateLimiter(clock)
    app.state.tenants = tenants

    origins = sorted({o for t in tenants.values() for o in t.config.server.allowed_origins})
    any_origin = any(not t.config.server.allowed_origins for t in tenants.values())
    app.add_middleware(CORSMiddleware, allow_origins=["*"] if any_origin else origins,
                       allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Content-Type"])

    def tenant_for(name: str, request: Request) -> _Tenant:
        tenant = tenants.get(name)
        if tenant is None:
            raise HTTPException(404, "unknown tenant")
        allowed = tenant.config.server.allowed_origins
        origin = request.headers.get("origin")
        if allowed and origin and origin not in allowed:
            raise HTTPException(403, "origin not allowed")
        return tenant

    def session_for(tenant: _Tenant, session_id: str) -> _Entry:
        idle = tenant.config.server.session_idle_minutes * 60
        entry = app.state.sessions.get(tenant.config.tenant, session_id, idle)
        if entry is None:
            raise HTTPException(404, "session not found or expired")
        return entry

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/widget.js")
    def widget():
        return FileResponse(WIDGET, media_type="application/javascript")

    if demo:
        @app.get("/demo/{tenant}", response_class=HTMLResponse)
        def demo_page(tenant: str):
            if tenant not in tenants:
                raise HTTPException(404, "unknown tenant")
            return DEMO_PAGE.format(tenant=html.escape(tenant, quote=True))

    @app.get("/v1/{tenant}/widget-config")
    def widget_config(tenant: str, request: Request):
        t = tenant_for(tenant, request)
        return {"title": t.config.server.title, "welcome": t.config.welcome,
                "privacy_url": t.config.server.privacy_url}

    @app.post("/v1/{tenant}/sessions")
    def create_session(tenant: str, request: Request):
        t = tenant_for(tenant, request)
        client = request.client.host if request.client else "?"
        if not app.state.rate.allow(t.config.tenant, client,
                                    t.config.server.messages_per_minute):
            raise HTTPException(429, "too many requests")
        session = app.state.sessions.create(t.config.tenant)
        return {"session_id": session.session_id, "welcome": t.config.welcome}

    @app.delete("/v1/{tenant}/sessions/{session_id}")
    def delete_session(tenant: str, session_id: str, request: Request):
        t = tenant_for(tenant, request)
        app.state.sessions.delete(t.config.tenant, session_id)
        return JSONResponse(status_code=204, content=None)

    @app.post("/v1/{tenant}/sessions/{session_id}/messages")
    def post_message(tenant: str, session_id: str, body: MessageIn, request: Request):
        t = tenant_for(tenant, request)
        server = t.config.server
        client = request.client.host if request.client else "?"
        if body.action not in (None, "exit"):
            raise HTTPException(422, "unknown action")
        text = (body.text or "").strip()
        if body.action is None and not text:
            raise HTTPException(422, "empty message")
        if len(text) > server.max_message_chars:
            raise HTTPException(413, f"message longer than {server.max_message_chars} characters")
        if not app.state.rate.allow(t.config.tenant, client, server.messages_per_minute):
            raise HTTPException(429, "too many messages, wait a moment")
        entry = session_for(t, session_id)

        started = time.monotonic()
        with entry.lock:
            session = entry.session
            if body.action == "exit":
                reply = t.orchestrator.exit(session)
            else:
                reply = t.orchestrator.handle(text, session)
            del session.history[:-server.history_messages]
            department = session.department
        log.info("turn tenant=%s department=%s ms=%d", t.config.tenant, department,
                 (time.monotonic() - started) * 1000)

        def events():
            yield _sse("delta", {"text": reply})
            yield _sse("final", {"department": department})

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store"})

    return app


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def serve(configs: list[str], host: str, port: int, demo: bool = False) -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    app = create_app(configs, demo=demo)
    if demo:
        for tenant in app.state.tenants:
            print(f"Pagina di prova: http://{host}:{port}/demo/{tenant}")
    uvicorn.run(app, host=host, port=port, access_log=False)
