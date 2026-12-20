# ADR 0003 — Core data as declared, validated slots

Status: Accepted (2026-12-20)

## Context

Verified at `c0dd40f`:

1. **The stored value beats the new one.** `CustomHandler` computes
   `session.core_data.get("order_id") or core.get("order_id")`. After
   "ordine 12345", the message "ho un altro ordine, il 99999" stores 99999
   and answers about 12345.
2. **Any number of four or more digits becomes the order id.** "abito a
   Milano, cap 20121" sets `order_id = 20121` and the bot replies that it
   cannot find order 20121.
3. **`extract: [order_id, email]` in YAML is never read.** The triage prompt
   hardcodes "es. order_id, email", and the mock hardcodes the regex.
4. `core_data` is an untyped dict. Whatever key the classifier invents is
   merged into the session.

Point 2 has no regex solution: an Italian postcode and the demo's order ids
are both five digits. Telling them apart needs the context of the
conversation, which is exactly what the LLM has and a pattern does not.

## Decision

### Slots are declared per tenant

```yaml
slots:
  order_id:
    description: "Numero d'ordine, 5 cifre, indicato nella mail di conferma"
    pattern: "^[0-9]{5}$"
  email:
    description: "Email usata per l'acquisto"
    type: email

departments:
  - id: assistenza_ordini
    extract: [order_id, email]     # must reference declared slots
```

`extract` is validated at load time against `slots` (ADR 0006).

### Who extracts

- **At triage:** the classifier's structured output includes the slots listed
  in `extract` for the candidate departments, with their descriptions taken
  from the config. Nothing about slots is hardcoded in the prompt.
- **Inside an `agent` department:** no separate extraction step. The model
  passes values as tool arguments (`get_order(order_id="99999")`), and it
  reads the whole conversation, so "the other one, 99999" resolves correctly.
  The tool layer writes the arguments that correspond to declared slots back
  to the session.
- **Inside a deterministic handler:** the handler returns `core_data` as
  today. The core offers `extract_slots(text, slots)` based on the declared
  patterns for handlers that want it, to be used only when the handler has
  just asked for that value or the message carries an explicit cue. A bare
  number in an unrelated sentence is not a slot.

### What the core guarantees

Every slot write goes through one function:

1. Unknown slot names are dropped.
2. Values are normalized and validated against `pattern` or `type`. Invalid
   values are dropped and recorded as an event; they never reach the session.
3. **The newest valid value wins.** There is no code path where a stored
   value takes precedence over a value given in the current turn.
4. Each slot stores `value`, `source` (`triage`, `handler`, `tool`),
   `turn`, and `verified` (ADR 0004). Changing a slot's value clears
   `verified` on that slot and on anything verified together with it.
5. Writes are part of the turn's single commit (ADR 0002).

Handlers read slots through `session.slots`; the name "core data" stays as
the product term in docs and YAML.

### Lifetime

Slots survive exit and transfer by default so the user never repeats
themselves. A tenant can set `on_exit: clear` per slot, and all slots expire
with the session (ADR 0004).

## Stopgap for the current handler

The first roadmap step fixes the mock handler before the `agent` handler
exists: the value extracted from the current message takes precedence, and a
number is taken as an order id only when the message has an order cue
("ordine", "n.", "numero") next to it or when the bot's previous turn asked
for the order number. This is deliberately narrow and is deleted when the
demo moves to the `agent` handler.

## Consequences

- Wrong-order answers and postcode capture become impossible by construction
  in `agent` departments, and are covered by regression dialogues in the
  stopgap.
- Triage prompts get slightly longer (slot descriptions).
- A tenant with an unusual id format expresses it in YAML, not in code.
