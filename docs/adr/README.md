# Architecture Decision Records

These records fix the structural decisions for deptbot before the core grows a
gateway, real LLM providers and real client data. Each ADR states the context
(what the code does today, verified at commit `c0dd40f`), the options that were
considered, the decision, and what follows from it.

| ADR | Topic | Status |
|---|---|---|
| [0001](0001-llm-port.md) | LLM port: async, streaming, tool calling, structured output | Accepted |
| [0002](0002-routing.md) | Routing: exit and transfer owned by the orchestrator | Accepted |
| [0003](0003-core-data-slots.md) | Core data as declared, validated slots | Accepted |
| [0004](0004-identity-and-privacy.md) | Identity verification, tool permissions, PII and GDPR | Accepted |
| [0005](0005-rag.md) | RAG: history-aware retrieval and per-tenant ingestion | Accepted |
| [0006](0006-config-and-texts.md) | Config validation, tenant texts, dependencies, dead code | Accepted |
| [0007](0007-conversation-tests.md) | Conversation regression tests | Accepted |
| [0008](0008-gateway-and-sessions.md) | Gateway, session store, tenant runtime | Accepted |
| [0009](0009-data-collection-and-outputs.md) | Data collection (`form`) department and output connectors (`webhook`) | Accepted |
| [0010](0010-telegram-channel.md) | Telegram as a second channel | Accepted |
| [0011](0011-review-mode.md) | Review mode: conversations kept to improve a bot | Accepted |
| [0012](0012-composed-faq-replies.md) | FAQ replies written by the model from the entries | Accepted |

The implementation order is in [../ROADMAP.md](../ROADMAP.md). Decisions that
depend on business preferences are in
[../OPEN_QUESTIONS.md](../OPEN_QUESTIONS.md) and are **not** decided here.

## How to use these records

- **Status** is `Proposed` until the project owner accepts it, then
  `Accepted`. An agent implements only from `Accepted` ADRs.
- An ADR describes the **target**. Until the roadmap step that implements it
  has landed, the code and the hard rules in `AGENTS.md` describe the
  **present**. The PR that implements a step updates `AGENTS.md`, `CLAUDE.md`
  and `DESIGN.md` in the same change, so the rules never describe code that
  does not exist.
- To change a decision, add a new ADR that supersedes the old one. Do not
  rewrite an accepted ADR.

## The five ideas that run through all of them

1. **Control flow belongs to the orchestrator.** Handlers answer and raise
   signals; exit, transfer, loop limits and session changes are decided in one
   place, for every handler type.
2. **A turn is a transaction.** The orchestrator computes the whole turn and
   then commits the session once. No path may leave a session half-changed.
3. **Permissions are enforced in code, never in a prompt.** The model can ask
   for a tool; the core decides whether this session may run it.
4. **What the model produces is validated by the core.** Structured output,
   slot values and tool arguments are checked against declared schemas before
   anything uses them.
5. **Every behavior has a dialogue test.** The dialogue suite is the contract
   that lets work be delegated to any agent, including weaker ones.
