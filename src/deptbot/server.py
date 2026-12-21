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
  Nothing is written to disk, unless the tenant is in review mode (`review:`,
  ADR 0011): then its conversations are kept, masked, for a few days.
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
- A tenant with a `telegram:` section also answers on Telegram while this
  server runs (`telegram.py`, ADR 0010), under the same limits.
"""

from __future__ import annotations

import asyncio
import html
import ipaddress
import json
import logging
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict

from deptbot.config import TenantConfig
from deptbot.gateway import Entry, Gateway, Tenant
from deptbot.review import folder, purge
from deptbot.telegram import TelegramAPI, telegram_channels

WIDGET = Path(__file__).resolve().parent / "static" / "widget.js"

PURGE_SECONDS = 3600

log = logging.getLogger("deptbot.server")


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = None
    action: str | None = None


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
               today=date.today, sleep=asyncio.sleep, demo: bool = False,
               telegram_api: Callable[[str], TelegramAPI] | None = None) -> FastAPI:
    """`telegram_api` turns a bot token into an API client; None: no Telegram."""
    gateway = Gateway(configs, clock=clock, today=today)
    tenants = gateway.tenants
    channels = telegram_channels(gateway, telegram_api, sleep) if telegram_api else []

    async def purge_old_conversations():
        while True:
            for tenant in tenants.values():
                try:
                    await asyncio.to_thread(purge, tenant.config)
                except Exception as e:  # must not end the loop: try again later
                    log.error("purge failed: tenant=%s error=%s", tenant.config.tenant,
                              type(e).__name__)
            await asyncio.sleep(PURGE_SECONDS)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for channel in channels:
            channel.start()
        purging = asyncio.create_task(purge_old_conversations())
        yield
        purging.cancel()
        for channel in channels:
            channel.stop()

    app = FastAPI(title="deptbot", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.sessions = gateway.sessions
    app.state.rate = gateway.rate
    app.state.daily = gateway.daily
    app.state.tenants = tenants

    origins = sorted({o for t in tenants.values() for o in t.config.server.allowed_origins})
    any_origin = any(not t.config.server.allowed_origins for t in tenants.values())
    app.add_middleware(CORSMiddleware, allow_origins=["*"] if any_origin else origins,
                       allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Content-Type"])

    def tenant_for(name: str, request: Request) -> Tenant:
        tenant = tenants.get(name)
        if tenant is None:
            raise HTTPException(404, "unknown tenant")
        allowed = tenant.config.server.allowed_origins
        origin = request.headers.get("origin")
        if allowed and origin and origin not in allowed:
            raise HTTPException(403, "origin not allowed")
        return tenant

    def session_for(tenant: Tenant, session_id: str) -> Entry:
        entry = gateway.session(tenant, session_id)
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
        if not gateway.allow(t, visitor_key(request)):
            raise HTTPException(429, "too many requests")
        session = gateway.open_session(t)
        if session is None:
            raise HTTPException(503, "too many open sessions, try later")
        return {"session_id": session.session_id, "welcome": t.welcome}

    @app.delete("/v1/{tenant}/sessions/{session_id}")
    def delete_session(tenant: str, session_id: str, request: Request):
        t = tenant_for(tenant, request)
        gateway.delete_session(t, session_id)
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
        if not gateway.allow(t, client):
            raise HTTPException(429, "too many messages, wait a moment")
        entry = session_for(t, session_id)

        received = gateway.clock()
        # refuse instead of queueing: a queue would hold server threads, and
        # messages sent in parallel would get around the reply delay
        if not entry.lock.acquire(blocking=False):
            raise HTTPException(429, "wait for the reply before writing again")
        try:
            if received < entry.ready_at:
                raise HTTPException(429, "wait for the reply before writing again")
            reply = gateway.turn(t, entry, client, None if body.action == "exit" else text,
                                 channel="web")
            department = entry.session.department
            entry.ready_at = ready_at = received + server.reply_delay_seconds
        finally:
            entry.lock.release()

        async def events():
            # waits on the event loop, so a delayed reply holds no thread
            wait = ready_at - gateway.clock()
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
    app = create_app(configs, demo=demo, telegram_api=TelegramAPI)
    for tenant in app.state.tenants.values():
        if tenant.recorder:
            print(f"Revisione ({tenant.config.tenant}): conversazioni salvate in {folder()} "
                  f"per {tenant.config.review.retention_days} giorni", flush=True)
    if demo:
        for tenant in app.state.tenants:
            print(f"Pagina di prova: http://{host}:{port}/demo/{tenant}")
    # None: uvicorn's default, trust X-Forwarded-For from this machine only
    uvicorn.run(app, host=host, port=port, access_log=False,
                forwarded_allow_ips=trusted_proxies)
