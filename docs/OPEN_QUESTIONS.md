# Open questions for the project owner

These depend on business preferences, clients or budget. The ADRs do not
decide them. Each has a recommendation and says which roadmap step waits for
the answer. Phases 1 and 2 need none of them.

Still open: Q1 and Q2 (which vendor, within the EU), Q5, Q6.

## Answers so far (2026-12-20)

- **Everything stays in the EU.** This is a hard constraint on the LLM
  provider, the hosting and any hosted store (narrows Q1 and Q2).
- **Use cases are mixed** (answers Q3 in part, informs Q5): some clients need
  only FAQ and information retrieval; others have a reserved area on their
  site and need information retrieval inside it. No actions that change data
  for now.
- **Pydantic goes into the core** (answers Q7).
- **The ADRs are accepted**; implementation starts from phase 1.
- **The GDPR review will be done externally**, by a dedicated agent or a
  lawyer (answers Q8).

## Pilot (milestone M0), asked 2026-12-20

The first real client is a website selling fast, lightweight websites: FAQ on
price, features and delivery times, then a lead sent to a webhook. The owner
decided (2026-12-20) to build the pilot in this public repository with
invented data. Questions for the owner, with the default the code uses until
they are answered:

- **P-a FAQ contents** (prices, delivery times, features). The owner is
  providing invented data.
- **P-b Lead fields.** Default: name and email required, phone and message
  optional.
- **P-c Webhook address and format.** Default: POST with a JSON body; GET
  and form-encoded POST are also supported.
- **P-d Consent and privacy text.** Default: a yes/no question with a link to
  the client's privacy notice, nothing sent without yes. Wording to be
  reviewed (Q8).
- **LLM provider and hosting** are Q1 and Q2 below.

## Q1 — Which LLM provider in production?

Blocks: steps P.4 and 3.5.
What it changes: the first adapter, the cost per conversation, where users'
messages are processed, and how reliable tool calling and structured output
are (the `agent` handler and triage depend on both).
Recommendation: build the OpenAI-compatible adapter first, which keeps the
choice reversible, and pick the default vendor by running the live dialogue
evaluation (ADR 0007) on two or three candidates.
Constraint (decided): processing in the EU. Candidates are limited to vendors
that commit to EU processing in their contract, or to models self-hosted on
EU infrastructure. Which vendors qualify must be checked on their current
terms when step 3.5 starts; it is not assumed here.
Still open: which vendor.
Provisional default for the pilot (step P.4): Mistral's API through the
`openai_compatible` adapter, because Mistral is an EU company. Its EU
processing terms are to be checked on the contract before going live.
The `claude` adapter (step P.10) was asked for by the project owner on
2026-12-21 for local tests. Mistral stays the default: Anthropic's direct API
offers no EU-only processing.
Also needed: may different tenants use different providers? The design
already allows it.

## Q2 — Where will it be hosted?

Blocks: steps P.8, 6.4 and 7.1 (persistent stores).
Constraint (decided): EU region, EU-based or EU-contracted provider.
Still open: which provider and which shape.
Recommendation: one server in the EU, Docker Compose, PostgreSQL with
pgvector holding both sessions and document indexes. One stateful service to
back up, enough for tens of tenants. Managed platforms or Redis plus a
dedicated vector database are worth it only at a scale this project does not
have yet.

## Q3 — What must the first real clients' users be able to do, and how are they identified?

Mostly answered: read-only. Two kinds of deployment:

- **Public**: FAQ and information retrieval, no identity. Level `anonymous`.
- **Reserved area**: the user is already logged in on the client's site, and
  the bot retrieves information for that user. Level `authenticated`, through
  a token signed by the client's backend (ADR 0004).

Consequences taken into the plan: the signed token (step 5.3) is now a firm
step, and the intermediate `verified` level (order number plus email, for
users who are not logged in) stays in the design but is not built until a
client asks for it.

Still open, to ask each reserved-area client: can their backend issue a
short-lived signed token for the logged-in user, and does it expose an API
that returns that user's data given the user id?

## Q4 — Are conversation transcripts stored?

Blocks: step 5.2 defaults.
**Answered (2026-12-21):** yes, temporarily, in an optional mode, to check
and improve the bot (ADR 0011). The 30 days and the text of the notice are
defaults to confirm in the GDPR review.
Original recommendation: not by default. Opt-in per tenant, 30 days, redacted, because
transcripts are the best material for improving a tenant's bot but they are
personal data the client becomes responsible for.

## Q5 — Which use case comes first: order support or documents?

Blocks: nothing, but sets the order of phases 4 to 6.
Given the answers so far, the roadmap now has two milestones: a public bot
(FAQ and documents) first, reserved-area departments second. To confirm.

## Q6 — Languages

Blocks: step 2.2 scope.
Recommendation: one language per tenant, Italian and English shipped. Detecting
the user's language per conversation is a later feature.

## Q7 — Is the zero-dependency core still a requirement?

Answered: no. Pydantic is added to the core (ADR 0006), and the tests need the
`dev` extra.

## Q8 — Legal review

Answered: done externally, by a dedicated agent or a lawyer, before the first
production deployment. ADR 0004 is the technical input for that review; its
retention defaults and transparency notice are to be confirmed there.
