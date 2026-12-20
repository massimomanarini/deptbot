# ADR 0009 — Data collection department and output connectors

Status: Accepted (2026-12-20, project owner's request for the first pilot)

## Context

The first real use case (the "pilot") is a public bot on a website that sells
a service. It must:

1. answer frequently asked questions (price, features, delivery times);
2. when the user wants, collect their contact details (a *lead*) and send
   them to an address chosen by the client: a webhook, or a web page called
   with GET or POST parameters.

Point 1 is the existing `faq` handler. Point 2 does not exist: the only
handler that talks to the outside world is the demo `custom` handler, which
is hard-coded. Collecting a few fields, checking them, asking for consent and
sending them somewhere is not specific to this client: a request for a quote,
a callback request or a booking request are the same shape. It belongs in the
framework, configured from YAML.

ADR 0003 (declared slots) and ADR 0002 (the `agent` handler) describe a
general, LLM-driven way to fill data. They are further down the roadmap and
need a real provider to be reliable. A lead form must work deterministically,
with or without an LLM, and must be testable with the dialogue suite today.

## Decision

### A `form` handler

A built-in handler `form` collects a fixed list of fields, one question at a
time, then asks for consent and confirmation, then hands the record to an
output connector.

```yaml
- id: contatto
  handler: form
  sticky: true
  exit_phrases: ["annulla", "menu"]
  options:
    intro: "Volentieri! Ti faccio qualche domanda veloce."
    extract: llm              # or: simple
    fields:
      - {name: nome,     ask: "Come ti chiami?",            type: text}
      - {name: email,    ask: "A quale email ti scriviamo?", type: email}
      - {name: telefono, ask: "Un numero di telefono?",      type: phone, required: false}
      - {name: messaggio, ask: "Vuoi aggiungere qualcosa?",  type: text, required: false}
    consent:
      ask: "Acconsenti al trattamento dei dati per essere ricontattato? (sì/no) Informativa: https://example.com/privacy"
      refused: "Va bene, non salvo nulla."
    confirm: "Riepilogo:\n{summary}\nInvio? (sì/no)"
    submit_to: lead_webhook
    done: "Grazie {nome}, ti ricontatteremo presto."
    failed: "Non sono riuscito a inviare la richiesta. Scrivici a info@example.com."
```

- **Field types** are `text`, `email`, `phone`, `number` and `choice`
  (with `choices:`), plus an optional `pattern:` regex. Validation is done in
  code. An invalid answer repeats the question with the field's `invalid`
  text (or a default). An optional field is skipped with one of the
  `skip_words` (default "salta", "no", "nessuno").
- **Consent is explicit and comes before anything is sent.** If the form has
  a `consent` block, only a clear yes continues; anything else ends the form
  with the `refused` text and nothing is sent. The record carries the consent
  text and the time it was given.
- **Confirmation**: the user sees a summary and answers yes or no. "No"
  restarts the questions.
- **Where the form's progress lives**: in the session's core data under one
  key per form department (`form:<department id>`), returned through
  `HandlerResult.core_data` like any other handler, so the orchestrator stays
  the only writer of the session. The handler resumes a form only if the
  previous bot message was its own question; otherwise it starts over. Leaving
  with an exit phrase therefore abandons the form, and nothing is sent.
- When the form ends (sent, refused or failed) the handler returns
  `exit=True` and clears its progress: the next message goes back to triage.
- **Who reads the user's answers** is set by `extract:`:
  - `llm` (the default with a real provider): the conversation is
    natural. On every turn the model reads the user's message and returns,
    as structured output, the values of any fields it finds there ("sono
    Anna, scrivetemi a anna@example.com" fills two fields at once). The
    message that started the form (for example "vorrei un preventivo,
    sono Anna") is read too.
  - `simple`: the answer is taken as the value of the field just asked.
    Deterministic, no LLM call; used by the tests and as a fallback.

  In both modes **the code, not the model, decides**: every value is
  validated in code before it is kept, the next question is the next missing
  field's `ask` text, and consent and confirmation are fixed texts with a
  yes/no answer read in code. The model can only propose field values; it
  never decides that data is sent.

### An `output` port and a `webhook` connector

```python
class Output(Protocol):
    def send(self, record: dict[str, Any], context: OutputContext) -> OutputResult: ...
```

This is a new port. The two realistic implementations are the `webhook`
connector (now) and an email connector (the next client who wants the lead
by mail). Outputs are declared once per tenant and referenced by name:

```yaml
outputs:
  lead_webhook:
    type: webhook
    options:
      url: "https://hooks.example.com/lead?key=${LEAD_WEBHOOK_KEY}"
      method: POST            # GET or POST
      body: json              # POST only: json or form
      params:                 # name sent -> value template
        full_name: "{nome}"
        email: "{email}"
        phone: "{telefono}"
        source: "chatbot"
      headers:
        Authorization: "Bearer ${LEAD_WEBHOOK_TOKEN}"
      timeout_seconds: 5
      retries: 2
```

- **Mapping**: each parameter is a template over the record's fields; the
  special fields `tenant`, `department`, `submitted_at`, `consent_text` and
  `consent_at` are always available. A field that is empty produces an empty
  string. GET sends the parameters in the query string; POST sends them as a
  JSON object or as a form-encoded body.
- **Secrets never go in the YAML**: `${NAME}` is replaced, when sending, by
  the environment variable `NAME`. A missing variable is an error for that
  send, reported without its value.
- **Retries**: on a network error, a timeout or a 5xx answer the connector
  retries up to `retries` times with a short growing pause. A 4xx answer is
  not retried. Any 2xx is success.
- **Nothing is stored locally** by default. If every attempt fails the user is
  told (`failed` text, which should give another way to reach the client) and
  one log line records tenant, output name and the error, without the
  record's content.
- The connector uses the Python standard library only, so it adds no runtime
  dependency.

### Privacy defaults for the pilot

In line with ADR 0004: personal data is sent only after explicit consent; the
gateway keeps sessions in memory with an idle expiry; transcripts are not
stored. The consent wording and the privacy notice are the client's and are
reviewed externally (Q8).

## Consequences

- Port list grows by one (`output`), registered in the registry like the
  others; outputs are built from the tenant's `outputs:` section.
- The form's state lives in `core_data`, which ADR 0003 will turn into
  declared slots. When that lands, the form's fields become slots and the
  `form:` key goes away; the YAML of a form does not change.
- The pilot is built in this public repository with invented data provided
  by the project owner. Secrets (API keys, webhook tokens) live only in
  environment variables.
- A practical guide in Italian, for people who are not developers, explains
  how to run the bot and how to fill each part of a tenant config: FAQ, data
  collection, and the output connection.
