# Estendere con un plugin

Un plugin è un modulo Python che registra un componente per nome. Serve quando
il YAML non basta: leggere da un gestionale, inviare dati in un formato
particolare, cercare nei documenti. Il framework non si tocca.

Prima chiediti se basta un webhook verso Zapier, Make o simili: è meno codice
da mantenere.

## Come si collega

1. Scrivi il modulo, per esempio `plugin_cliente.py`, accanto al YAML.
2. Elencalo nel YAML, senza `.py`: `plugins: [plugin_cliente]`.
3. Usa il nome registrato (`handler:`, `type:` o `components:`).
4. Di' a Python dove trovarlo. Il comando `deptbot` **non** cerca nella
   cartella corrente:

   ```bash
   PYTHONPATH=/percorso/cartella-cliente deptbot validate /percorso/cartella-cliente/bot.yaml
   ```

   Su Windows: `$env:PYTHONPATH="C:\percorso\cartella-cliente"`, poi il comando.

`cannot import` dalla validazione vuol dire quasi sempre che manca il punto 4.
Il nome del modulo non deve coincidere con quello di una libreria esistente.

| Porta | Si registra con | Costruttore | Metodo |
|---|---|---|---|
| reparto | `@register("handler", nome)` | `(dept, config)` | `answer(query, session) -> HandlerResult` |
| destinazione | `@register("output", nome)` | `(options)` | `send(record, context) -> OutputResult` |
| archivio | `@register("vector_store", nome)` | `(config)` | `search(collection, query, k)`, `upsert(collection, docs)` |
| modello | `@register("llm", nome)` | `(config)` | `chat(request) -> LLMResponse` |

I contratti precisi sono in `src/deptbot/ports.py`. Esistono anche
`EmbeddingProvider` e `MemoryStore`, ma oggi nessuno li usa.

Regole per tutti i plugin:

- **Le impostazioni** stanno in una classe `Options(HandlerOptions)`: una
  chiave sbagliata blocca il caricamento. Senza `Options` il componente non
  accetta opzioni.
- **I testi per il visitatore** stanno nelle opzioni, non nel codice.
- **Un'istanza serve tutti i visitatori**, anche insieme: non conservare in
  `self` nulla di una persona.
- **Metti sempre un timeout** alle chiamate esterne.
- **Non scrivere nei log** messaggi, contatti o risposte del gestionale.
- **I segreti** si leggono da `os.environ`.
- Preferisci la libreria standard; se serve un pacchetto, scrivilo nella
  consegna.

## Handler: consultazione

Cerca la disponibilità di un prodotto in un'API del cliente. Dati **pubblici**:
per dati personali serve un accesso verificato, che oggi non c'è.

```python
# file: plugin_disponibilita.py
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request

from deptbot.config import HandlerOptions
from deptbot.ports import HandlerResult
from deptbot.registry import register

log = logging.getLogger("plugin_disponibilita")


@register("handler", "disponibilita")
class Disponibilita:
    class Options(HandlerOptions):
        url: str                       # es. https://api.example.com/prodotti
        ask: str = "Qual è il codice del prodotto? (per esempio AB123)"
        available: str = "Il prodotto {code} è disponibile."
        unavailable: str = "Il prodotto {code} al momento non è disponibile."
        not_found: str = "Non trovo il codice {code}. Puoi ricontrollarlo?"
        failed: str = "Non riesco a controllare adesso. Riprova tra poco."

    CODE = re.compile(r"\b[A-Za-z]{2}\d{3}\b")

    def __init__(self, dept, config):
        self.opts = self.Options.model_validate(dept.options)

    def answer(self, query, session):
        match = self.CODE.search(query)
        if not match:
            if session.history[-2:-1] and session.history[-2].content == self.opts.ask:
                return HandlerResult(reply="", transfer=True)  # ha cambiato argomento
            return HandlerResult(reply=self.opts.ask)
        code = match.group(0).upper()
        url = f"{self.opts.url}/{urllib.parse.quote(code, safe='')}"
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                available = bool(json.load(response)["disponibile"])
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return HandlerResult(reply=self.opts.not_found.format(code=code))
            log.warning("api error: HTTP %s", e.code)
            return HandlerResult(reply=self.opts.failed)
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("api error: %s", type(e).__name__)
            return HandlerResult(reply=self.opts.failed)
        text = self.opts.available if available else self.opts.unavailable
        return HandlerResult(reply=text.format(code=code), core_data={"product": code})
```

```yaml
plugins: [plugin_disponibilita]
departments:
  - id: disponibilita
    handler: disponibilita
    description: "Sapere se un prodotto è disponibile, dato il suo codice"
    examples: ["avete AB123?", "è disponibile il CD456", "disponibilità prodotto"]
    sticky: true
    options:
      url: "https://api.example.com/prodotti"
```

Cosa può restituire un handler:

| `HandlerResult` | Effetto |
|---|---|
| `reply="…"` | risponde; resta nel reparto se è `sticky` |
| `exit=True` | risponde e torna al menu: compito finito |
| `transfer=True` | "non è mio": il triage riprova con lo stesso messaggio, `reply` è ignorata |
| `core_data={…}` | dati ricordati per tutta la conversazione, leggibili in `session.core_data` |

- `session` è una **copia**: modificarla non ha effetto, usa `core_data`.
- `session.history` contiene già il messaggio attuale come ultimo elemento.
- Le frasi di uscita le gestisce il framework prima di chiamarti.
- Un reparto `sticky` deve saper dire `transfer=True`, o chi cambia argomento
  resta intrappolato.
- Un'eccezione diversa da `LLMError` diventa un errore 500 per il visitatore:
  gestisci tu i guasti previsti, con un testo utile.
- Il gestionale dovrebbe avere un accesso **in sola lettura**.
- Per usare il modello: `build("llm", config.components.get("llm", "default"),
  config)` nel costruttore e `chat(ChatRequest(messages=[…], schema=…))`.
  `schema` è una dataclass piatta; controlla sempre in codice ciò che torna.

## Output: email

Invia il contatto per email. Le credenziali sono in variabili d'ambiente.

```python
# file: plugin_email.py
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

from deptbot.config import HandlerOptions
from deptbot.ports import OutputResult
from deptbot.registry import register

log = logging.getLogger("plugin_email")


@register("output", "email")
class EmailOutput:
    class Options(HandlerOptions):
        to: str
        subject: str = "Nuovo contatto dal chatbot"

    def __init__(self, options):
        self.options = options

    def send(self, record, context):
        try:
            message = EmailMessage()
            message["From"] = os.environ["SMTP_USER"]
            message["To"] = self.options.to
            message["Subject"] = self.options.subject
            message.set_content("\n".join(f"{k}: {v}" for k, v in record.items()))
            with smtplib.SMTP(os.environ["SMTP_HOST"], 587, timeout=10) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
                smtp.send_message(message)
        except KeyError as e:
            return self._fail(context, f"environment variable {e.args[0]} is not set")
        except (OSError, smtplib.SMTPException) as e:
            return self._fail(context, type(e).__name__)
        return OutputResult(ok=True)

    def _fail(self, context, error):
        log.warning("output failed: tenant=%s output=%s error=%s",
                    context.tenant, context.output, error)
        return OutputResult(ok=False, error=error)
```

```yaml
plugins: [plugin_email]
outputs:
  lead:
    type: email
    options:
      to: "commerciale@example.com"
```

`send` non deve sollevare eccezioni per un mancato invio: restituisce
`ok=False` e il visitatore legge `failed`. In `error` e nei log non mettere mai
i dati del contatto. Non usare un dato del visitatore come destinatario o
oggetto.

## Archivio documenti

L'handler `rag` vuole un archivio. Quello incluso (`in_memory`) parte vuoto.
Questo legge file di testo o Markdown da una cartella e cerca per parole in
comune: basta per qualche decina di pagine; oltre serve un archivio vero.

```python
# file: plugin_cartella.py
import os
import re
from pathlib import Path

from deptbot.ports import Doc
from deptbot.registry import register


def _words(text):
    return {w[:6] for w in re.findall(r"\w+", text.lower()) if len(w) >= 4}


@register("vector_store", "cartella")
class CartellaStore:
    """Un brano per paragrafo di KNOWLEDGE_DIR/<collection>/*.md e *.txt."""

    def __init__(self, config=None):
        self.base = Path(os.environ.get("KNOWLEDGE_DIR", "knowledge"))
        self._docs = {}

    def _load(self, collection):
        folder = self.base / collection
        if not folder.is_dir():
            raise RuntimeError(f"cartella dei documenti non trovata: {folder}")
        docs = []
        for path in sorted(folder.iterdir()):
            if path.suffix not in (".md", ".txt"):
                continue
            parts = re.split(r"\n\s*\n", path.read_text(encoding="utf-8"))
            docs += [Doc(id=f"{path.name}#{i}", text=p.strip())
                     for i, p in enumerate(parts) if p.strip()]
        return docs

    def search(self, tenant, query, k=4):
        if tenant not in self._docs:
            self._docs[tenant] = self._load(tenant)
        wanted = _words(query)
        scored = [(len(wanted & _words(d.text)), d) for d in self._docs[tenant]]
        scored = sorted((s for s in scored if s[0]), key=lambda s: -s[0])
        return [d for _, d in scored[:k]]

    def upsert(self, tenant, docs):
        raise NotImplementedError("i documenti sono i file nella cartella")
```

```yaml
plugins: [plugin_cartella]
components:
  llm: openai_compatible
  vector_store: cartella
departments:
  - id: manuali
    handler: rag
    description: "Istruzioni d'uso e manutenzione dei prodotti"
    examples: ["come si pulisce il filtro?", "istruzioni di montaggio"]
    options:
      collection: manuali
```

- Il primo parametro di `search` si chiama `tenant`, ma riceve la
  `collection`. Se più clienti condividono il server, usa nomi di raccolta
  diversi o uno leggerà i documenti dell'altro.
- Un titolo da solo è un brano a sé: attaccalo al paragrafo che introduce.
- I documenti si leggono una volta: dopo una modifica riavvia il bot.
- Metti nella cartella solo testi che chiunque può leggere.

## Modello

Prima di scrivere un adattatore prova `openai_compatible` con un altro
`base_url`. Se serve davvero, copia la struttura di
`src/deptbot/llm/openai_compatible.py`: `chat` deve rispettare
`ChatRequest.schema` (restituire un'istanza della dataclass, già controllata) e
trasformare ogni guasto in `LLMError`.
