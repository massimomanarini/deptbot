# ADR 0011 — Review mode: conversations kept to improve a bot

Status: Accepted (2026-12-21, project owner's request)

## Context

The owner wants to see whether a bot behaves correctly, and to improve it from
real conversations, by saving them temporarily. ADR 0004 already allowed
this: opt-in per tenant, retention in days, redaction before writing. Until
now nothing was written, so a wrong reply left no trace.

Conversations hold personal data (the form asks for name, phone, email), the
repository is public, and hosting is not decided (Q2).

## Decision

- **Optional per tenant**: `review.enabled`, off by default.
  `deptbot serve --review` turns it on for a trial without editing the file.
- **Files, not a database**: one JSON file per conversation, in a folder of
  the machine that runs the bot (`~/.deptbot/revisione`, or
  `DEPTBOT_REVIEW_DIR`). A folder inside a git repository is refused.
- **Recorded in `Gateway.turn`**, so both channels are covered. The
  orchestrator and the handlers know nothing about it. Not a port: there is
  one implementation (AGENTS.md rule 2).
- **Masked before writing**: the values of form fields (except `choice`) and
  `extract` fields, core data that the tenant's own texts do not contain,
  email addresses, numbers of six digits or more, Italian tax codes and
  IBANs. The file is rewritten at each turn, so a value recognized late is
  masked in the earlier messages too.
- **Retention** `retention_days`, 30 by default, at most 90, counted from the
  last message. Expired files are deleted when the server starts and every hour,
  even if review was turned off since, and by `deptbot review`.
- **The visitor is told**: `review.notice` is added to the welcome (on Telegram
  also to the first reply of a chat that did not press /start). It cannot be
  empty.
- **Deletion on request**: `DELETE /v1/{tenant}/sessions/{id}` deletes the file
  too; `deptbot review CONFIG --delete ID` deletes one conversation later.
- **Read on a local page**: `deptbot review CONFIG` writes one HTML file next to
  the conversations and opens it. No web endpoint exposes them, so there is no
  login to get wrong. The page is a copy and is deleted after a day.

## Consequences

- Masking is a best effort. A name the bot never collected, or an address in a
  free sentence, stays readable: the files are still personal data.
- Deletion needs the program to run: while the server is off, nothing expires.
- With the bot on a remote server, the page must be generated there. A
  protected page on the server is a later step, if needed.
- Marks on wrong replies are not saved: the page turns them into a text to copy.
- For the external GDPR review: the 30 days, the text of the notice, its legal
  basis, the privacy notice of each client, and backups of the folder.

## Rejected

- **Training a model on the conversations.** The bot improves by correcting
  its FAQ, examples and descriptions.
- **Saving the text in the server log.** Logs have other readers and no
  per-tenant expiry.
