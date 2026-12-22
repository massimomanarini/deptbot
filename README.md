# deptbot

A minimal, config-driven Python framework for **multi-tenant website chatbots**.

deptbot is built around a simple idea: one reusable core, one YAML file per client, and total freedom to swap any component for an external service when it makes sense.

> **Guida in italiano** per configurare un chatbot con FAQ, raccolta
> contatti e aggancio webhook/GET/POST, senza scrivere codice:
> [docs/guida/README.md](docs/guida/README.md).
>
> **Building a client's bot with an AI agent?** Start from the agent guide
> (Italian): [docs/guida/agenti/README.md](docs/guida/agenti/README.md).

## Why deptbot

- **Triage orchestrator**: the bot welcomes the user, classifies the request (with conversation history) and extracts core data (order id, email, ...), then hands off to a department.
- **Sticky department sessions**: a conversation that enters a department (e.g. order support) *stays* in that department until the user explicitly leaves; a handler can also `transfer` a message back to triage when the user changes topic. No context lost.
- **Pluggable handlers**: each department picks its own logic: `faq` (Q/A matching), `rag` (vector store + LLM), `custom` (your Python code calling your client's APIs), `form` (collects contact details with consent and confirmation, then sends them to an output such as a webhook).
- **Ports & adapters**: the core depends only on Protocols (`LLMProvider` with conversation-based `chat()`, `VectorStore`, `EmbeddingProvider`, `MemoryStore`, `Handler`, `Output`). Any concrete implementation registers by name and is selected per-tenant in config. Use an external vector DB for one client, a local one for another: same framework, zero core changes.

## Architecture

```
Widget (embed JS)     Telegram (t.me/your_bot)
   |                     |
Gateway: sessions and limits shared by the channels
   |
Orchestrator ---- triage: classify + extract core data ---> hands off
   |                                                   (sticky session)
   |-- Department: faq      (Q/A list, re-triages per turn)
   |-- Department: rag       (vector store + LLM)
   |-- Department: custom    (your code: orders, CRM, tickets...)
   +-- exit / transfer intents hand control back to the orchestrator
```

## Quickstart

```bash
pip install -e ".[dev]"         # runtime deps: PyYAML, Pydantic
deptbot validate configs/*.yaml # check tenant configs
pytest                          # conversation dialogues + unit tests
python examples/run_demo.py     # interactive demo
pip install -e ".[server]"      # HTTP gateway
deptbot serve configs/siti-veloci.yaml --port 8000 --demo   # test page at /demo/siti-veloci
deptbot serve configs/massimo-manarini.yaml --demo          # FAQ-only example with real public data
```

Example conversation with the built-in mock LLM:

```
Bot: Ciao! Posso aiutarti con i tuoi ordini...
Tu:  dov'è il mio ordine 12345?
Bot: Il tuo ordine 12345 risulta spedito, con consegna prevista martedi 22 dicembre.
[stato: reparto=assistenza_ordini sticky=True core_data={'order_id': '12345'}]
Tu:  e quando arriva?
Bot: ... (still in assistenza_ordini: sticky session, no re-triage)
Tu:  torna al menu
Bot: Perfetto, ti riporto al menu principale. (back to triage)
```

## Tenant configuration (YAML)

```yaml
version: 1
tenant: negozio-demo
welcome: "Ciao! Posso aiutarti con i tuoi ordini..."
low_confidence_reply: "Non sono sicuro di aver capito, puoi riformulare?"
out_of_scope_reply: "Su questo non posso aiutarti."  # no department takes a transfer
exit_phrases: ["menu", "torna al menu", "esci"]      # for departments that set none
exit_reply: "Ti riporto al menu principale."
components:
  llm: default            # mock; or openai_compatible (Mistral, ...), claude
  vector_store: in_memory # or: qdrant, pinecone, pgvector...

departments:
  - id: assistenza_ordini
    handler: custom
    sticky: true          # session stays here until an exact exit phrase
    extract: [order_id, email]
    exit_phrases: ["menu", "torna al menu"]

  - id: documentazione
    handler: rag
    options:
      collection: negozio-demo_docs

  - id: faq
    handler: faq
    sticky: false         # every message re-triaged
    options:              # handler settings, validated by the handler
      faq:
        - ["quanto costate?", "La demo è gratuita."]
```

### Sending data out: `outputs:`

```yaml
outputs:
  lead_webhook:
    type: webhook
    options:
      url: "https://hooks.example.com/lead?key=${LEAD_WEBHOOK_KEY}"  # secret from env
      method: POST          # or GET (parameters in the query string)
      body: json            # or form
      params: {full_name: "{nome} {cognome}", email: "{email}", source: chatbot}
      timeout_seconds: 5
      retries: 2            # network errors and 5xx only
```

### Reviewing conversations: `review:`

Off by default. With `review: {enabled: true, retention_days: 30}`, or
`deptbot serve CONFIG --review`, conversations are kept in a local folder with
collected data, emails and long numbers masked, and deleted when they expire.
`deptbot review CONFIG` opens them as a local page
([ADR 0011](docs/adr/0011-review-mode.md)).

## Extending: register your own components

```python
from deptbot.registry import register

@register("vector_store", "pinecone")
class PineconeStore:
    def upsert(self, tenant, docs): ...
    def search(self, tenant, query, k=4): ...

@register("llm", "mistral")
class MistralLLM:
    def chat(self, request): ...   # ChatRequest -> LLMResponse
```

Then reference them in the tenant YAML (`vector_store: pinecone`) and list the module that registers them under `plugins:` so `load_tenant` and `deptbot validate` import it. One client can use an external SaaS, another a local store: both run on the same core.

## Design principles

1. The core is small: session, orchestrator, registry, ports. Everything else is a component.
2. No premature abstraction: a port exists only when two realistic implementations are in sight.
3. Defaults need no services or keys (mock LLM, in-memory store); the runtime dependencies are PyYAML and Pydantic. Tenant configs are strict: an unknown key is a load error, and `deptbot validate` runs the same checks in CI. Behavior is pinned by conversation tests: YAML dialogues in `tests/dialogues/` run against the shipped configs.
4. One process can serve many tenants; each tenant owns its config and data.
5. Knowing an order id is NOT authentication: see the security note in docs/DESIGN.md before any production deployment.

See [docs/DESIGN.md](docs/DESIGN.md) for the full rationale, scenarios and decision log, and [AGENTS.md](AGENTS.md) / [CLAUDE.md](CLAUDE.md) for contribution rules.

## Roadmap

Architecture decisions: [docs/adr/](docs/adr/README.md). Step-by-step plan:
[docs/ROADMAP.md](docs/ROADMAP.md).

First milestone (M0, the pilot): a public bot that answers FAQs and, when the
user wants, collects their contact details and sends them to the client's
webhook (ADR 0009), with a real EU LLM provider, an HTTP gateway and a web
widget.

- [ ] LLM provider plug-ins (Mistral, OpenAI, Ollama)
- [x] FastAPI gateway with server-sent events (in-memory sessions)
- [x] Abuse limits per tenant (rate, reply delay, daily cap, open sessions)
- [x] Web widget (one script tag, see `deptbot serve --demo`)
- [x] Telegram channel (`telegram:` section, same bot and limits as the widget)
- [ ] AuthGateway port + GDPR session policy
- [ ] Vector store plug-ins (Qdrant, pgvector)
- [ ] Redis/Postgres session store
- [ ] Admin UI for tenant configs

## License

Apache 2.0 — see [LICENSE](LICENSE). This project includes a [NOTICE](NOTICE) file: if you distribute software that includes deptbot, keep the attribution notices.
