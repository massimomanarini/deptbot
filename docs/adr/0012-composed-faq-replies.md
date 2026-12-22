# ADR 0012 — FAQ replies written by the model from the entries

Status: Accepted (2026-12-22, project owner's request)

## Context

The `faq` handler sends the chosen entry word for word (step P.4), so that the
model never writes a price or a promise. The owner tried a bot and found this
right for the guide of a manual, but not for the FAQ of a company or a
professional: there the reply has to fit the visitor's question and situation.

## Decision

- **Optional per department**: `reply: fixed` (default, as before) or
  `reply: composed`. A tenant can keep its legal texts in a `fixed` department
  next to a `composed` one.
- **One call, not two**: the model reads all the department's entries and the
  conversation, and returns the reply together with the numbers of the entries
  it relies on. No entry means "not mine" (transfer), as before.
- **Checked in code before sending**: every figure, price, percentage, link and
  email address of the reply must be in the answers of the entries it names. A
  figure used as money or as a percentage must be one there too. Otherwise, or if
  the reply is empty or far too long, the visitor gets those entries as written.
- **`instructions`**: the owner's words on who is speaking, tone and what to
  avoid. They are style, not facts: a figure written only there is refused.
- If the model fails, keyword matching picks an entry, sent as written.

## Consequences

- The guarantee is weaker than word for word. A claim without figures ("it is
  free"), a number in words, or a true price given to the wrong package can pass:
  only the prompt works against them. The guide says so.
- The check errs on the safe side: a sum, or a figure repeated from the visitor's
  message, is refused even when right, and the entry is sent instead.
- The whole department goes into the prompt, so tokens grow with its entries.
  Split large ones, or use `rag`.
- Quality depends on the model and has to be tried with a real one: the mock
  never composes.

## Rejected

- **Composed for everyone.** Manuals and legal texts need the exact words.
- **A second model call that checks the reply.** Doubles time and cost, and is
  itself a model that can be wrong. To be reconsidered if review mode shows
  wrong claims.
- **Using the `rag` handler.** It needs a store, ignores the conversation and
  checks nothing.
