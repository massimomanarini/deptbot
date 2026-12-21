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
- One message of a session is processed at a time: another one sent before
  the reply is refused (429).
- Per tenant: allowed origins, maximum message length, messages per minute
  per visitor, minimum reply time (`reply_delay_seconds`), open sessions.
- Messages per session, per visitor per day and per tenant per day: above
  them the reply is the tenant's `limit_reply` and the model is not called.
  Counters are in memory: a restart clears them.
- A visitor is an IP address (IPv6: its /64 network). Behind a reverse proxy
  start with `--trusted-proxies`, or every visitor has the proxy's address.
- One log line per turn, without the message text.
"""

from __future__ import annotations

import asyncio
import html
import ipaddress
import json
import logging
import secrets
import threading
import time
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import date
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
    messages: int = 0        # answered so far, for messages_per_session
    ready_at: float = 0.0    # when the last reply is delivered


class SessionStore:
    """In-memory sessions with idle expiry. The tenant is part of every key."""

    def __init__(self, clock=time.monotonic):
        self._items: dict[tuple[str, str], _Entry] = {}
        self._lock = threading.Lock()
        self.clock = clock

    def create(self, tenant: str, idle_seconds: float, max_open: int) -> Session | None:
        """A new session, or None when `max_open` are in use. A session nobody
        has written in yet gives up its place first (the widget reopens it)."""
        session = Session(session_id=secrets.token_urlsafe(18), tenant=tenant)
        now = self.clock()
        with self._lock:
            self._sweep(tenant, now, idle_seconds)
            mine = [(k, e) for k, e in self._items.items() if k[0] == tenant]
            if len(mine) >= max_open:
                unused = next((k for k, e in mine if not e.messages
                               and not e.lock.locked()), None)
                if unused is None:
                    return None
                del self._items[unused]
            self._items[(tenant, session.session_id)] = _Entry(session, now)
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
        self._swept = clock()
        self.clock = clock

    def allow(self, tenant: str, client: str, per_minute: int) -> bool:
        now = self.clock()
        with self._lock:
            if now - self._swept > 60:  # forget visitors who stopped writing
                self._swept = now
                for key in [k for k, h in self._hits.items() if not h or now - h[-1] > 60]:
                    del self._hits[key]
            hits = self._hits[(tenant, client)]
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= per_minute:
                return False
            hits.append(now)
            return True


class DailyCounter:
    """Messages answered today, per tenant and per visitor (server's date)."""

    def __init__(self, today=date.today):
        self._counts: Counter = Counter()
        self._lock = threading.Lock()
        self.today = today
        self._day = today()

    def allow(self, tenant: str, client: str, per_visitor: int, per_tenant: int) -> bool:
        with self._lock:
            if self.today() != self._day:
                self._day = self.today()
                self._counts.clear()
            total, visitor = (tenant,), (tenant, client)
            if self._counts[visitor] >= per_visitor:
                return False
            if self._counts[total] >= per_tenant:
                return False
            self._counts[visitor] += 1
            self._counts[total] += 1
            if self._counts[total] == per_tenant:
                log.warning("daily message limit reached: tenant=%s limit=%d",
                            tenant, per_tenant)
            return True


def visitor_key(request: Request) -> str:
    """The visitor's IP; for IPv6 the /64, which one visitor owns whole."""
    host = request.client.host if request.client else "?"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    if ip.version == 4:
        return str(ip)
    if ip.ipv4_mapped:
        return str(ip.ipv4_mapped)
    return str(ipaddress.ip_network((int(ip), 64), strict=False))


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
               today=date.today, sleep=asyncio.sleep, demo: bool = False) -> FastAPI:
    tenants: dict[str, _Tenant] = {}
    for item in configs:
        config = load_tenant(item) if isinstance(item, str) else item
        tenants[config.tenant] = _Tenant(config, bootstrap(config))

    app = FastAPI(title="deptbot", docs_url=None, redoc_url=None)
    app.state.sessions = SessionStore(clock)
    app.state.rate = RateLimiter(clock)
    app.state.daily = DailyCounter(today)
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
        server = t.config.server
        if not app.state.rate.allow(t.config.tenant, visitor_key(request),
                                    server.messages_per_minute):
            raise HTTPException(429, "too many requests")
        session = app.state.sessions.create(
            t.config.tenant, server.session_idle_minutes * 60, server.max_open_sessions)
        if session is None:
            log.warning("too many open sessions: tenant=%s", t.config.tenant)
            raise HTTPException(503, "too many open sessions, try later")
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
        client = visitor_key(request)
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

        received = app.state.sessions.clock()
        # refuse instead of queueing: a queue would hold server threads, and
        # messages sent in parallel would get around the reply delay
        if not entry.lock.acquire(blocking=False):
            raise HTTPException(429, "wait for the reply before writing again")
        try:
            if received < entry.ready_at:
                raise HTTPException(429, "wait for the reply before writing again")
            started = time.monotonic()
            session = entry.session
            if body.action == "exit":
                reply = t.orchestrator.exit(session)
            elif (entry.messages >= server.messages_per_session
                  or not app.state.daily.allow(t.config.tenant, client,
                                               server.messages_per_visitor_per_day,
                                               server.messages_per_day)):
                reply = t.config.limit_reply  # the model is not called
            else:
                entry.messages += 1
                reply = t.orchestrator.handle(text, session)
            del session.history[:-server.history_messages]
            department = session.department
            entry.ready_at = ready_at = received + server.reply_delay_seconds
        finally:
            entry.lock.release()
        log.info("turn tenant=%s department=%s ms=%d", t.config.tenant, department,
                 (time.monotonic() - started) * 1000)

        async def events():
            # waits on the event loop, so a delayed reply holds no thread
            wait = ready_at - app.state.sessions.clock()
            if wait > 0:
                await sleep(wait)
            yield _sse("delta", {"text": reply})
            yield _sse("final", {"department": department})

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store"})

    return app


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def serve(configs: list[str | TenantConfig], host: str, port: int, demo: bool = False,
          trusted_proxies: str | None = None) -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    app = create_app(configs, demo=demo)
    if demo:
        for tenant in app.state.tenants:
            print(f"Pagina di prova: http://{host}:{port}/demo/{tenant}")
    # None: uvicorn's default, trust X-Forwarded-For from this machine only
    uvicorn.run(app, host=host, port=port, access_log=False,
                forwarded_allow_ips=trusted_proxies)
