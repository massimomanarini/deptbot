"""What every channel of the gateway shares (ADR 0008, ADR 0010).

A channel (`server.py`: HTTP and the widget, `telegram.py`: Telegram) carries
messages in and replies out. The sessions, the counters behind the tenant's
`server:` limits and the turn itself live here, so a limit holds for the
tenant as a whole and not once per channel. No web framework is imported.

Everything is in memory: a restart clears it. The one exception is a tenant in
review mode, whose turns are also handed to `review.py` (ADR 0011).
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import date

from deptbot import bootstrap, load_tenant
from deptbot.config import TenantConfig
from deptbot.orchestrator import Orchestrator
from deptbot.review import Recorder, Transcript
from deptbot.session import Session

log = logging.getLogger("deptbot.server")


@dataclass
class Entry:
    session: Session
    last_used: float
    lock: threading.Lock = field(default_factory=threading.Lock)
    messages: int = 0        # answered so far, for messages_per_session
    ready_at: float = 0.0    # when the last reply is delivered
    transcript: Transcript | None = None  # review mode only


class SessionStore:
    """In-memory sessions with idle expiry. The tenant is part of every key."""

    def __init__(self, clock=time.monotonic):
        self._items: dict[tuple[str, str], Entry] = {}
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
            self._items[(tenant, session.session_id)] = Entry(session, now)
        return session

    def get(self, tenant: str, session_id: str, idle_seconds: float) -> Entry | None:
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

    def has(self, tenant: str, session_id: str) -> bool:
        return (tenant, session_id) in self._items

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


@dataclass
class Tenant:
    config: TenantConfig
    orchestrator: Orchestrator
    recorder: Recorder | None = None  # review mode only

    @property
    def welcome(self) -> str:
        return self.with_notice(self.config.welcome)

    def with_notice(self, text: str) -> str:
        """In review mode the visitor is told that the conversation is kept."""
        return f"{text.strip()}\n\n{self.config.review.notice}" if self.recorder else text


class Gateway:
    def __init__(self, configs: list[str | TenantConfig], *, clock=time.monotonic,
                 today=date.today):
        self.tenants: dict[str, Tenant] = {}
        for item in configs:
            config = load_tenant(item) if isinstance(item, str) else item
            self.tenants[config.tenant] = Tenant(
                config, bootstrap(config), Recorder(config) if config.review.enabled else None)
        self.clock = clock
        self.sessions = SessionStore(clock)
        self.rate = RateLimiter(clock)
        self.daily = DailyCounter(today)

    def allow(self, tenant: Tenant, client: str) -> bool:
        """The per-minute limit of one visitor."""
        return self.rate.allow(tenant.config.tenant, client,
                               tenant.config.server.messages_per_minute)

    def open_session(self, tenant: Tenant) -> Session | None:
        server = tenant.config.server
        session = self.sessions.create(tenant.config.tenant, server.session_idle_minutes * 60,
                                       server.max_open_sessions)
        if session is None:
            log.warning("too many open sessions: tenant=%s", tenant.config.tenant)
        return session

    def session(self, tenant: Tenant, session_id: str) -> Entry | None:
        return self.sessions.get(tenant.config.tenant, session_id,
                                 tenant.config.server.session_idle_minutes * 60)

    def delete_session(self, tenant: Tenant, session_id: str) -> None:
        """On request: the conversation goes, and what review mode kept of it."""
        entry = self.session(tenant, session_id)
        if entry is None:
            return
        with entry.lock:  # a turn being answered would write the file again
            self.sessions.delete(tenant.config.tenant, session_id)
            if tenant.recorder and entry.transcript:
                tenant.recorder.delete(entry.transcript)

    def turn(self, tenant: Tenant, entry: Entry, client: str, text: str | None,
             channel: str) -> str:
        """One message and its reply; `text=None` is the exit action. The
        caller holds `entry.lock`. Above a limit the model is not called."""
        started = time.monotonic()
        reply, failed = tenant.config.error_reply, True
        try:
            reply = self._reply(tenant, entry, client, text)
            failed = False
        finally:  # a turn that breaks is the first one worth reviewing
            session, ms = entry.session, int((time.monotonic() - started) * 1000)
            if tenant.recorder:
                entry.transcript = entry.transcript or Transcript(channel)
                tenant.recorder.record(
                    entry.transcript, user=text, reply=reply, department=session.department,
                    core_data=session.core_data, ms=ms, failed=failed)
        log.info("turn tenant=%s channel=%s department=%s ms=%d", tenant.config.tenant,
                 channel, session.department, ms)
        return reply

    def _reply(self, tenant: Tenant, entry: Entry, client: str, text: str | None) -> str:
        server, session = tenant.config.server, entry.session
        if text is None:
            reply = tenant.orchestrator.exit(session)
        elif (entry.messages >= server.messages_per_session
              or not self.daily.allow(tenant.config.tenant, client,
                                      server.messages_per_visitor_per_day,
                                      server.messages_per_day)):
            reply = tenant.config.limit_reply
        else:
            entry.messages += 1
            reply = tenant.orchestrator.handle(text, session)
        del session.history[:-server.history_messages]
        return reply
