# AGENTS.md

Guidance for AI coding agents (Claude Code, Cursor, etc.) working on deptbot.

Building or changing the bot of one client (a tenant YAML, a plug-in) rather
than the framework? Follow `docs/guida/agenti/README.md`.

## Project layout

- `src/deptbot/` — the framework core. Keep it small.
  - `ports.py` — Protocols. The core depends ONLY on these.
  - `registry.py` — component registry. New implementations go in plug-ins,
    registered with `@register(port, name)`, never hard-imported by the core.
  - `session.py`, `orchestrator.py` — session state machine, triage and routing.
  - `handlers/` — built-in department handlers (faq, rag, custom, form).
    `form` collects fields, asks consent and confirmation, and sends the
    record to an output; the model may only propose field values, the code
    validates them (ADR 0009). `faq` sends its entries as written, or with
    `reply: composed` a reply the model writes from them; code refuses figures
    and addresses the entries do not contain (ADR 0012).
  - `outputs/` — built-in output connectors (webhook): where collected data
    is sent. Declared in the tenant's `outputs:` section, built with
    `outputs.build_output(config, name)`; secrets as `${ENV_VAR}`, never in
    the YAML (ADR 0009).
  - `llm/` — real LLM adapters: `openai_compatible` (any chat-completions
    API; defaults point at Mistral) and `claude` (extra `deptbot[claude]`,
    the official SDK; not EU-only, so never a tenant's default without the
    owner's decision). `deptbot check CONFIG [--llm claude]` makes one real
    call. Settings in the tenant's `llm_options`,
    the key in an environment variable. Failures raise `LLMError`; the
    orchestrator answers with the tenant's `error_reply` and leaves the
    session unchanged.
  - `gateway.py` — what the channels share: sessions in memory, the counters
    behind the tenant's `server:` limits, one turn. New channels go through
    `Gateway.turn`, never straight to the orchestrator.
  - `review.py`, `review_page.py` — review mode (ADR 0011): when a tenant sets
    `review.enabled`, `Gateway.turn` hands each turn to a `Recorder`, which
    masks it and writes it to a local folder, never inside a git repository.
    Anything new that stores or shows message text goes through its `Masker`.
    `deptbot review CONFIG` builds the page to read them.
  - `telegram.py` — Telegram channel (ADR 0010), started by `deptbot serve`
    for tenants with a `telegram:` section and the token in the environment.
    The token, message texts and chat ids never reach a log or an error.
  - `server.py` — HTTP gateway (extra `deptbot[server]`, FastAPI): sessions
    in memory with idle expiry and bounded history, SSE replies, per-tenant
    `server:` limits (origins, message length, rate, reply delay, messages
    per session and per day, open sessions). Every limit is checked before
    the orchestrator is called; waiting is done on the event loop, never in
    a server thread. The core never imports it. `deptbot serve CONFIG...` runs it.
  - `defaults.py` — mock LLM, in-memory store and `memory` output (used by
    tests and demo). The mock triages the demo tenant by keyword and any
    other tenant by the departments' `description` and `examples`.
- `configs/` — one YAML per tenant. Per-client behavior belongs HERE or in
  a plug-in, never in core code.
- `tests/` — `pytest`, after `pip install -e ".[dev]"`. Conversation tests are
  YAML dialogues in `tests/dialogues/<tenant>/`, run by `tests/test_dialogues.py`
  against the real tenant configs (`configs/*.yaml`, test-only tenants in
  `tests/configs/`).

## Hard rules

1. Core imports only `ports.py` protocols; concrete components are resolved
   via `registry.build(port, name)` from the tenant config.
2. Do not add a new port unless two realistic implementations exist.
3. The core's runtime dependencies are PyYAML and Pydantic v2 only. Do not
   add others; extras go in `[project.optional-dependencies]` in
   pyproject.toml (`server`: FastAPI and uvicorn, used only by `server.py`;
   `claude`: the Anthropic SDK, used only by `llm/claude.py`).
4. Handlers are constructed as `cls(dept, config)` where `dept` is a
   DepartmentConfig and `config` a TenantConfig. Handler settings live under
   the department's `options:` key; a handler declares them in a nested
   `Options(HandlerOptions)` model and reads the validated values from
   `dept.options`. Tenant and department models forbid unknown keys: never
   loosen that to make a config load.
5. Routing semantics (the product's core feature, see docs/DESIGN.md):
   - sticky department => never re-triage while the session is there;
   - non-sticky department => re-triage every message;
   - `HandlerResult.transfer=True` => re-triage the current message with
     the current department excluded; at most one transfer per message; if
     no other department takes it, the session stays where it was and the
     reply is the tenant's `out_of_scope_reply`;
   - `HandlerResult.exit=True` => "my task is finished": back to triage for
     the next message (exit phrases are not the handler's business);
   - `HandlerResult.core_data` => merged into the session by the orchestrator.
6. Exit phrases are checked by the orchestrator before any handler is
   called (department `exit_phrases`, else the tenant's), for every handler
   type, and match EXACTLY after normalization, never by substring. Built-in
   handlers signal "not mine" with `transfer=True`: `faq` when no entry
   matches, `rag` when retrieval is empty.
7. Triage uses structured output: an LLMProvider must honor
   `ChatRequest.schema` (a dataclass type) and return an instance of it.
   The LLM port is conversation-based: build ChatRequest with the session
   history; do not flatten conversations into a single prompt string.
8. A triage decision pointing to an unknown department must degrade to the
   low-confidence reply, never raise.
9. The test suite needs the `dev` extra (`pip install -e ".[dev]"`) and loads
   the shipped tenant configs, so tests and configs cannot drift. A
   behavior is tested with a dialogue file; a Python test only for what a
   dialogue cannot express (custom test doubles, pure functions). A dialogue
   that reproduces a known bug is marked `xfail` (strict); the PR that fixes
   the bug removes the marker.

## Working process

The target architecture is decided in `docs/adr/` and sequenced in
`docs/ROADMAP.md`. The hard rules above describe the code as it is today.

10. Work on one roadmap step per pull request, in order, and only from ADRs
    whose status is `Accepted`. Do not widen a step; note anything else you
    find in the PR description.
11. When a step implements an ADR that replaces a hard rule above, update the
    rule in the same PR. Rules and code must never disagree.
12. Fix a bug test-first: add the conversation test that reproduces it, see it
    fail, then fix it. A new behavior ships with its conversation test
    (docs/adr/0007-conversation-tests.md).
13. Never edit, weaken, skip or delete an existing test to make a change
    pass. If an expectation is wrong, say which one and why in the PR
    description and point to the ADR or owner decision behind it.
14. Do not decide anything listed in `docs/OPEN_QUESTIONS.md`. Stop and ask.
15. Exit, transfer, loop limits and every session change belong to the
    orchestrator. Do not add routing logic, keyword lists about other
    departments, or user-facing text to a handler or to the core.
16. Permissions are enforced in code. Never rely on a prompt to stop the
    model from reading or doing something.

## Conventions

- Python >= 3.10. Runtime dependencies: PyYAML and Pydantic. The hand-rolled YAML
  fallback parser was removed on purpose: hand-parsing YAML is a bug factory;
  configs are validated by the Pydantic models in `config.py`; `load_tenant`
  raises `ConfigError` with the file, the department and the key. After
  editing a config, run `deptbot validate configs/*.yaml`.
- `docs/guida/` is the Italian guide for non-developers; every YAML block in
  it must stay valid (tests/test_guide.py). Update it when a config key it
  shows changes.
- `docs/guida/agenti/` is the guide for agents that build a client's bot. Every
  new feature is documented there too. Its reference tables must list every
  config key with its default, and its YAML and Python examples are run
  (tests/test_guide.py). A new `Options` model needs its table there.
- Public docs in English; README is the entry point, docs/DESIGN.md is the
  rationale, docs/adr/ holds the decisions, docs/ROADMAP.md the plan,
  CLAUDE.md adds Claude Code operational context.
