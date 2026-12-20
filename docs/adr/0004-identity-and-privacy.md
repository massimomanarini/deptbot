# ADR 0004 — Identity verification, tool permissions, PII and GDPR

Status: Accepted (2026-12-20)

This ADR sets the technical design. It is not legal advice. The project
owner will have the GDPR and AI Act points reviewed externally before the
first production deployment; this document is the input for that review.

## Context

- `DESIGN.md` section 4 describes a user who knows an order number as
  "effectively logged in". Section 8 already says this is unsafe and defers
  it to an `AuthGateway` port. Nothing is implemented.
- Order numbers are short and often sequential. A bot that answers "status,
  delivery date, address" to anyone who types a number is an enumeration
  oracle for the client's customer data.
- The full conversation, including emails, order numbers and whatever the
  user types, is kept in `session.history` with no limit, no expiry and no
  policy, and will be sent to a third-party LLM provider on every call.
- Once departments call client APIs through tools, the model decides which
  tool to call with which arguments. A model can be talked into things. A
  rule that exists only in a system prompt is not a control.

## Decision

### Three assurance levels

| Level | How it is reached | What it may unlock |
|---|---|---|
| `anonymous` | default | public information: FAQ, documents, opening hours |
| `verified` | the user supplies an identifier **and** a second fact known to the customer (order number + purchase email, or + postcode), and the **client's backend** confirms the pair | low-risk reads about that one record: status, expected delivery |
| `authenticated` | the client's site hands the widget a short-lived token signed by the client's backend; the gateway verifies the signature with the tenant's key | personal data and any action that changes something: address change, cancellation, refund request |

**Scope decided by the project owner (2026-12-20):** deployments are
read-only for now, and are of two kinds: public bots (`anonymous` only) and
bots inside a client's reserved area (`authenticated`). The `authenticated`
level is therefore built first. The `verified` level is kept in the design
for clients whose users are not logged in, and is implemented when the first
such client appears. Actions that change data are out of scope until a client
needs them; the confirmation rule below applies when they arrive.

Rules for `authenticated`:

- The token is issued by the client's backend for the logged-in user, is
  short-lived, and carries the user id and the tenant. The gateway verifies
  signature, expiry and tenant; the widget only forwards it.
- The verified user id is attached to the session by the gateway. Tools
  receive it from the core as context, **never as a model-supplied
  argument**, so the model cannot ask for another user's data.
- A department can declare `requires: authenticated`. Triage does not route
  an anonymous session to it and replies with `texts.login_required`.
- When the token expires the session drops back to `anonymous` and keeps its
  history.

Rules for `verified`:

- The comparison happens in the client's backend, in a single call that takes
  both values and returns either the record or nothing. The bot never fetches
  a record and then compares fields itself, because that would put data the
  user has not proved entitlement to inside the model's context.
- The same reply for "no such order" and "order exists but the email does not
  match", so the bot cannot be used to test which numbers exist.
- Attempts are limited per session and per IP (default five, then the
  department refuses further verification for the session).
- Verification is bound to the slot values it was made with. If the user
  switches to another order number, the new one is unverified (ADR 0003).

### Permissions are enforced by the tool layer

Every tool declares what it needs:

```python
@register("tool", "acme.get_order_status")
@tool(requires="verified", bound_to=["order_id"])
async def get_order_status(ctx, order_id: str) -> dict: ...
```

Before a tool runs, the core checks the session's level against `requires`,
and for `bound_to` slots checks that the argument equals the verified value.
If the check fails the tool is not executed and the model receives a fixed
"verification required" result, which leads it to ask the user for the second
fact. The model cannot bypass this by any wording, because the check is not in
the prompt.

Further rules:

- A tool returns only the fields appropriate for its level. Filtering is done
  by the tool or the client API, not by asking the model to withhold data.
- Tool results and retrieved documents are data. Text inside them is never
  treated as an instruction, and prompts say so, but the real protection is
  that nothing the model outputs can raise the session's level.
- Tools that change something (`requires="authenticated"`) also ask for an
  explicit confirmation turn from the user before executing.

### No `AuthGateway` port yet

By the project's own rule a port needs two realistic implementations. Token
verification is one concrete component in the gateway (signed JWT, key and
algorithm in the tenant's deployment settings). A port is introduced when a
second mechanism appears, for example a one-time code sent to the order's
email.

### Personal data in sessions and logs

- **Session lifetime.** Sessions expire after an idle period (default 30
  minutes, per tenant) and are then deleted, history and slots included.
  There is an endpoint to delete a session on request.
- **Bounded history.** Only the last N messages (default 20) are kept and
  sent to the model.
- **Logs contain no message text by default.** A turn log has ids,
  department, events, latency and token counts. Transcript storage for
  quality review is opt-in per tenant, with a retention period in days and
  redaction of emails, phone numbers and declared slot values applied before
  writing.
- **Session ids** are random, at least 128 bits, bound to the tenant, and
  never derived from user data. A session is only ever loaded together with
  its tenant id.
- **Secrets** (LLM keys, client API keys, token verification keys) are never
  in tenant YAML, which is reviewable and may be shared. YAML names an
  environment variable.
- **Sub-processors.** The LLM provider and any hosted vector store process
  the users' messages on behalf of the client. Each needs a data processing
  agreement. **All processing stays in the EU** (project owner's decision):
  a provider or store without a contractual EU processing commitment is not
  eligible. Retention settings are part of choosing the provider.
- **Transparency.** The widget states that the user is talking to an
  automated assistant and links the client's privacy notice. The AI Act's
  transparency duties for chatbots and their current application date should
  be confirmed during the legal review.

### Abuse limits

Per tenant: allowed origins for the widget, rate limit per IP and per
session, maximum message length, and a daily token budget after which the bot
replies with `texts.unavailable`. A public chatbot wired to a paid API is a
cost target; these limits live in the gateway (ADR 0008).

## Consequences

- The demo's order department changes behavior: it requires an
  authenticated session (the demo and the dialogues supply a test identity)
  and reads the orders of that user only. `DESIGN.md` section 4 loses the
  "effectively logged in" wording.
- A client with no API able to verify a pair cannot have a `verified`
  department; it gets public information or `authenticated` only.
- The tool decorator and the permission check must land before any tool
  reads real client data. In the roadmap they come before the gateway.

## Rejected

- **Treating a matched order number as identity.** Enumeration.
- **Verification by asking the model to compare values.** Puts unentitled
  data in context and makes the control depend on model obedience.
- **Building one-time-code login now.** Real value, but it needs an email
  channel per tenant; deferred until a client needs it.
