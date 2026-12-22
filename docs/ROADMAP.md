# Implementation roadmap

This plan turns the decisions in [adr/](adr/README.md) into small steps. It is
written to be executed by a coding agent, one step per pull request.

## Rules for every step

1. One step, one PR. Do not start a step whose prerequisites are not merged.
2. Add the listed dialogues first and see them fail, then implement
   (ADR 0007). Until step 2.4 the dialogue format has no `llm:` script and
   uses the keyword mock.
3. A step is done when its dialogues and the whole suite pass, and
   `AGENTS.md`, `CLAUDE.md`, `DESIGN.md` and `README.md` describe the code as
   it is after the PR.
4. Do not widen the step. Something that looks wrong outside the step's scope
   goes into the PR description as a note, not into the diff.
5. Steps marked **needs decision** wait for an answer in
   [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md).

"Delegable" says whether the step is suitable for a weaker agent once the
steps before it are merged: the interface is fixed, the scope is one or two
files, and the dialogues decide pass or fail.

---

## Milestones

The project owner's use cases are of two kinds, both read-only. The phases
keep their numbers; the milestones say in which order they are worked.

- **M0 — Pilot: FAQ and lead capture on a real website.** The pilot phase
  below, worked first. It takes the shortest path to a bot that answers
  FAQs and sends a lead to the client's webhook, with a real LLM provider in
  the EU, behind an HTTP gateway and a web widget. It builds the pieces of
  later steps it needs in their simplest form (noted per step) and does not
  wait for the rest of phases 2 to 7.
- **M1 — Public bot: FAQ and documents.** Phases 1, 2, 3, then 6, then 7
  (without step 5.3). Before going live it also needs step 5.2 (session
  lifetime and logging) and the external GDPR review.
- **M2 — Reserved-area bot.** Phases 4 and 5, including step 5.3.

---

## Pilot phase — FAQ and lead capture (milestone M0)

ADR 0009, plus the minimum of ADR 0001 and ADR 0008. Steps P.1 to P.6 are
generic framework code. The pilot tenant is built in this repository with
invented data from the project owner (`configs/siti-veloci.yaml`); secrets
live only in environment variables.

Deferred until after the pilot, because the pilot does not need them: 2.2
(texts out of the core: the pilot is Italian only), 2.3, 2.4 (scripted LLM:
the pilot is tested with a keyword mock), 2.5, the async port and streaming
(3.1, 3.4: replies are short), phases 4 to 6.

### P.1 Output port and `webhook` connector

ADR 0009. `Output` port, `outputs:` section of the tenant config, `webhook`
connector (GET or POST, JSON or form body, parameter templates, `${ENV}`
secrets, timeout, retries on network errors and 5xx), standard library only.
Tests: unit tests with a local HTTP server: GET query string, POST JSON, POST
form, 5xx retried then success, 4xx not retried, timeout, missing secret.
Config tests: unknown output type, form pointing to an undeclared output.

### P.2 `form` handler

ADR 0009. Fields with types and validation, optional fields, consent,
confirmation, submit through an output, `exit=True` at the end, extraction
`simple` and `llm` (the model proposes field values as structured output,
the code validates them and asks the next question).
Dialogues on a test tenant with a recording output: happy path, invalid
email asked again, optional field skipped, consent refused (nothing sent),
confirmation "no" restarts, "annulla" abandons (nothing sent), output failure
gives the `failed` text, a form re-entered later starts over. Unit tests with
an LLM double for `extract: llm`: two fields in one message, an invalid value
proposed by the model is not kept, fields given in the first message.

### P.3 Example tenant: web agency FAQ plus lead

`configs/siti-veloci.yaml` (invented contents): FAQ on price, features and
delivery times, a `contatto` form department, a webhook output. The keyword
mock learns to triage any tenant from the departments' `examples`, so the
tenant is testable without a real LLM.
Dialogues: `siti-veloci/faq_price`, `siti-veloci/faq_then_lead`,
`siti-veloci/lead_from_first_message`, `siti-veloci/lead_cancelled`.
`examples/webhook_receiver.py` prints what the webhook receives, for local
trials.

### P.4 Real LLM provider in the EU — vendor is Q1

A subset of step 3.5: an OpenAI-compatible chat adapter (standard library
HTTP, structured output through JSON mode, timeout, `LLMError`), with the
base URL, model and the environment variable holding the key in the tenant
config. Default settings point at an EU-hosted vendor; which one is the
owner's decision (Q1). The FAQ handler gains `match: llm`: the model answers
only from the listed entries, or says none applies (transfer).
Tests: unit tests against a local fake server. A manual script runs the
example dialogues against the real provider.

### P.5 HTTP gateway

A subset of steps 5.2, 7.1, 7.2 and 7.3, as the `deptbot[server]` extra:
the endpoints of ADR 0008 with the reply as a server-sent event stream (one
`delta`, then `final`), in-memory sessions with idle expiry and a per-session
lock, allowed origins, maximum message length and a simple per-IP rate
limit. No transcripts are stored; one log line per turn without message
text.
Tests: the dialogue suite runs through the HTTP API with a test client.

### P.6 Web widget

Step 7.4: one script tag, chat bubble, session, menu button, notice that the
user is talking to an automated assistant with the privacy link.
Test: a page served by the gateway in development mode.

### P.7 Guide in Italian

`docs/guida/`: a practical guide for people who are not developers. How to
download and start the bot, then one section per part of the tenant config:
FAQ (where questions and answers go), data collection (which fields, how the
model asks for them, consent), the output connection (GET, POST or webhook,
the URL, the parameter mapping, where the secrets go). Every example in the
guide is a config that `deptbot validate` accepts, checked by a test.

Extended on 2026-12-21, asked by the project owner: `docs/guida/agenti/`, for
the AI agents that build the clients' bots (method, full key reference,
recipes, plug-ins, testing and errors). Tests keep its tables equal to the
config models and run its examples.

### P.9 Abuse limits

Asked by the project owner on 2026-12-21; to be done before P.8. ADR 0004
("Abuse limits") and the rest of step 7.3 that the pilot needs. In the
tenant's `server:` section: a lower default rate (10 per minute per visitor),
`reply_delay_seconds` (minimum reply time, waited on the event loop; a message
sent before the reply is refused), messages per session, per visitor per day
and per tenant per day (above them: `limit_reply`, no model call), open
sessions. `deptbot serve --trusted-proxies`. The form refuses obviously
invented phone numbers and throw-away mailboxes.

The daily limit counts messages, not tokens, and lives in memory: the token
budget and usage accounting of ADR 0004 and ADR 0008 stay in step 7.3.
Tests: `tests/test_limits.py`, dialogue `form/fake_contacts_refused`.

### P.10 Claude as a second LLM provider

Asked by the project owner on 2026-12-21, to test the bots locally with the
Claude API; Mistral stays the default (Q1). A `claude` LLM on Anthropic's
Messages API (extra `deptbot[claude]`), `--llm` and `--model` to try a tenant
on another provider without editing it, and `deptbot check` to see whether
the real model answers (the FAQ keyword fallback now logs a warning).
Tests: `tests/test_claude.py`, the real SDK against a local fake API.

### P.11 Telegram channel

Asked by the project owner on 2026-12-21. ADR 0010: a `telegram:` section in
the tenant config, long polling inside `deptbot serve`, sessions and limits
shared with the web gateway (`gateway.py`, moved out of `server.py`).
Tests: `tests/test_telegram.py`; the pilot's and the form's dialogues also run
through the Telegram channel.

### P.12 Review mode

Asked by the project owner on 2026-12-21. ADR 0011, the "optional transcript
with redaction" of step 5.2: a `review:` section in the tenant config, masked
conversations in local files with automatic deletion, `deptbot review` to read
them.
Tests: `tests/test_review.py`; the pilot's and the form's dialogues run with
review on and leave no contact data on disk.

### P.13 Composed FAQ replies

Asked by the project owner on 2026-12-22. ADR 0012: `reply: composed` and
`instructions` on the `faq` handler; both example tenants and the guide's
recipes use it. `fixed` stays the default.
Tests: `tests/test_faq_replies.py`, whole turns with a scripted model.

### P.8 Deployment — needs decision (Q2)

Container image, configs and plug-ins mounted or baked in, secrets from the
environment, EU hosting.

---

## Phase 1 — Fix what is broken today

No new architecture. Behavior of the existing code is corrected and pinned.

### 1.1 Dialogue runner, demo config under test, CI

- Add `tests/test_dialogues.py`: discovers `tests/dialogues/**/*.yaml`, loads
  the config named in each file with `load_tenant`, runs the turns, checks
  `department`, `sticky`, `core_data`, `reply_contains`,
  `reply_not_contains`.
- Convert every test in `tests/test_sticky.py` into a dialogue over
  `configs/demo.yaml`. Keep `test_sticky.py` only for the two tests that use a
  custom LLM double.
- Add the dialogues for the known bugs (steps 1.2 to 1.4), marked as expected
  failures, strict, so each later step removes a marker.
- Add GitHub Actions: `pip install -e ".[dev]"`, `pytest`.
- `AGENTS.md` rule 9: the suite needs the `dev` extra.

Dialogues: `demo/order_entry`, `demo/order_followup_sticky`,
`demo/order_id_given_later`, `demo/exit_exact_phrase`,
`demo/exit_not_substring`, `demo/faq_then_order`, `demo/faq_answer`,
`demo/transfer_to_faq`.
Delegable: no (sets the pattern for everything after).

### 1.2 The newest order number wins; a postcode is not an order

- In `CustomHandler`: the value found in the current message takes precedence
  over the stored one. A number counts as an order id only next to an order
  cue or when the previous bot turn asked for it (ADR 0003, stopgap).

Dialogues: `demo/order_switch` ("ordine 12345", then "ho un altro ordine, il
99999": reply mentions 99999 and not 12345), `demo/postcode_is_not_order`
("ho un problema con un ordine", then "abito a Milano, cap 20121":
`order_id` stays unset), `demo/bare_number_after_prompt` (bot asks for the
number, user answers "12345": captured).
Delegable: yes.

### 1.3 Routing pipeline: one commit per turn, bounded transfer

- Rewrite `Orchestrator.handle` as the non-recursive pipeline of ADR 0002,
  steps 3 to 6, with the current sync signatures. Remove the duplicate result
  handling in `_triage` and `_dispatch`.
- Transfer triages with the current department excluded. At most one transfer
  per message. A declined transfer keeps the session in its department and
  replies with a new `out_of_scope_reply` tenant setting.

Dialogues: `demo/transfer_declined_keeps_department` ("ordine 12345", then
"quanto paga il corriere?": still in `assistenza_ordini`), plus two unit
tests with LLM doubles: two departments that always transfer terminate with
the out-of-scope reply and no `RecursionError`; a transfer never changes the
session when it is declined.
Delegable: no.

### 1.4 Exit and "not mine" for every handler

- The orchestrator checks exit phrases (department list, else a tenant-level
  `exit_phrases`) before calling any handler, and produces the exit reply
  from a tenant setting. Remove exit handling and `EXIT_SUFFIX` from
  `CustomHandler` and the orchestrator.
- `FAQHandler` returns `transfer=True` when nothing matches; `RAGHandler` when
  retrieval is empty.

Dialogues: `sticky_faq/exit_works` and `sticky_rag/exit_works` (a small test
tenant with `sticky: true` on FAQ and RAG: "menu" returns to triage),
`sticky_faq/no_match_transfers` (an order question inside the sticky FAQ
reaches the order department), `demo/faq_no_match_out_of_scope`.
Delegable: no.

---

## Phase 2 — Foundations

### 2.1 Strict config with Pydantic, `deptbot validate`

ADR 0006. Models with `extra="forbid"`, `options:` key with per-handler
`Options` models, cross-checks, `version`, `plugins`, the `validate` command,
and the CI step. Migrate `configs/demo.yaml`.
Tests: unit tests, one per error (unknown key, unregistered handler, duplicate
id, sticky department without exit phrase). A fixture with `stiky: true` must
fail to load.
Delegable: yes.

### 2.2 Texts out of the core

ADR 0006. `language`, `texts`, `locales/it.yaml`, `locales/en.yaml`; prompt
templates in English with the tenant language as a parameter.
Dialogues: `demo_en/*` (the demo with `language: en` answers with the English
texts), `demo/texts_override`. A test greps `src/` for the old Italian
strings.
Delegable: yes.

### 2.3 Clean-up

Delete `build_orchestrator` and `TriageDecision`; move the keyword mock and
the mock order backend to `tests/` and `examples/`.
Delegable: yes.

### 2.4 `TurnResult`, events, scripted LLM

ADR 0002 and 0007. `handle` returns `TurnResult`; the dialogue runner gains
`llm:` scripts, `events`, and failure on unscripted or unused calls. Rewrite
the existing dialogues with scripts. Remove the expected-failure mechanism
and the keyword mock from the suite.
Delegable: no.

### 2.5 Tenant runtime

ADR 0008. `TenantRuntime`, handlers constructed as `(dept, runtime)`, shared
components. Replaces `bootstrap()`.
Test: the RAG handler and an ingestion call see the same store instance.
Delegable: yes.

---

## Phase 3 — LLM port

### 3.1 Async port and new data model

ADR 0001. `async chat`, `Message` with tool fields, `ToolCall`, `Usage`,
`LLMError`, timeouts. Orchestrator and handlers become async. `TurnResult`
carries usage. `texts.error` on `LLMError`.
Dialogues: `demo/llm_error_keeps_session` (scripted error: reply is the error
text, session unchanged).
Delegable: no.

### 3.2 Structured output validated by the core

`chat_structured` with one retry; triage uses it.
Dialogues: `demo/triage_invalid_then_valid` (first scripted output invalid,
second valid: routed), `demo/triage_invalid_twice` (low-confidence reply).
Delegable: yes.

### 3.3 Tool loop helper

`ToolSet`, `@tool`, `run_tools` with `max_steps` and argument validation.
Unit tests with a scripted LLM: one call, two calls, unknown tool, invalid
arguments, tool raises, step limit.
Delegable: yes.

### 3.4 Streaming through handler and orchestrator

`stream_chat`, handler reply streams, `Orchestrator.stream`, first-chunk
commit rule.
Dialogues gain a `stream: true` mode that collects deltas and checks that
they concatenate to the final reply. Unit test: a transfer tool call after the
first text chunk is ignored.
Delegable: no.

### 3.5 First real provider adapter and live evaluation — needs decision (Q1)

OpenAI-compatible adapter as `deptbot[openai]`; `--live` mode of the dialogue
runner with pass rates and a baseline; manual CI workflow.
Delegable: the adapter yes, the evaluation runner no.

---

## Phase 4 — Slots and the agent department

### 4.1 Declared slots

ADR 0003. `slots:` in config, single write function, triage extraction driven
by `extract`.
Dialogues: `demo/slot_invalid_dropped` (classifier returns an order id that
does not match the pattern: not stored), `demo/slot_unknown_dropped`,
`demo/slot_newest_wins_at_triage`.
Delegable: yes.

### 4.2 `agent` handler

ADR 0002. Instructions and tools from YAML; tool arguments written back to
slots.
Dialogues: `demo_agent/order_status_via_tool`, `demo_agent/order_switch`
(second `get_order` call with 99999), `demo_agent/no_tool_needed`.
Delegable: no.

### 4.3 `transfer_to_triage` tool

Injected by the core; maps to `transfer=True`.
Dialogues: `demo_agent/transfer_to_faq`, `demo_agent/transfer_declined`,
`demo_agent/single_department_has_no_transfer_tool`.
Delegable: yes.

### 4.4 Demo moves to the agent handler

`configs/demo.yaml` uses `handler: agent` with `demo.get_order`. Delete
`CustomHandler`, `TRANSFER_TOPICS` and the stopgap of step 1.2. Document how
to write a custom handler class for the cases an agent does not fit.
Delegable: yes.

---

## Phase 5 — Identity and privacy

Must be merged before any tool reads real client data.

### 5.1 Assurance levels and tool permissions

ADR 0004. Session identity (`anonymous`, `authenticated`), `requires` on
tools and departments, the check in `ToolSet`, the user id passed to tools as
context and never as a model argument. The demo's order tools read only the
authenticated user's orders. Dialogues can set a test identity per file.
The `verified` level is not built in this step.
Dialogues: `demo_agent/anonymous_gets_login_required`,
`demo_agent/authenticated_order_status`,
`demo_agent/cannot_read_other_users_order` (the model is scripted to ask for
an order of another user: the tool returns nothing),
`demo_agent/identity_expired_drops_to_anonymous`.
Delegable: no.

### 5.2 Session lifetime, bounded history, redacted logging

Idle expiry, history window, turn log without text. The optional transcript with
redaction is done (P.12).
Unit tests for expiry, the window and the redactor.
Delegable: yes.

### 5.3 Signed identity token

ADR 0004. Token verification in the gateway (signature, expiry, tenant), key
per tenant from the environment. Built together with step 7.2.
Tests: valid, expired, wrong tenant, wrong signature, no token.
Delegable: yes.

---

## Phase 6 — RAG

### 6.1 Retriever port, tenant-prefixed collections, scores

ADR 0005. New signatures, `ScoredDoc`, `min_score`, the core builds the
collection name.
Dialogues: `demo/rag_answer_with_sources`, `demo/rag_no_hit_transfers`. Unit
test: two tenants with the same collection name do not see each other's
documents.
Delegable: yes.

### 6.2 History-aware retrieval

Rewrite step, history in the answer call.
Dialogues: `demo/rag_followup` (scripted rewrite turns "e per il modello
grande?" into a standalone query; the retrieved source is the right one),
`demo/rag_first_turn_no_rewrite` (one LLM call only).
Delegable: yes.

### 6.3 Ingestion command

`knowledge:` in config, loaders for Markdown and text, chunking, stable ids,
deletion of stale chunks, `deptbot ingest`.
Unit tests: chunking, idempotent re-run, changed and removed sources.
Delegable: yes.

### 6.4 First persistent vector store — needs decision (Q2)

Delegable: yes.

---

## Phase 7 — Gateway

### 7.1 Session store

ADR 0008. `SessionStore` port, in-memory implementation, versioning, per
session lock. Persistent implementation after Q2.
Tests: concurrent turns on one session are serialized; a session id is not
valid under another tenant.
Delegable: yes.

### 7.2 FastAPI gateway with SSE

The four endpoints, the exit action, `deptbot[server]`.
The dialogue suite gains an `--http` mode that runs the same files through
the API with a test client.
Delegable: no.

### 7.3 Limits and usage accounting

Origins, rate limits, message length, daily budget, usage per tenant.
Delegable: yes.

### 7.4 Widget

Embeddable script: session, streaming, menu button, automated-assistant
notice with privacy link.
Delegable: yes.

---

## Later

Human handoff department, low-confidence menu with `fallback_department`,
config reload without restart, one-time-code verification, admin UI, more
store and provider adapters.

## Critical path

M0 (pilot): `P.1 → P.2 → P.3 → P.4 → P.5 → P.6 → P.7 → P.9 → P.10 → P.11 → P.12 → P.13 → P.8`

M1: `1.1 → 1.2, 1.3 → 1.4 → 2.1 → 2.4 → 2.5 → 3.1 → 3.2 → 3.4 → 6.1 → 6.2 → 6.3 → 5.2 → 7.1 → 7.2`

M2: `3.3 → 4.1 → 4.2 → 4.3 → 5.1 → 5.3`

Steps 3.5, 6.4 and the persistent session store wait for Q1 and Q2.
