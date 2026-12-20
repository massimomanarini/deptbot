# ADR 0007 — Conversation regression tests

Status: Accepted (2026-12-20)

## Context

- The suite is one file, `tests/test_sticky.py`, with configs built in Python.
  Since the last round of fixes it no longer loads `configs/demo.yaml`. The
  demo config and the test config have already drifted: the demo has the exit
  phrase "altro" and an `extract` list, the test config has neither.
- The mock LLM classifies by keywords that match the demo's department ids.
  Tests therefore check the mock as much as the orchestrator, and cannot
  express "the classifier returned X with confidence 0.4".
- Every bug found so far was a conversation: a sequence of messages after
  which the bot was in the wrong state. None of them was caught by a test
  before a human or a review ran the dialogue by hand.
- Development is going to be delegated to coding agents. An agent told to
  "fix X" will make the existing tests pass. Whatever the tests do not pin
  down is free to break.
- There is no CI.

## Decision

### Dialogues are data

A dialogue is a YAML file, grouped by tenant:

```
tests/dialogues/demo/order_switch.yaml
```

```yaml
config: configs/demo.yaml
title: A new order number replaces the previous one
turns:
  - user: "ordine 12345"
    llm:
      - triage: {department: assistenza_ordini, confidence: 0.9, slots: {order_id: "12345"}}
    expect:
      department: assistenza_ordini
      slots: {order_id: "12345"}
      reply_contains: ["12345"]
  - user: "ho un altro ordine, il 99999"
    llm: []                              # sticky: no LLM call is allowed
    expect:
      department: assistenza_ordini
      slots: {order_id: "99999"}
      reply_contains: ["99999"]
      reply_not_contains: ["12345"]
```

One pytest module discovers every file and runs each as a test case. A
failing dialogue prints the transcript up to the failing turn with the
expected and actual state.

Assertions available per turn: `department`, `sticky`, `slots`, `events`
(`transferred`, `transfer_declined`, `exited`, `login_required`, `verification_required`),
`tools_called`, `sources`, `reply_contains`, `reply_not_contains`,
`reply_is` (a text key such as `texts.exit`). Assertions on state and events
are preferred; assertions on wording are used only for facts that must appear
in the reply.

### Tier 1: scripted, deterministic, runs on every PR

The `llm:` list scripts what the model returns for each call of the turn, in
order: a triage decision, a tool call, a text. The scripted double

- returns the next scripted response,
- **fails the test if the core makes a call that is not scripted**, and
- fails if scripted responses are left unused.

This turns the product's rules into mechanical checks. "A sticky department
never re-triages" is `llm: []`. "At most one transfer per message" is a turn
with exactly two scripted triage decisions. Tier 1 tests the core's logic
given the model's output. It needs no network and no key, and it gates every
merge.

### Tier 2: live evaluation, on demand

The same files, run with `--live` against the tenant's real provider. The
`llm:` scripts are ignored; the `expect` blocks are checked, restricted to
state and events. Each dialogue runs several times and the report gives a
pass rate per dialogue, compared to a stored baseline.

Tier 2 is what detects a prompt change or a model change that makes triage or
transfer worse. Tier 1 cannot see that, by design. Tier 2 costs money and is
not deterministic, so it does not gate merges: it runs manually before a
release, when a prompt template or the default model changes, and before a
tenant goes live.

### Rules

1. **A bug is fixed test-first.** The PR first adds the dialogue that
   reproduces it and shows it failing, then the fix.
2. **Every tenant config in `configs/` is loaded and validated in the suite**
   and has at least one dialogue per department, covering entry, a follow-up,
   exit and a topic change.
3. **A new behavior comes with its dialogue.** A roadmap step is done when the
   dialogues listed for it pass.
4. **An existing dialogue is never edited to make a change pass**, unless the
   PR description says which expectation changed and which ADR or owner
   decision justifies it.
5. Unit tests are still used for pure functions (normalization, slot
   validation, chunking, config errors).

### CI

GitHub Actions on every pull request: install with the `dev` extra, run
`ruff`, `deptbot validate configs/*.yaml`, and `pytest`. Tier 2 is a manually
triggered workflow that reads the provider key from repository secrets.

## Consequences

- The orchestrator must return a structured `TurnResult` with events
  (ADR 0002), otherwise the dialogues would have to guess state from text.
- The existing tests are converted to dialogues over `configs/demo.yaml`. The
  programmatic `make_cfg()` disappears, and with it the drift between the
  tested config and the shipped one.
- Writing a new tenant now includes writing its dialogues. That is also the
  acceptance document to show the client.
- A reviewer can read a PR's dialogue files and know what behavior changed
  without reading the code.
