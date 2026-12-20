# ADR 0006 — Config validation, tenant texts, dependencies, dead code

Status: Accepted (2026-12-20)

## Context

Verified at `c0dd40f`:

1. **Typos in YAML are accepted silently.** Any unknown key on a department is
   moved into `options`. A config with `stiky: true` and `exit_phrase: [menu]`
   loads without error as a non-sticky department with no exit phrases. A
   handler name that is not registered fails only when the first user message
   reaches that department.
2. **Italian user-facing text is hardcoded in the core:** `EXIT_SUFFIX` in the
   orchestrator, default `welcome` and `low_confidence_reply` in `config.py`,
   every reply in the three handlers, and the triage and RAG system prompts.
   A tenant in another language, or one that simply wants different wording,
   needs a code change, against the project's first principle.
3. **Dead or misplaced code:** `build_orchestrator` ignores the tenant's
   configured LLM and is used nowhere; `TriageDecision` duplicates
   `TriageSchema`; the default mock LLM in the core contains the demo
   tenant's department ids and keywords.
4. `AGENTS.md` rules 3 and 9 require a core with no runtime dependency beyond
   PyYAML and a test suite that runs with nothing installed. Validation is
   therefore written by hand, and the price of rule 9 was that the tests
   stopped loading `configs/demo.yaml`, so a broken demo config goes
   unnoticed.

## Decision

### Pydantic is a core dependency

Confirmed by the project owner on 2026-12-20. The core depends on PyYAML and Pydantic v2. `DESIGN.md` already argues that
"hand-parsing YAML is a bug factory"; hand-writing validation is the same
kind of work, and the same library gives the JSON schemas for structured
output and tool arguments (ADR 0001) and is required by FastAPI anyway. The
zero-dependency test suite is given up: the suite needs `pip install -e
".[dev]"`. Everything heavier stays an optional extra: `deptbot[server]`,
`deptbot[openai]`, `deptbot[pgvector]`, `deptbot[pdf]`.

### Strict tenant schema

- Tenant and department models use `extra="forbid"`. An unknown key is a load
  error naming the key and its location.
- Handler-specific settings live under an explicit `options:` key. Each
  handler declares an `Options` model, also strict, and the loader validates
  the department's `options` against it.
- The config has a `version` field so future format changes can be detected.

Cross-checks at load time, all failing with a clear message:

- every `handler`, component and tool name is registered;
- department ids are unique;
- `extract` refers to declared slots; slot patterns compile;
- `fallback_department` exists;
- a sticky department has at least one exit phrase (its own or the tenant
  default);
- every required text key is present for the tenant's language.

`deptbot validate configs/*.yaml` runs the same checks from the command line
and in CI. Plug-in modules that register a tenant's handlers and tools are
listed in the config (`plugins: [acme_bot]`) and imported by the loader, so
validation sees the same registry as the running server. Tenant YAML is
written by the operator, so importing the modules it names is acceptable.

### Texts and prompts

```yaml
language: it
texts:                      # optional overrides
  exit: "Va bene, torniamo al menu. Su cosa posso aiutarti?"
```

- The core ships `locales/it.yaml` and `locales/en.yaml` with every
  user-facing string under stable keys: `welcome`, `low_confidence`,
  `choose_department`, `exit`, `out_of_scope`, `error`, `unavailable`,
  `verification_required`, `login_required`, and the handlers' own (`faq.no_match`,
  `rag.no_answer`).
- A tenant picks a `language` and may override any key. No Python file in
  `src/` contains a user-facing sentence; a test enforces it for the known
  strings.
- System prompts are written in English, are templates in the package, and
  tell the model to answer in the tenant's language. A tenant can add
  `instructions` per department; replacing a core prompt template wholesale is
  possible but not encouraged, because the dialogue evaluations are tuned on
  the shipped ones.

### Clean-up

- Delete `build_orchestrator` and `TriageDecision`.
- Move the keyword mock LLM and the mock order backend out of `src/deptbot`
  into the test helpers and `examples/`.
- `bootstrap()` remains the single construction path until the tenant runtime
  of ADR 0008 replaces it.

## Consequences

- Existing configs must move handler keys under `options:` (`faq`,
  `collection`). Only `configs/demo.yaml` exists, so the migration is one
  file.
- `AGENTS.md` rules 3, 4 and 9 are rewritten by the PR that implements this.
- The first thing an agent does after editing a config is run
  `deptbot validate`, which makes config work safe to delegate.
