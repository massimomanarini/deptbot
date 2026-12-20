# CLAUDE.md

Architecture rules and hard constraints live in AGENTS.md; this
file adds the quick operational context for Claude Code.

## Before you start

Read `docs/ROADMAP.md` and find the step you were asked to do. Read the ADRs
it cites in `docs/adr/`. The ADRs describe the target; AGENTS.md describes
the code today. Implement exactly one step, starting from its conversation
tests. Questions in `docs/OPEN_QUESTIONS.md` are for the project owner.

## Commands

```bash
pip install -e ".[dev]"       # runtime deps: PyYAML, Pydantic
pytest                        # dialogues in tests/dialogues/ + unit tests
deptbot validate configs/*.yaml tests/configs/*.yaml   # after any config edit
python examples/run_demo.py   # interactive demo with the mock LLM
```

## What to watch out for

- **Sticky semantics are the product.** A sticky session must never re-triage.
  A non-sticky department re-triages on every message. `transfer=True` on a
  HandlerResult re-triages the *current* message (user changed topic without
  saying so), at most once, with the current department excluded; a declined
  transfer leaves the session untouched. `Orchestrator.handle` is one
  non-recursive pipeline that commits the session once per turn; handlers
  see a draft. Details: docs/DESIGN.md section 4, ADR 0002.
- **Handlers speak to the orchestrator only via HandlerResult flags**
  (`exit`, `transfer`, `core_data`). Never import orchestrator internals
  from a handler.
- **Exit phrases are the orchestrator's job**, checked before the handler
  for every department type, and must match exactly (normalized: lowercase,
  punctuation stripped), never by substring: "ho un altro ordine" is not an
  exit. FAQ no-match and empty RAG retrieval return `transfer=True`.
- **The LLM port is conversation-based** (`chat(ChatRequest) -> LLMResponse`)
  with structured output via `schema` and optional tools. Streaming is
  intentionally not part of the port yet (see DESIGN.md decisions).
- **Configs are strict.** Unknown keys fail to load (`stiky: true` is an
  error, not an option). Handler settings go under `options:` and are
  validated by the handler's `Options` model.
- **`core_data` is not authentication.** Knowing an order id must not be
  treated as being logged in; see the security note in DESIGN.md.
- **Behavior is tested with dialogues** (`tests/dialogues/<tenant>/*.yaml`)
  over the real tenant configs. A bug fix starts with a dialogue that
  reproduces it; known bugs are marked `xfail: "<step>: <why>"` (strict), so
  the fixing PR must remove the marker. Never edit an existing dialogue to
  make a change pass (AGENTS.md rule 13).
