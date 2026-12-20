# ADR 0008 — Gateway, session store, tenant runtime

Status: Accepted (2026-12-20)

## Context

- There is no gateway yet. `DESIGN.md` plans "FastAPI gateway + WebSocket
  streaming".
- The caller owns the `Session` object and passes it to
  `Orchestrator.handle`. The `MemoryStore` port is declared and unused.
- One `Orchestrator` is built per tenant by `bootstrap()`. Handlers build
  their own components (ADR 0005).
- Nothing prevents two messages of the same session from being processed at
  the same time (a user double-sending, or two tabs).

The other ADRs depend on a few gateway choices, so they are fixed here even
though the gateway is the last thing to be built.

## Decision

### Tenant runtime

```python
class TenantRuntime:
    config: TenantConfig
    llm: LLMProvider
    vector_store: VectorStore | None
    tools: ToolSet
    texts: Texts
    orchestrator: Orchestrator
```

Built once per tenant at startup from the validated config. Handlers are
constructed as `cls(dept, runtime)` and take their components from it. The
gateway holds `dict[tenant_id, TenantRuntime]`. Changing a tenant's config
means restarting the process in the first version; reload without restart is
a later step.

### Session store

`MemoryStore` is renamed `SessionStore` and becomes real, because it now has
two implementations in sight (in-memory, and a persistent one chosen with the
hosting):

```python
class SessionStore(Protocol):
    async def load(self, tenant: str, session_id: str) -> Session | None: ...
    async def save(self, session: Session, *, expected_version: int) -> None: ...
    async def delete(self, tenant: str, session_id: str) -> None: ...
```

- The tenant is part of every lookup, so a session id from one tenant is
  never valid on another.
- Sessions are versioned. `save` fails if the stored version changed, and the
  gateway also takes a per-session lock for the duration of a turn. With the
  single commit per turn (ADR 0002) a failed or abandoned turn leaves the
  stored session as it was.
- Expiry and deletion follow ADR 0004.

### HTTP API

```
POST   /v1/{tenant}/sessions                       -> {session_id, welcome}
POST   /v1/{tenant}/sessions/{id}/messages         -> event stream
DELETE /v1/{tenant}/sessions/{id}
GET    /healthz
```

- The message body is `{"text": "..."}` or an action such as
  `{"action": "exit"}` (ADR 0002). An optional identity token from the host
  site is sent as a header (ADR 0004).
- **The reply is a server-sent event stream on the POST response**, not a
  WebSocket: `delta` events with text, then one `final` event with the turn
  result (department, sources, whether verification is needed). The flow is
  one request, one streamed answer, which is what SSE is for; it passes
  through ordinary proxies and needs no connection management. A WebSocket
  becomes worthwhile only with server-initiated messages, such as a human
  operator joining, and can be added then.
- A deterministic reply (FAQ, exit) is a stream with a single `delta`.
- The public surface never exposes slots, internal events or usage.

### Limits and observability

- Per tenant: allowed origins, rate limits per IP and per session, maximum
  message length, daily token budget (ADR 0004).
- One structured log line per turn: tenant, session, department, events,
  latency, model, tokens. No message text unless the tenant opted in.
- Token usage is aggregated per tenant per day, which is what the agency
  needs to price and monitor each client.

### Packaging and deployment

- The gateway is the optional extra `deptbot[server]`; the core stays
  importable without FastAPI.
- A client's handlers and tools live in that client's own package, outside
  this repository, listed under `plugins:` in its config.
- One container image, configs and plug-ins mounted or baked in, secrets from
  the environment. Hosting is in the EU (project owner's decision); the provider
  is an open question.

## Consequences

- `Orchestrator.handle(text, session)` stays the core entry point and stays
  usable without the gateway (tests, the CLI demo). The gateway adds loading,
  locking, limits and transport around it.
- Handler constructors change from `(dept, config)` to `(dept, runtime)`
  (`AGENTS.md` rule 4).
- The widget is a small script that posts messages and reads the stream. It
  is planned after the API is stable.
