# Open questions for the project owner

These depend on business preferences, clients or budget. The ADRs do not
decide them. Each has a recommendation and says which roadmap step waits for
the answer. Phases 1 and 2 need none of them.

## Q1 — Which LLM provider in production?

Blocks: step 3.5.
What it changes: the first adapter, the cost per conversation, where users'
messages are processed, and how reliable tool calling and structured output
are (the `agent` handler and triage depend on both).
Recommendation: build the OpenAI-compatible adapter first, which keeps the
choice reversible, and pick the default vendor by running the live dialogue
evaluation (ADR 0007) on two or three candidates. If clients require
processing in the EU, restrict the candidates to vendors that offer it
contractually; this must be checked on the vendors' current terms.
Also needed: may different tenants use different providers? The design
already allows it.

## Q2 — Where will it be hosted?

Blocks: steps 6.4 and 7.1 (persistent stores).
Recommendation: one server in the EU, Docker Compose, PostgreSQL with
pgvector holding both sessions and document indexes. One stateful service to
back up, enough for tens of tenants. Managed platforms or Redis plus a
dedicated vector database are worth it only at a scale this project does not
have yet.

## Q3 — What must the first real clients' users be able to do, and how are they identified?

Blocks: step 5.3, and shapes 5.1.
Questions: are the first use cases read-only (order status, documents) or do
they include actions (change address, cancel)? Do the clients' sites have a
logged-in area that could hand the widget a signed token? Can their backend
confirm a pair such as order number plus email?
Recommendation: launch read-only with the `verified` level (order number plus
email, confirmed by the client's backend). Add the signed token only for the
first client that needs personal data or actions.

## Q4 — Are conversation transcripts stored?

Blocks: step 5.2 defaults.
Recommendation: not by default. Opt-in per tenant, 30 days, redacted, because
transcripts are the best material for improving a tenant's bot but they are
personal data the client becomes responsible for.

## Q5 — Which use case comes first: order support or documents?

Blocks: nothing, but sets the order of phases 4 to 6.
Recommendation: follow the first paying client. Without one, phases 4 and 5
first, because they carry the security risk and the product's distinguishing
feature.

## Q6 — Languages

Blocks: step 2.2 scope.
Recommendation: one language per tenant, Italian and English shipped. Detecting
the user's language per conversation is a later feature.

## Q7 — Is the zero-dependency core still a requirement?

Blocks: step 2.1.
ADR 0006 adds Pydantic to the core and requires the `dev` extra to run the
tests, replacing two existing hard rules. This is a technical recommendation,
listed here because it reverses a rule the project set on purpose.

## Q8 — Legal review

Blocks: first production deployment.
Who reviews the GDPR roles (client as controller, agency as processor, LLM
provider as sub-processor), the retention defaults and the transparency
notice of ADR 0004?
