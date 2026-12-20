# ADR 0002 — Routing: exit and transfer owned by the orchestrator

Status: Accepted (2026-12-20)

## Context

Verified at `c0dd40f` by running the code against `configs/demo.yaml`:

1. **Exit and transfer exist only inside `CustomHandler`.** `FAQHandler` and
   `RAGHandler` never return `exit` or `transfer`. A FAQ or RAG department
   with `sticky: true` cannot be left: the user is trapped until the session
   dies. `exit_phrases` in YAML is read only by `CustomHandler`.
2. **The transfer loop guard drops the sticky session.** `_dispatch` calls
   `session.leave()` and then re-triages. If triage points back to the same
   department (or fails), the user gets the low-confidence reply and is now
   in triage. In the demo: "ordine 12345", then "quanto paga il corriere?"
   leaves the order department.
3. **Transfer can recurse without bound.** The guard only remembers the last
   department. Two departments that each transfer, with a classifier that
   alternates between them, recurse until `RecursionError`.
4. **Transfer detection is a keyword tuple** (`TRANSFER_TOPICS = ("cost",
   "prezzo", "orari", "paga")`) hardcoded in a handler. It encodes the demo
   tenant's other departments inside one department's code, and "paga"
   matches "pagamento del mio ordine".
5. **Two code paths apply results differently.** `_dispatch` appends
   `EXIT_SUFFIX` on exit; `_triage` does not, and calls `leave()` with
   different arguments.
6. The session is mutated step by step during a turn, which is what makes
   (2) possible.

## Options for who detects a topic change

**A. Keyword lists per department** (today). Cheap, wrong in both directions,
and per-tenant knowledge leaks into code.

**B. Classify every message, treat sticky as a strong prior.** The
orchestrator runs triage on every turn and leaves a sticky department only
above a high threshold. Uniform for all handler types, but it costs one extra
LLM call on every message of every sticky conversation, and it removes the
property the product is built on (a sticky department owns the conversation
and keeps its context).

**C. The department signals "not mine".** The handler that already
understands the message says so. For an LLM-backed department this is a
`transfer_to_triage` tool the model can call instead of answering, which
costs nothing extra. For deterministic handlers it is "no match".

## Decision

Option C, with the control flow moved into the orchestrator.

### Turn pipeline

One pipeline for every handler type. The session is not modified until step 6.

1. Record the user message.
2. **Exit check, in the orchestrator.** If the session is in a department and
   the normalized message equals one of the exit phrases (department list,
   else tenant default list), the turn is an exit. The handler is not called.
   The reply is `texts.exit`. The gateway also accepts an explicit exit action
   from the widget (a "menu" button), which takes the same path without
   depending on wording.
3. **Route.** In a sticky department: dispatch to it. Otherwise: triage.
4. **Call the handler.** It returns a `HandlerResult`:
   - a reply (complete or streamed), or
   - `transfer=True`: "this message is not mine", or
   - `exit=True` with a reply: "my task is finished" (for flows that end by
     themselves; exit phrases are no longer the handler's business).
5. **On transfer:** triage the same message with the current department
   **removed from the catalog**.
   - Triage finds another department with enough confidence: dispatch there.
     If that handler also transfers, the transfer is declined as below. At
     most one transfer per user message.
   - Otherwise the transfer is declined: the session **stays where it was**
     and the reply is `texts.out_of_scope` (for example: "Da qui non posso
     aiutarti su questo. Possiamo continuare con il tuo ordine, oppure scrivi
     'menu'.").
6. **Commit** department, sticky flag, slots and history in one step.

Consequences of this shape: the loop guard cannot lose a session because
nothing was left before the outcome was known; recursion is impossible
because the pipeline is a bounded sequence, not a recursive call; exit works
identically for FAQ, RAG, agent and custom departments.

### What each built-in handler signals

| Handler | "Not mine" signal |
|---|---|
| `faq` | no entry matches above the threshold |
| `rag` | retrieval returns nothing above the score threshold |
| `agent` (new, see below) | the model calls `transfer_to_triage` |
| custom Python class | returns `HandlerResult(transfer=True)` by its own logic |

A no-match in a non-sticky department goes through the same step 5, so "I
found nothing in the FAQ" becomes a second chance at another department
instead of a dead end.

### The `agent` handler and `transfer_to_triage`

Today `handler: custom` resolves to a mock order-support class registered
under the name `custom`. That name is misleading: a real client's department
is its own class under its own name. The realistic shape of a business
department is an LLM with a system prompt and a few functions that call the
client's API. The core therefore gains one built-in handler:

```yaml
- id: assistenza_ordini
  handler: agent
  sticky: true
  options:
    instructions: "Aiuti i clienti con stato e problemi degli ordini."
    tools: [demo.get_order]
```

Tools are plain async functions registered with `@register("tool", name)` and
selected by name in YAML, so a new client is a YAML file plus a handful of
functions. When the tenant has more than one department the core adds the
`transfer_to_triage(reason)` tool automatically, with the other departments'
descriptions in its description so the model knows what "elsewhere" means.
The keyword tuple is deleted. The mock order handler moves to
`examples/` as the demo's tool set.

### Non-sticky departments

Unchanged in meaning: every message is triaged, with history, and slots
survive. The implementation stops "entering and leaving" a non-sticky
department on each turn; the session simply records the last department for
tracing.

### Low confidence

Triage below the threshold replies `texts.low_confidence`. After two
consecutive low-confidence turns the reply lists the departments by their
`label` so the user can pick one, and a tenant may name a
`fallback_department` (typically human handoff) to enter instead.

## Consequences

- `HandlerResult` keeps its three fields; their handling moves entirely to the
  orchestrator. Handlers lose `exit_phrases`.
- `Orchestrator.handle` returns a `TurnResult` (reply, department, sticky,
  events such as `transferred`, `transfer_declined`, `exited`, usage). Tests
  and logs read events instead of inferring them from text.
- The hard rule "sticky department never re-triages" becomes precise:
  triage runs in a sticky department only when its own handler signalled a
  transfer. The dialogue suite enforces it by failing on any unexpected LLM
  call (ADR 0007).
- With a weak model the `agent` handler may answer out-of-scope questions
  instead of transferring. That is a prompt and model quality issue, measured
  by the live evaluation tier, and the exit phrase remains a deterministic
  way out.
