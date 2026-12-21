# ADR 0010 — Telegram as a second channel

Status: Accepted (2026-12-21, project owner's request)

## Context

The owner wants people to reach a tenant's bot through a Telegram link
(`https://t.me/<bot>`), next to the web widget. Hosting is not decided (Q2)
and the bots are being tried on a personal computer, with no public address.

The sessions, the abuse limits and the turn lived inside `server.py`, tied to
HTTP requests and IP addresses.

## Decision

- **Optional per tenant**: a `telegram:` section turns it on. It names the
  environment variable holding the bot token; the token never goes in the
  YAML. Without the token the web gateway starts and says Telegram is off.
- **Long polling, not a webhook.** It works without a public HTTPS address
  and is enough for one process. Telegram allows one receiver per bot. A
  webhook that is already set is reported, never removed, because it may
  belong to another service.
- **Inside `deptbot serve`**, not a separate process: both channels share the
  in-memory sessions and counters, so `messages_per_day` stays one spending
  cap per tenant.
- **`gateway.py` holds what channels share** (sessions, rate and daily
  counters, `Gateway.turn`). Limits are applied there and by the channel,
  before the orchestrator.
- **A visitor is a private chat.** Groups are ignored. Session ids stay
  random: one derived from the chat id could be used through the HTTP API.
- **Messages of one chat are queued** (at most 5) and answered in order,
  where HTTP refuses the second: people write in pieces on Telegram. Above
  the rate, one "slow down" a minute; the rest is dropped silently.
- **Not a new port.** The orchestrator knows nothing about channels, and a
  third channel would show what an interface should look like (AGENTS.md rule 2).
- Standard library only.

## Consequences

- Messages go through Telegram's servers: the EU-only requirement (Q3, Q8)
  cannot be guaranteed for this channel. It is off unless a tenant asks, and
  the guide says to clear it with the client and the GDPR reviewer first.
- A Telegram account is not an identity for reserved areas: ADR 0004 still
  asks for the token signed by the client's site.
- With more than one server process, polling must run in only one of them, and
  sessions and counters need the persistent store of ADR 0008.
- Not built: groups, buttons, files, the payload of `t.me/bot?start=...`.
