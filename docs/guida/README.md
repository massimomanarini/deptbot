# Guida pratica: il tuo chatbot con FAQ e raccolta contatti

Questa guida è per chi non è sviluppatore. Spiega come scaricare deptbot,
provarlo sul tuo computer e configurarlo per un sito: le **domande frequenti**,
la **raccolta dei dati** di chi vuole essere ricontattato e l'**aggancio** che
manda quei dati a un indirizzo web (un webhook, oppure una pagina chiamata con
GET o POST).

> **Sei un agente AI, o ne stai incaricando uno?** Per costruire il bot di un
> cliente c'è la [guida per gli agenti](agenti/README.md): procedura, tutte le
> chiavi, ricette complete, plugin, collaudo ed errori.

Tutto si configura in **un solo file di testo** per cliente, in formato YAML.
Non serve scrivere codice. L'esempio completo da copiare è
[`configs/siti-veloci.yaml`](../../configs/siti-veloci.yaml): un'agenzia
(inventata) che vende siti Bronze, Silver e Gold.

C'è anche un secondo esempio, con dati veri:
[`configs/massimo-manarini.yaml`](../../configs/massimo-manarini.yaml), il
chatbot del sito di un professionista. Fa solo domande e risposte (niente
raccolta dati) e le divide in tre reparti: chi è, software e AI,
assicurazioni. Vedi la fine della sezione 4.

## 1. Cosa ti serve

- **Python 3.10 o più recente.** Su Mac e Linux di solito c'è già. Su
  Windows si scarica da python.org (spunta "Add Python to PATH").
- **git**, per scaricare il progetto. In alternativa, su GitHub, pulsante
  verde *Code* → *Download ZIP*.
- Per il chatbot "vero": una **chiave API di Mistral** (azienda europea).
  Senza chiave il bot funziona lo stesso con un modello finto, utile per le
  prove.

## 2. Scaricare e provare in 5 minuti

Apri il Terminale (su Windows: *PowerShell*) e copia questi comandi, uno alla
volta:

```bash
git clone https://github.com/massimomanarini/deptbot.git
cd deptbot
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[server]"
```

Poi avvia il chatbot d'esempio con la sua pagina di prova:

```bash
deptbot serve configs/siti-veloci.yaml --demo
```

Apri il browser su `http://127.0.0.1:8000/demo/siti-veloci`: in basso a
destra c'è il pulsante della chat. Per fermarlo premi `Ctrl+C` nel Terminale.

**Vedere i contatti che arrivano.** In un secondo Terminale (sempre nella
cartella `deptbot`, con `source .venv/bin/activate`):

```bash
python examples/webhook_receiver.py
```

e nel primo Terminale, prima di `deptbot serve`, indica al bot dove mandare i
contatti:

```bash
export LEAD_WEBHOOK_URL=http://127.0.0.1:8787/lead   # Windows: $env:LEAD_WEBHOOK_URL="http://127.0.0.1:8787/lead"
```

Quando in chat completi una richiesta di contatto, nel secondo Terminale vedi
comparire nome, cognome, telefono ed email.

**Usare il modello vero (Mistral).** Crea una chiave su console.mistral.ai e,
prima di avviare il bot:

```bash
export MISTRAL_API_KEY=la-tua-chiave      # Windows: $env:MISTRAL_API_KEY="la-tua-chiave"
```

La chiave non va mai scritta nel file di configurazione né messa su GitHub.

### Provare con Claude

Gli esempi usano Mistral, ma puoi provarli con Claude senza modificare i file.
Serve una chiave API, che si crea su <https://platform.claude.com> (è un conto
separato dall'abbonamento a claude.ai e si paga a consumo). Dalla cartella
`deptbot`, con l'ambiente attivo:

```bash
pip install -e ".[server,claude]"
export ANTHROPIC_API_KEY=la-tua-chiave    # Windows: $env:ANTHROPIC_API_KEY="la-tua-chiave"
deptbot check configs/massimo-manarini.yaml --llm claude
```

`deptbot check` fa **una domanda vera al modello**: se leggi `OK claude (...) ha
risposto`, chiave e collegamento funzionano. Se leggi `ERRORE`, accanto c'è il
motivo. Poi avvia il bot:

```bash
deptbot serve configs/massimo-manarini.yaml --demo --llm claude
```

e apri `http://127.0.0.1:8000/demo/massimo-manarini`. A ogni messaggio il
Terminale scrive `claude answered` con il modello, il tempo e i token usati.
Se invece compare `the model failed, using keywords`, quella risposta è stata
scelta con le parole chiave e non da Claude.

Il modello di base è `claude-sonnet-5-6`. Per provarne un altro, per esempio
Haiku, che costa meno, aggiungi `--model claude-haiku-5-5`.

Con questo collegamento i dati **non restano per forza in UE**: usalo per le
prove, con dati inventati. Per i clienti il predefinito resta Mistral.

## 3. Com'è fatto il file di configurazione

Il file è diviso in sezioni. Le righe che iniziano con `#` sono commenti e il
bot le ignora. Conta l'**indentazione** (gli spazi a inizio riga): usa sempre
spazi, mai il tasto Tab.

| Sezione | A cosa serve |
|---|---|
| `tenant`, `welcome`, … | nome del cliente e frasi generali del bot |
| `components`, `llm_options` | quale modello linguistico usare |
| `server` | titolo del widget, link privacy, siti autorizzati |
| `telegram` | lo stesso bot anche su Telegram (sezione 12) |
| `review` | conservare le conversazioni per rileggerle (sezione 13) |
| `outputs` | **l'aggancio**: dove mandare i dati raccolti |
| `departments` | i **reparti**: le FAQ e la raccolta dati |

Ogni volta che modifichi il file, controllalo:

```bash
deptbot validate configs/il-tuo-file.yaml
```

Se c'è un errore, il messaggio dice in quale sezione e quale chiave. Una
parola scritta male (per esempio `stiky` invece di `sticky`) è un errore, non
viene ignorata.

### Le frasi generali

```yaml
version: 1
tenant: siti-veloci          # nome breve del cliente, senza spazi
welcome: "Ciao! Posso dirti prezzi e tempi, oppure farti ricontattare."
low_confidence_reply: "Non ho capito bene: posso parlarti di prezzi e tempi."
out_of_scope_reply: "Su questo non so aiutarti. Vuoi lasciarmi il tuo contatto?"
exit_phrases: ["menu", "annulla", "esci"]   # per tornare al menu principale
exit_reply: "Va bene. Dimmi pure se hai altre domande."
error_reply: "Scusa, ho un problema tecnico momentaneo. Riprova tra poco."
limit_reply: "Per ora non posso continuare. Scrivici a info@example.com."
```

`limit_reply` è la frase che il bot usa quando raggiunge un limite di messaggi
(sezione 9): conviene metterci un contatto alternativo.

## 4. Sezione FAQ: domande e risposte

Le FAQ sono un reparto (`handler: faq`) dentro `departments`. Ogni voce ha una
domanda e una risposta:

```yaml
departments:
  - id: faq
    handler: faq
    description: "Domande su prezzi, pacchetti, tempi di consegna e hosting"
    examples:
      - "quanto costa un sito?"
      - "in quanto tempo è pronto?"
    options:
      match: llm
      reply: composed
      instructions: "Parli a nome dell'agenzia, dando del tu, con tono cordiale."
      faq:
        - question: "Quanto costa un sito? (prezzo, prezzi, listino)"
          answer: "Bronze 299 €, Silver 399 €, Gold 599 €. L'hosting è a parte."
        - question: "In quanto tempo è pronto il sito? (tempi, consegna)"
          answer: "Il sito è pronto in 48 ore da quando riceviamo testi e immagini."
```

- `description` ed `examples` servono al bot per capire **quando** una
  domanda è una FAQ. Scrivi esempi come li scriverebbe un cliente.
- `answer` contiene i fatti da dire. Come vengono detti dipende da `reply`,
  spiegato qui sotto.
- Nella `question` puoi aggiungere tra parentesi altre parole con cui la gente
  fa la stessa domanda: aiutano a trovarla.
- `match: llm` fa scegliere la risposta al modello, che capisce anche domande
  scritte in modo diverso. Senza modello (o se non risponde) il bot cerca per
  parole chiave.
- Se nessuna risposta va bene, il bot prova un altro reparto. Se nessuno
  risponde, usa `out_of_scope_reply`.

### Risposte fisse o adattate a chi scrive

| `reply` | Cosa legge il visitatore | Quando usarlo |
|---|---|---|
| `fixed` (se non scrivi niente) | il testo di `answer`, **parola per parola** | manuali, istruzioni, condizioni, testi legali |
| `composed` | una risposta scritta dal modello sul suo caso, con i fatti delle tue `answer` | sito di un'azienda o di un professionista |

Con `composed`, se uno scrive "ho un ristorante, quale mi consigli?", il bot può
indicare il pacchetto adatto e dire perché, invece di ripetere il listino. Tiene
conto anche di quello che è stato detto prima. Vuole `match: llm`.

In `instructions` scrivi come deve parlare: a nome di chi, tu o lei, cosa
evitare. Prezzi, tempi e servizi vanno invece sempre nelle `answer`.

**Quanto ci si può fidare.** Prima di inviare la risposta, il programma controlla
che ogni cifra, prezzo, percentuale, link ed email sia nelle `answer` usate. Se
ne trova uno inventato, invia il tuo testo originale. Non può però accorgersi di
una promessa fatta senza numeri, come "è gratis", o di un prezzo vero attribuito
al pacchetto sbagliato: il modello ha l'ordine di non farlo, ma può sbagliare. Per
questo prova bene il bot e, dove conta la lettera esatta, usa un reparto con
`fixed`. Con la [revisione](#13-rileggere-le-conversazioni) puoi controllare cosa
ha risposto davvero.

### Un bot di sole FAQ, con più reparti

L'esempio [`configs/massimo-manarini.yaml`](../../configs/massimo-manarini.yaml)
è un bot che risponde e basta: non ha la sezione `outputs` né un reparto
`form`. Le FAQ sono divise in tre reparti `faq` (`chi_sono`, `software_ai`,
`assicurazioni`), ognuno con la sua `description` e i suoi `examples`: il bot
sceglie prima il reparto, poi la risposta. Con molte domande, dividerle per
argomento aiuta il bot a non confondersi. Per provarlo:

```bash
deptbot serve configs/massimo-manarini.yaml --demo
```

e apri `http://127.0.0.1:8000/demo/massimo-manarini`.

Le risposte di questo esempio riassumono i testi pubblici del sito
massimomanarini.com, senza aggiungere nulla. Il bot le adatta alla domanda
(`reply: composed`). Per le domande a cui il sito non
risponde, il bot rimanda alla pagina dei contatti invece di inventare. Se il
sito cambia, va aggiornato anche il file.

## 5. Sezione raccolta dati: il contatto

Anche la raccolta dati è un reparto (`handler: form`). Elenchi i campi che vuoi
e la domanda per ognuno:

```yaml
departments:
  - id: contatto
    handler: form
    description: "L'utente vuole essere ricontattato o chiede un preventivo"
    examples:
      - "voglio essere ricontattato"
      - "vorrei un preventivo"
    sticky: true
    options:
      intro: "Volentieri! Mi servono pochi dati."
      extract: llm
      fields:
        - {name: nome, label: Nome, ask: "Come ti chiami?"}
        - {name: cognome, label: Cognome, ask: "E il cognome?"}
        - {name: telefono, label: Telefono, type: phone, ask: "A che numero possiamo chiamarti?"}
        - {name: email, label: Email, type: email, ask: "E la tua email?"}
      consent:
        ask: "Acconsenti a essere ricontattato con questi dati? Informativa: https://example.com/privacy (sì/no)"
        refused: "Va bene, non invio nulla."
      confirm: "Ecco il riepilogo:\n{summary}\nPosso inviarlo? (sì/no)"
      submit_to: lead
      done: "Grazie {nome}! Ti ricontatteremo presto."
      failed: "Non sono riuscito a inviare la richiesta. Scrivici a info@example.com."
```

Come si comporta il bot:

1. Quando l'utente chiede di essere ricontattato, entra in questo reparto e ci
   resta (`sticky: true`) finché la raccolta non è finita o l'utente scrive
   una frase di uscita come "annulla".
2. Con `extract: llm` il modello legge le risposte in modo naturale: se
   l'utente scrive "sono Mario Rossi, mario@example.com" il bot tiene nome,
   cognome ed email in un colpo solo e chiede solo ciò che manca. Con
   `extract: simple` prende ogni risposta così com'è, una domanda alla volta.
3. **È il programma, non il modello, a controllare i dati**: un'email o un
   telefono scritti male vengono rifiutati e la domanda viene ripetuta.
4. Poi chiede il **consenso**. Senza un "sì" chiaro non invia niente.
5. Mostra il **riepilogo** e chiede conferma. Con "no" ricomincia le domande.
6. Invia i dati all'aggancio indicato in `submit_to`.

I campi possibili:

| Chiave | Significato |
|---|---|
| `name` | nome del campo, minuscolo senza spazi (si usa nell'aggancio come `{nome}`) |
| `label` | come appare nel riepilogo |
| `ask` | la domanda |
| `type` | `text` (normale), `email`, `phone`, `number`, `choice` |
| `choices` | con `type: choice`, le opzioni ammesse, es. `[Bronze, Silver, Gold]` |
| `required: false` | campo facoltativo: l'utente può rispondere "salta" |

Nei testi `done`, `failed` e `confirm` puoi usare i campi tra graffe, per
esempio `{nome}`. In `confirm`, `{summary}` è il riepilogo completo.

## 6. Sezione aggancio: dove vanno i dati

In `outputs` dai un nome all'aggancio (qui `lead`, lo stesso di `submit_to`) e
dici dove e come mandare i dati:

```yaml
outputs:
  lead:
    type: webhook
    options:
      url: "${LEAD_WEBHOOK_URL}"
      method: POST
      body: json
      params:
        nome: "{nome}"
        cognome: "{cognome}"
        telefono: "{telefono}"
        email: "{email}"
        origine: "chatbot"
      timeout_seconds: 5
      retries: 2
```

- **`url`**: l'indirizzo che riceve i dati. Se contiene una chiave segreta,
  scrivila come `${NOME_VARIABILE}`: il valore vero lo metti nelle variabili
  d'ambiente del server (come `export` sopra), così non finisce mai su GitHub.
  Puoi anche scrivere l'indirizzo per intero, per esempio
  `"https://hooks.zapier.com/hooks/catch/123/abc/"`, se non contiene segreti.
- **`method`**: `POST` (i dati viaggiano nel corpo della richiesta) oppure
  `GET` (i dati vengono aggiunti all'indirizzo, tipo
  `pagina.php?nome=Mario&email=...`).
- **`body`**: solo per POST. `json` per webhook e servizi come Zapier o Make;
  `form` se l'indirizzo si aspetta i dati come un modulo HTML (tipico di una
  pagina PHP).
- **`params`**: la **mappatura**. A sinistra il nome del parametro che vuole
  chi riceve, a destra cosa metterci: un campo tra graffe (`"{email}"`), un
  testo fisso (`"chatbot"`) o un misto (`"{nome} {cognome}"`). Se togli
  `params`, il bot manda tutti i campi con il loro nome.
- Campi sempre disponibili oltre ai tuoi: `{submitted_at}` (data e ora
  dell'invio), `{consent_at}` (data e ora del consenso), `{consent_text}`
  (il testo del consenso), `{tenant}`, `{department}`.
- **`headers`** (facoltativo): intestazioni, ad esempio
  `Authorization: "Bearer ${LEAD_TOKEN}"`.
- **`retries`**: se l'indirizzo non risponde o dà un errore del server, il bot
  riprova fino a questo numero di volte. Se fallisce tutto, l'utente legge il
  testo `failed`, che conviene dia un'alternativa (email o telefono).

Esempio con GET verso una pagina PHP:

```yaml
outputs:
  lead:
    type: webhook
    options:
      url: "https://www.example.com/contatti.php"
      method: GET
      params: {n: "{nome}", c: "{cognome}", t: "{telefono}", e: "{email}"}
```

## 7. Il modello linguistico

```yaml
components:
  llm: openai_compatible
llm_options:
  base_url: "https://api.mistral.ai/v1"
  model: "mistral-small-latest"
  api_key_env: MISTRAL_API_KEY
```

`api_key_env` è il **nome** della variabile d'ambiente che contiene la
chiave, non la chiave. Funziona con qualsiasi servizio compatibile con questo
formato cambiando `base_url` e `model`. Per provare senza chiave scrivi
`llm: default` e togli `llm_options`.

## 8. Mettere il chatbot sul sito

```yaml
server:
  title: "Siti Veloci"
  privacy_url: "https://example.com/privacy"
  allowed_origins: ["https://www.sito-del-cliente.it"]
  session_idle_minutes: 30
```

Sul server il bot si avvia con `deptbot serve configs/il-tuo-file.yaml --host
0.0.0.0 --port 8000` (senza `--demo`). Poi, in ogni pagina HTML del sito,
incolla questa riga subito prima di `</body>`:

```html
<script src="https://INDIRIZZO-DEL-BOT/widget.js" data-tenant="siti-veloci" defer></script>
```

- `data-tenant` è il valore di `tenant` nel file di configurazione.
- `allowed_origins` elenca i siti autorizzati a usare il bot. Lasciarlo vuoto
  va bene solo per le prove.
- Facoltativi: `data-color="#e63946"` per il colore, `data-position="left"`
  per metterlo a sinistra.

Se davanti al bot c'è un altro server che gli passa le visite (un *reverse
proxy*, come succede in molti hosting), aggiungi
`--trusted-proxies INDIRIZZO-DEL-PROXY`. Senza, tutti i visitatori sembrano la
stessa persona e si bloccano a vicenda. Non serve se il proxy gira sulla stessa
macchina. Non scrivere `*`: chiunque potrebbe fingersi un altro visitatore.

Dove ospitare il server è ancora da decidere (sempre in UE). Finché non c'è un
server, il bot si prova in locale come al punto 2.

## 9. Protezione dagli abusi

Un chatbot pubblico usa un modello a pagamento, quindi qualcuno potrebbe
tempestarlo di messaggi e farti salire il conto. Questi limiti stanno nella
sezione `server`. Se non li scrivi, valgono i numeri qui sotto (tranne il
ritardo, che di base è spento):

```yaml
server:
  title: "Siti Veloci"
  allowed_origins: ["https://www.sito-del-cliente.it"]
  messages_per_minute: 10             # per visitatore
  reply_delay_seconds: 3              # di base 0: risponde subito
  messages_per_session: 50            # per conversazione
  messages_per_visitor_per_day: 100   # per visitatore, in un giorno
  messages_per_day: 500               # tutti i visitatori insieme
  max_open_sessions: 500              # conversazioni aperte nello stesso momento
```

- **`messages_per_minute`**: oltre questo numero il visitatore legge "Stai
  scrivendo troppo in fretta". Anche aprire la chat conta come un messaggio.
  La raccolta di un contatto richiede 7 o 8 messaggi: sotto 8 rischi di
  bloccare un cliente vero.
- **`reply_delay_seconds`**: la risposta non arriva mai prima di questi
  secondi (da 0 a 30, anche con la virgola: `1.5`). Se il modello ci mette già
  2 secondi e il ritardo è 3, il bot aspetta solo 1 secondo in più. Intanto
  nella chat si vedono i puntini e un secondo messaggio nella stessa
  conversazione viene rifiutato. Rallenta chi insiste in una conversazione,
  non chi ne apre molte: per quello ci sono gli altri limiti.
- **`messages_per_day`** è il **tetto alla spesa**. Raggiunto il limite, il bot
  non usa più il modello e risponde con `limit_reply` fino al giorno dopo. Un
  messaggio può richiedere più di una chiamata al modello.
- **`messages_per_visitor_per_day`** evita che una sola persona consumi tutto
  il tetto e lasci il bot muto per gli altri.
- I conteggi si azzerano a mezzanotte (ora del server) e anche quando riavvii
  il bot. Per questo imposta **anche un limite di spesa nel tuo account
  Mistral**: vale qualunque cosa succeda al bot.
- Un visitatore è riconosciuto dall'indirizzo di rete: chi naviga dallo stesso
  ufficio può contare come uno solo.

**Contatti falsi.** La raccolta dati rifiuta i numeri palesemente inventati
(`3333333333`, `1234567890`) e le email usa e getta più note. Per cambiare
l'elenco, nelle `options` del reparto scrivi per esempio
`blocked_email_domains: ["mailinator.com", "yopmail.com"]`. Un contatto falso
ma verosimile passa comunque: per escluderlo servirebbe un codice di conferma
via email o SMS, che oggi non c'è.

## 10. Privacy, in breve

- I dati vengono inviati solo dopo un "sì" esplicito al consenso.
- Le conversazioni restano in memoria e si cancellano dopo
  `session_idle_minutes` di inattività. Non vengono salvate su disco, a meno che
  tu non accenda la revisione (sezione 13).
- Il widget dice all'utente che sta parlando con un assistente automatico e
  mostra il link alla privacy.
- Testi del consenso e informativa vanno fatti verificare (il progetto prevede
  una revisione GDPR esterna prima di andare online).

## 11. Problemi comuni

- **`deptbot: command not found`**: hai aperto un nuovo Terminale. Rientra
  nella cartella e riattiva l'ambiente con `source .venv/bin/activate`.
- **Il bot risponde sempre "ho un problema tecnico"**: manca la chiave
  `MISTRAL_API_KEY`, oppure non è valida.
- **Windows non fa attivare l'ambiente** ("l'esecuzione di script è
  disabilitata"): scrivi `Set-ExecutionPolicy -Scope Process Bypass` e riprova.
  Vale solo per quella finestra.
- **Non sai se il modello vero risponde**: `deptbot check` seguito dal file di
  configurazione (sezione 2) lo dice, con il motivo se non risponde.
- **Il contatto non arriva**: controlla `LEAD_WEBHOOK_URL`. Il terminale del
  bot scrive una riga `output failed` con il motivo (senza i dati personali).
- **`unknown key`** con `deptbot validate`: una chiave scritta male o
  indentata nel punto sbagliato.

## 12. Il chatbot su Telegram

Lo stesso bot del sito può rispondere anche su Telegram. Le persone aprono un
link come `https://t.me/nome_del_tuo_bot`, premono *Avvia* e scrivono. Reparti,
risposte, raccolta contatti, consenso e aggancio sono quelli già configurati:
non c'è niente da riscrivere.

### Accenderlo, passo per passo

1. **Crea il bot su Telegram.** Apri <https://t.me/BotFather> (è il bot
   ufficiale di Telegram, controlla che abbia la spunta) e scrivi `/newbot`. Ti
   chiede un **nome** (quello che vedono le persone, per esempio "Siti Veloci")
   e uno **username**, che deve finire con `bot`, per esempio
   `siti_veloci_bot`. Lo username forma il link e non si può cambiare dopo.
2. **Copia il token.** BotFather risponde con un codice tipo
   `123456789:AAH...`. È una password: chi ce l'ha controlla il bot. Non
   scriverlo nel file di configurazione, in una chat o su GitHub. Se ti
   scappa, scrivi `/revoke` a BotFather e te ne dà uno nuovo.
3. **Aggiungi la sezione al file del cliente** (nei due esempi c'è già):

```yaml
telegram:
  token_env: TELEGRAM_BOT_TOKEN
```

4. **Metti il token nella variabile d'ambiente e avvia il bot**, nello stesso
   Terminale:

```bash
export TELEGRAM_BOT_TOKEN=il-tuo-token    # Windows: $env:TELEGRAM_BOT_TOKEN="il-tuo-token"
deptbot serve configs/siti-veloci.yaml --demo
```

   Per provarlo con Claude aggiungi `--llm claude`, come nella sezione 2.
5. Il Terminale scrive `Telegram (siti-veloci): il bot è su
   https://t.me/...`: apri quel link dal telefono o dal computer e scrivi.

**Funziona anche dal tuo computer**, senza un server pubblico: è il programma
che chiede a Telegram se ci sono messaggi nuovi. Però risponde solo finché
`deptbot serve` è acceso e il computer è collegato. Per averlo sempre attivo
serve il server della sezione 8. Se resta spento per poco, al riavvio risponde
ai messaggi arrivati nel frattempo.

### Il link da dare alle persone

`https://t.me/nome_del_tuo_bot` va bene ovunque: un pulsante sul sito, la firma
delle email, i social, un codice QR su un volantino. Per esempio, sul sito:

```html
<a href="https://t.me/nome_del_tuo_bot">Scrivici su Telegram</a>
```

Nome, foto e descrizione del bot si cambiano da BotFather con `/mybots`.

### Cosa cambia rispetto al sito

- **Comandi.** Nel menu di Telegram compaiono `/start` (ricomincia da capo),
  `/menu` (torna al menu principale, come il pulsante del widget) e, se c'è
  `privacy_url`, `/privacy`. Funziona anche `/help`, che ripete il benvenuto.
  Le frasi di uscita ("menu", "annulla") valgono come sul sito.
- **Solo testo.** A foto, vocali e adesivi risponde con `unsupported_reply`.
- **Solo chat private.** Se qualcuno lo aggiunge a un gruppo, lì non risponde.
- **Più messaggi di fila.** Su Telegram si scrive a pezzi ("ciao", "quanto
  costa?"): il bot risponde a tutti, uno alla volta e in ordine.
- **Link.** Gli indirizzi nelle risposte diventano cliccabili da soli.

### Le chiavi della sezione `telegram`

Sono tutte facoltative. Questi sono i valori di base, tranne `welcome`:

```yaml
telegram:
  token_env: TELEGRAM_BOT_TOKEN
  welcome: "Ciao! Chiedimi pure prezzi e tempi dei nostri siti."
  notice: "Stai parlando con un assistente automatico."
  privacy_label: "Informativa sulla privacy:"
  unsupported_reply: "Per ora so leggere solo messaggi di testo."
  too_long_reply: "Il messaggio è troppo lungo: puoi scriverlo più breve?"
  slow_down_reply: "Stai scrivendo troppo in fretta: aspetta un momento e riprova."
  start_label: "Ricomincia da capo"
  menu_label: "Torna al menu principale"
  privacy_command_label: "Informativa sulla privacy"
```

| Chiave | Significato |
|---|---|
| `token_env` | il **nome** della variabile d'ambiente con il token, non il token |
| `welcome` | benvenuto su Telegram; se manca, vale quello generale |
| `notice` | aggiunto sotto il benvenuto: dice che risponde un programma |
| `privacy_label` | testo prima del link `privacy_url` della sezione `server` |
| `unsupported_reply` | risposta a foto, vocali, adesivi |
| `too_long_reply` | risposta a un messaggio oltre `max_message_chars` |
| `slow_down_reply` | risposta a chi supera `messages_per_minute` (al massimo una volta al minuto) |
| `start_label`, `menu_label`, `privacy_command_label` | descrizioni dei comandi nel menu |

Per spegnere Telegram togli la sezione, oppure non impostare la variabile: il
bot del sito parte lo stesso e il Terminale scrive `Telegram (...): spento`.

**Più clienti insieme.** Ogni cliente ha il suo bot e il suo token. Se avvii più
file con un solo `deptbot serve`, usa un `token_env` diverso per ognuno, per
esempio `TELEGRAM_BOT_TOKEN_SITI_VELOCI`.

### Protezione dagli abusi

Valgono i limiti della sezione 9, con gli stessi numeri. Qui un visitatore è
una chat Telegram, non un indirizzo di rete. `messages_per_day`, il tetto alla
spesa, e `max_open_sessions` sono **in comune** tra sito e Telegram. Chi arriva
a `messages_per_session` può ripartire con `/start`, ma restano i limiti del
giorno. Con `reply_delay_seconds` il bot mostra "sta scrivendo..." e aspetta.

### Privacy

- I messaggi passano dai **server di Telegram**, che non garantisce che restino
  in UE, e rimangono nella chat di chi scrive. deptbot li salva solo se accendi la revisione
  (sezione 13), e in ogni caso non può cancellarli da Telegram. Se un cliente ha il vincolo "tutto in UE", va deciso
  con lui e con chi fa la revisione GDPR **prima** di accendere Telegram,
  soprattutto se il bot raccoglie contatti.
- Telegram chiede che ogni bot abbia un'informativa sulla privacy. Compila
  `privacy_url` e indica lo stesso indirizzo a BotFather. Senza una tua, vale
  [quella standard di Telegram](https://telegram.org/privacy-tpa).
- Il nome Telegram e il numero di chi scrive non vengono usati, né inviati
  all'aggancio, né scritti nei registri.

### Se qualcosa non va

- **`spento, manca la variabile ...`**: il token non è impostato in *questo*
  Terminale. Ripeti il punto 4.
- **`non contiene un token di Telegram valido`**: copia incompleta. Il token ha
  numeri, i due punti e una sequenza lunga, senza spazi.
- **`token rifiutato`**: il token è stato revocato o è di un bot cancellato.
  Chiedine uno nuovo a BotFather.
- **`già in uso da un altro programma`**: lo stesso bot è acceso altrove (un
  altro Terminale, il server) o è collegato a un altro servizio. Può
  rispondere un solo programma per volta. Per le prove conviene creare un
  secondo bot.
- **`poll failed ... network error`**: la rete blocca Telegram o manca Internet.
  Il bot riprova da solo.
- **Il bot non risponde ma il sito sì**: controlla che il Terminale mostri la
  riga con il link `t.me` e che sia proprio il bot a cui stai scrivendo.

## 13. Rileggere le conversazioni

Per capire se il bot risponde bene bisogna leggere cosa gli scrivono davvero. La
**modalità revisione** conserva le conversazioni per qualche giorno, sul computer
dove gira il bot, e poi le cancella da sola. Di base è spenta.

### Provarla

1. Avvia il bot aggiungendo `--review`:

```bash
deptbot serve configs/siti-veloci.yaml --demo --review
```

   Il Terminale scrive `Revisione (siti-veloci): conversazioni salvate in ...`.
2. Scrivi al bot dalla pagina di prova o da Telegram.
3. In un secondo Terminale (cartella `deptbot`, ambiente attivo) apri la pagina
   con le conversazioni:

```bash
deptbot review configs/siti-veloci.yaml
```

   La pagina è una fotografia: per vedere i messaggi nuovi ripeti il comando.

### Usare la pagina

- **Con un problema** mostra solo le conversazioni in cui il bot non ha capito, ha
  detto che l'argomento è fuori tema, ha avuto un guasto o ha raggiunto un limite.
- Il bot non può sapere se una risposta data con sicurezza era **sbagliata**: per
  quello serve che tu legga anche le altre.
- Su ogni risposta c'è **Segna come sbagliata**, con lo spazio per scrivere cosa
  avrebbe dovuto dire. In basso, **Copia le segnalazioni** prepara un testo da
  incollare nella chat con chi corregge il bot, per esempio Claude. Copialo prima
  di chiudere la pagina: i segni non vengono salvati.

Il bot non impara da solo: migliora quando si correggono domande, risposte ed
esempi nel suo file.

### Tenerla accesa

```yaml
review:
  enabled: true
  retention_days: 30     # da 1 a 90 giorni dall'ultimo messaggio
  notice: "Per migliorare il servizio, questa conversazione viene conservata per un periodo limitato."
```

`notice` è la frase che il visitatore legge insieme al benvenuto.

### Privacy

- Prima di salvare, il programma **oscura** i dati raccolti dal bot (nome,
  telefono, email...), le email, i numeri lunghi, i codici fiscali e gli IBAN: al
  loro posto leggi `[nome]` o `[email]`. Non è infallibile: un nome scritto in
  mezzo a una frase può restare. Tratta le conversazioni come dati personali.
- Vengono salvate in una cartella `.deptbot/revisione` dentro la tua cartella
  utente, fuori dal progetto, così non possono finire su GitHub. Per usarne
  un'altra imposta la variabile `DEPTBOT_REVIEW_DIR`.
- La cancellazione avviene mentre il bot è acceso, o quando usi `deptbot review`.
  Se spegni tutto, i file restano lì.
- Se una persona chiede di cancellare la sua conversazione, trova il **codice**
  nella pagina e scrivi `deptbot review configs/siti-veloci.yaml --delete CODICE`.
  Con `--delete tutte` le cancelli tutte.
- Prima di accenderla sul sito di un cliente, fai verificare durata, avviso e
  informativa nella revisione GDPR.
