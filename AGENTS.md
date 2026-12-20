# AGENTS.md

Guidance for AI coding agents (Claude Code, Cursor, etc.) working on deptbot.

## Project layout

- `src/deptbot/` — the framework core. Keep it small and dependency-free.
  - `ports.py` — Protocols. The core depends ONLY on these.
  - `registry.py` — component registry. New implementations go in plug-ins,
    registered with `@register(port, name)`, never hard-imported by the core.
  - `session.py`, `orchestrator.py` — session state machine and triage.
  - `handlers/` — built-in department handlers (faq, rag, custom).
  - `defaults.py` — mock LLM + in-memory store (used by tests and demo).
- `configs/` — one YAML per tenant. Per-client behavior belongs HERE or in
  a plug-in, never in core code.
- `tests/` — runnable with pytest or plain python (`python tests/test_sticky.py`),
  with zero dependencies installed.

## Hard rules

1. Core imports only `ports.py` protocols; concrete components are resolved
   via `registry.build(port, name)` from the tenant config.
2. Do not add a new port unless two realistic implementations exist.
3. Do not add runtime dependencies to the core; extras go in
   `[project.optional-dependencies]` in pyproject.toml.
4. Handlers are constructed as `cls(dept, config)` where `dept` is a
   DepartmentConfig and `config` a TenantConfig; unknown YAML keys on a
   department arrive in `dept.options`.
5. Sticky routing semantics are the product's core feature: when a session
   is sticky, the orchestrator must NOT re-triage. See docs/DESIGN.md.
6. Triage uses structured output: an LLMProvider must honor the `schema`
   argument (a dataclass type) and return an instance of it.
7. Keep the demo running with zero dependencies: `python examples/run_demo.py`.

## Conventions

- Python >= 3.10, standard library + PyYAML (with a bundled fallback parser
  `yamlmini.py` for the config subset used by tenant files).
- Tests must pass with plain python (no pytest required).
- Public docs in English; the README is the entry point, docs/DESIGN.md is
  the rationale.
