# AGENTS.md

Guidance for AI coding agents (Claude Code, Cursor, etc.) working on deptbot.

## Project layout

- `src/deptbot/` — the framework core. Keep it small.
  - `ports.py` — Protocols. The core depends ONLY on these.
  - `registry.py` — component registry. New implementations go in plug-ins,
    registered with `@register(port, name)`, never hard-imported by the core.
  - `session.py`, `orchestrator.py` — session state machine, triage and routing.
  - `handlers/` — built-in department handlers (faq, rag, custom).
  - `defaults.py` — mock LLM + in-memory store (used by tests and demo).
- `configs/` — one YAML per tenant. Per-client behavior belongs HERE or in
  a plug-in, never in core code.
- `tests/` — runnable with pytest or plain python (`python tests/test_sticky.py`),
  with zero dependencies installed (configs are built programmatically).

## Hard rules

1. Core imports only `ports.py` protocols; concrete components are resolved
   via `registry.build(port, name)` from the tenant config.
2. Do not add a new port unless two realistic implementations exist.
3. Do not add runtime dependencies to the core; extras go in
   `[project.optional-dependencies]` in pyproject.toml.
4. Handlers are constructed as `cls(dept, config)` where `dept` is a
   DepartmentConfig and `config` a TenantConfig; unknown YAML keys on a
   department arrive in `dept.options`.
5. Routing semantics (the product's core feature, see docs/DESIGN.md):
   - sticky department => never re-triage while the session is there;
   - non-sticky department => re-triage every message;
   - `HandlerResult.transfer=True` => re-triage the current message;
   - `HandlerResult.exit=True` => back to triage for the next message;
   - `HandlerResult.core_data` => merged into the session by the orchestrator.
6. Exit phrases match EXACTLY after normalization, never by substring.
7. Triage uses structured output: an LLMProvider must honor
   `ChatRequest.schema` (a dataclass type) and return an instance of it.
   The LLM port is conversation-based: build ChatRequest with the session
   history; do not flatten conversations into a single prompt string.
8. A triage decision pointing to an unknown department must degrade to the
   low-confidence reply, never raise.
9. Keep the test suite runnable with zero dependencies (programmatic
   configs); PyYAML is used only by `load_tenant` and the demo.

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

- Python >= 3.10. Runtime dependencies: PyYAML only. The hand-rolled YAML
  fallback parser was removed on purpose: hand-parsing YAML is a bug factory;
  configs are validated in `config.py` with clear ValueError messages.
- Public docs in English; README is the entry point, docs/DESIGN.md is the
  rationale, docs/adr/ holds the decisions, docs/ROADMAP.md the plan,
  CLAUDE.md adds Claude Code operational context.
