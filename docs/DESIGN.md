# deptbot — Design Document

This document explains the idea behind deptbot, its architecture, the main
usage scenarios, and the reasoning behind key design decisions. It is written
so that a developer (or an AI coding agent) can pick up the project cold and
understand not just *what* the code does, but *why* it is shaped this way.

> **Status note.** This document describes the original design and the code as
> it is today. The decisions for the next stage (LLM port, routing, slots,
> identity, RAG, config, tests, gateway) are in [adr/](adr/README.md), and the
> order of work is in [ROADMAP.md](ROADMAP.md). Where an accepted ADR and this
> document differ, the ADR is the target and this document is updated by the
> pull request that implements it.

## 1. The idea

deptbot is a reusable foundation for website chatbots that an agency or
consultant can deploy for many clients ("tenants") at different levels:

- One client needs a simple FAQ bot.
- Another needs order support wired to their backend.
- A third needs a documentation bot built on RAG.

The framework must let you serve all of them from **one small core**, where
every client-specific difference lives in a **YAML config** or in a small
**plug-in class**, never in core code.

Three principles drive everything:

1. **Config over code** for per-client behavior.
2. **Ports & adapters** for anything replaceable (LLM, vector store, ...).
3. **No premature abstraction**: a port exists only when two realistic
   implementations are in sight.

## 2. Core concepts

| Concept | Where | Meaning |
|---|---|---|
| Tenant | config | One client deployment: welcome message, components, departments. |
| Department | config | A "reparto": order support, FAQ, documentation, ... |
| Handler | code | The logic of a department (`faq`, `rag`, `custom`). |
| Session | core | Per-conversation state: current department, sticky flag, core data, history. |
| Core data | session | Key facts extracted at triage or later (order_id, email, ...) carried across turns. |
| Triage | orchestrator | Classify a message against departments + extract core data. |
| Sticky session | orchestrator | A conversation that entered a department stays there until an explicit exit or transfer. |
| Port | core | A Protocol the core depends on; implementations register by name. |
| Registry | core | Maps (port, name) -> class; config selects implementations by name. |

## 3. Architecture

```
Widget (embed JS)  (per client)
   |
FastAPI gateway    (one process, many tenants)
   |
Orchestrator
   |-- triage: LLM classifies message against departments (structured output,
   |           with the conversation history for context)
   |           + extracts core data
   |-- handoff: session enters a department (sticky or not)
   |-- sticky dispatch: messages go straight to the department, no re-triage
   |-- per-turn dispatch: non-sticky departments re-triage every message
   |-- exit phrase: checked before any handler -> back to triage
   |-- transfer: handler signals "not my topic" -> re-triage the SAME message
   |             (FAQ: no match; RAG: nothing retrieved; custom: own logic)
   +-- exit: handler signals "task finished" -> back to triage next message

Department handlers (one per configured department):
   faq    -> Q/A list matching
   rag    -> vector store retrieval + LLM synthesis
   custom -> your Python code (client APIs: orders, CRM, tickets...)

Ports (Protocols in ports.py), resolved via registry from tenant config:
   LLMProvider, EmbeddingProvider, VectorStore, MemoryStore, Handler
```

## 4. The sticky session pattern

The central behavioral decision. Three routing models coexist:

- **Per-turn triage** (`sticky: false`, the default): every message is
  classified again. Right for one-shot departments like generic FAQ; core
  data survives across turns so nothing is lost.
- **Sticky department** (`sticky: true`): the orchestrator runs only at the
  start (classify + extract core data) and on exit/transfer. Everything in
  between belongs to the department.
- **Transfer** (`HandlerResult.transfer=True`): the user changed topic
  without saying so; the current message is re-triaged immediately.

Why sticky matters (the reference scenario):

> A user asks about their order. The orchestrator recognizes the intent and
> extracts the order id ("core data"). The conversation enters the order
> support department, where the user is effectively "logged in": every
> follow-up ("and when does it arrive?", "can I change the address?") is
> answered by that department directly, without re-classification, without
> losing context. Only an explicit exit ("back to the menu") or a topic
> change (transfer) hands control back to the orchestrator.

### Session state machine

```
TRIAGE -> REPARTO (sticky) --exit phrase--> TRIAGE
              ^ every message stays here
              +--transfer (topic change)--> other department (same message)
                                         or stays here (transfer declined)
```

- In triage: low-confidence classification asks the user to rephrase; an
  unknown department id degrades to the same reply (never a crash).
- On exit or transfer: core data is kept (clearable per tenant policy).
- Exit phrases are checked by the orchestrator before the handler is
  called, so every department type (FAQ, RAG, custom) can be left. They come
  from the department's `exit_phrases`, else the tenant's (default: "menu",
  "torna al menu", "esci"); the reply is the tenant's `exit_reply`. They
  match **exactly** after normalization (lowercase, punctuation stripped),
  never by substring: "ho un altro ordine" is not an exit.
- A transfer triages the same message with the current department removed
  from the catalog. At most one transfer per message: if no other
  department takes it, or that department transfers too, the transfer is
  declined, the session stays where it was, and the reply is the tenant's
  `out_of_scope_reply`. The pipeline is a bounded sequence, not a recursive
  call, and the session is committed once at the end of the turn, so a
  transfer can neither loop nor lose a sticky session (ADR 0002).
- A non-sticky department is triaged on every message; the session keeps
  it as the last department (for tracing) until another one is chosen.

## 5. Scenarios

### S1 — FAQ bot (simple client)
Config: one `faq` department, `sticky: false`. No LLM needed at all if
the FAQ match is keyword-based; `match: llm` lets the model pick the entry.
`reply: fixed` sends the entry as written (a manual); `reply: composed` lets the
model fit the reply to the visitor, from the entries only, with figures and
addresses checked in code (a company or a professional, ADR 0012).

### S2 — Order support (business client)
Config: `custom` handler, `sticky: true`, `extract: [order_id, email]`.
The custom handler calls the client's order API. Core data arrives via the
session (at triage or from a later message) so the user never repeats
their order number; a newer order number replaces the stored one. Until
declared slots (ADR 0003) the demo handler takes a number as an order id
only next to an order cue ("ordine", "spedizione") or as a short answer
right after it asked for the number, so a postcode is not an order.

### S3 — Documentation bot (RAG)
Config: `rag` handler + a vector store component. The store is chosen per
tenant: `in_memory` for demos, Qdrant/pgvector self-hosted, or an external
SaaS (Pinecone, Weaviate) for one specific client — registered as a plug-in,
selected in that tenant's YAML only.

### S4 — Multi-tenant deployment
One process serves N tenants. Sessions carry the tenant id; handlers and
components are resolved from the tenant's config. Two clients can use two
different vector stores with zero core changes.

### S5 — Handoff to a human
(not yet implemented) A `custom` handler that cannot resolve the request
can return `exit=True` with a flag, letting the orchestrator route to a
handover department (email, ticket creation, live chat link).

## 6. Extension points

Register a component in your own package (or a separate distribution):

```python
from deptbot.registry import register

@register("vector_store", "pinecone")
class PineconeStore:            # must satisfy the VectorStore Protocol
    def upsert(self, tenant, docs): ...
    def search(self, tenant, query, k=4): ...

@register("llm", "mistral")
class MistralLLM:
    def chat(self, request): ...   # ChatRequest -> LLMResponse
```

Select it in one tenant's YAML:

```yaml
components:
  vector_store: pinecone   # this client uses an external service
```

Rules of thumb:

- Handler-specific settings go under the department's `options:` key. The
  handler declares them as a nested `Options(HandlerOptions)` Pydantic model;
  the loader validates them and the handler reads `dept.options`.
- Modules that register a tenant's components are listed in the tenant's
  `plugins:` and imported by `load_tenant`, so validation sees the same
  registry as the running bot.
- Handlers are constructed as `cls(dept: DepartmentConfig, config: TenantConfig)`.
- The core never imports a concrete component; everything goes through the registry.

## 7. Design decisions (and why)

- **Why ports + registry instead of direct imports?** Reuse across clients
  is the product. A consultant must be able to say "for this client use
  Pinecone, for that one Qdrant" without forking the framework.
- **Why YAML per tenant?** Deployment for a new client should be a file, not
  a code change. YAML is reviewable, diffable, and handable to non-devs.
- **Why a conversation-based LLM port (v2)?** The first port
  (`complete(prompt, schema)`) was too poor for a chatbot: no history, no
  tools. The port is now `chat(ChatRequest) -> LLMResponse` with messages,
  structured output and optional tools, because triage needs conversation
  context ("e quando arriva?" is unclassifiable without history) and custom
  handlers will want tool calling. **Streaming is deliberately not in the
  port**: it is a gateway delivery concern, and by our own rule no second
  implementation needs it yet; a plug-in may expose streaming as an extra.
- **Why structured output for triage?** The classifier must return a strict
  contract (department, confidence, core_data) or routing becomes fragile.
  Any LLM provider plugged in must honor the `schema` argument.
- **Why exact-match exit phrases and a transfer flag?** Substring matching
  made "ho un altro ordine" exit the department — a real class of bug. Exact
  match plus transfer handles both explicit exits and silent topic changes.
- **Why did the hand-rolled YAML fallback parser get removed?** It was a
  bug factory (inline lists, quotes, nested items all bit us once). PyYAML
  is a tiny, ubiquitous dependency. Validation is Pydantic models with
  unknown keys forbidden, for the same reason (ADR 0006): a typo like
  `stiky: true` must fail to load, not become a silent option.
- **Why dependency-free defaults?** The core must clone-and-run: mock LLM
  and in-memory store make the test suite and the demo work without keys or
  services. Real components are opt-in.
- **Why not Rasa/Botpress?** Those are good platforms; deptbot exists to own
  the triage/sticky/multi-tenant lifecycle in a small codebase you can read
  in an afternoon, and to swap any piece for an external service on demand.
- **Why no abstractions for X?** Only ports with two realistic
  implementations in sight get abstracted. Everything else stays concrete
  until the second use case arrives.

## 8. Security note: core data is NOT authentication

The order-support scenario treats "knows the order id" as being effectively
logged into the department. That is a demo convenience and a real-world
hazard: order ids are guessable and must never authorize anything. Before
any production deployment:

- Add an `AuthGateway` port (cookie/JWT of the client's site) and attach the
  verified identity to the session at triage.
- Treat unverified `core_data` as hints to confirm, not as identity.
- Define a per-tenant GDPR policy: what core data may persist in the session
  store, for how long, and what `leave()` must erase.

This is an explicit roadmap item, not a done feature.

## 9. Roadmap

The detailed, step-by-step plan is in [ROADMAP.md](ROADMAP.md); its first
milestone is the pilot (FAQ plus lead capture, ADR 0009). The list below is
the original high-level outline.

- [ ] LLM provider plug-ins (Mistral, OpenAI, Ollama)
- [ ] FastAPI gateway + WebSocket streaming (streaming enters here, not in the port)
- [ ] Web widget (embed script)
- [ ] AuthGateway port + GDPR session policy
- [ ] Vector store plug-ins (Qdrant, pgvector, Pinecone)
- [ ] Redis/Postgres session store
- [ ] Human handoff department
- [ ] Admin UI for tenant configs

## 10. Running and testing

```bash
pip install -e ".[dev]"         # runtime deps: PyYAML, Pydantic
deptbot validate configs/*.yaml # strict config check, also run in CI
pytest                          # conversation dialogues + unit tests
python examples/run_demo.py     # interactive demo with the mock LLM
```

The demo tenant config lives in `configs/demo.yaml`. The test suite runs
conversation dialogues (`tests/dialogues/`, see ADR 0007) against that same
file, so the shipped config and the tested one cannot drift. Dialogues that
reproduce a known bug are marked `xfail` (strict) until the fixing step.
