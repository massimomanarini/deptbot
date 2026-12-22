# Riferimento della configurazione

Tutte le chiavi del file di un tenant. `tests/test_guide.py` confronta queste
tabelle con il codice: chiavi e valori predefiniti sono quelli veri. "—" vuol
dire **obbligatorio**.

Regole generali:

- Una chiave sconosciuta è un errore di caricamento, mai ignorata.
- `${VARIABILE}` funziona **solo** in `url`, `headers` e `params` di un
  webhook. Altrove resta testo.
- I segnaposto `{campo}` funzionano solo in `confirm`, `done` e `failed` di un
  form e in `params` di un webhook. Lì una graffa letterale si scrive doppia:
  `{{` e `}}`. Una graffa singola non chiusa passa la validazione e fa fallire
  la risposta.
- Un segnaposto scritto male (`{emial}`) **non dà errore**: diventa testo
  vuoto. Controlla sempre un invio di prova.
- In YAML metti tra virgolette i testi che contengono `:`, `#`, `{` o che
  iniziano con un simbolo, e le parole `"no"`, `"yes"`, `"on"`, `"off"`: senza
  virgolette `no` diventa il valore falso.

## Livello principale

<!-- model: tenant -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `version` | `1` | versione del formato, solo `1` |
| `tenant` | — | nome breve del bot, usato negli indirizzi e in `data-tenant` |
| `plugins` | `[]` | moduli Python da importare ([estendere.md](estendere.md)) |
| `welcome` | `"Ciao! Come posso aiutarti?"` | primo messaggio; di' cosa sa fare il bot |
| `low_confidence_reply` | `"Non sono sicuro di aver capito, puoi riformulare?"` | il triage non ha trovato un reparto; elenca gli argomenti |
| `out_of_scope_reply` | `"Mi dispiace, su questo non posso aiutarti."` | i reparti provati non hanno la risposta; offri un'alternativa |
| `exit_phrases` | `["menu", "torna al menu", "esci"]` | frasi di uscita dei reparti che non ne hanno di proprie |
| `exit_reply` | `"Perfetto, ti riporto al menu principale. Dimmi pure su cosa posso aiutarti."` | risposta all'uscita e al pulsante Menu |
| `error_reply` | `"Scusa, ho un problema tecnico momentaneo. Riprova tra qualche istante."` | il modello non ha risposto |
| `limit_reply` | `"Per ora non posso continuare: ho raggiunto il numero massimo di messaggi. Puoi usare i contatti indicati sul sito."` | raggiunto un limite di messaggi |
| `components` | `{}` | implementazioni scelte: `llm`, `vector_store` |
| `llm_options` | `{}` | impostazioni del modello scelto in `components.llm` |
| `outputs` | `{}` | destinazioni dei dati, per nome |
| `departments` | `[]` | i reparti |
| `server` | vedi sotto | widget, siti autorizzati, limiti |
| `telegram` | `null` | lo stesso bot anche su Telegram; senza, spento |
| `review` | vedi sotto | conversazioni conservate per qualche giorno; di base spento |

`components.llm` può essere `openai_compatible`, `claude` o `default` (il
modello finto, usato anche quando `llm` non è indicato). `components.vector_store` può
essere `in_memory`, che però parte sempre vuoto, o un plugin.

## Reparti: `departments`

<!-- model: department -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `id` | — | nome unico, minuscolo; il modello lo legge, quindi sceglilo parlante |
| `handler` | — | `faq`, `form`, `rag`, `custom` o un plugin |
| `description` | `""` | quando scegliere questo reparto: lo legge il triage |
| `examples` | `[]` | messaggi tipici, scritti come li scriverebbe un visitatore |
| `sticky` | `false` | `true`: la conversazione resta qui fino a uscita, fine o transfer |
| `extract` | `[]` | accettata ma **oggi senza effetto** |
| `exit_phrases` | `[]` | se presenti **sostituiscono** quelle generali, non si aggiungono |
| `options` | `{}` | impostazioni dell'handler, qui sotto |

`description` vuota è accettata dalla validazione, ma il triage non ha più
elementi per scegliere: scrivila sempre. Un reparto `sticky` senza alcuna frase
di uscita è un errore.

### Handler `faq`

<!-- model: handler.faq -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `faq` | `[]` | elenco di voci `{question, answer}` oppure `["domanda", "risposta"]` |
| `match` | `keyword` | `llm`: sceglie il modello; `keyword`: parole in comune |
| `reply` | `fixed` | `fixed`: `answer` parola per parola; `composed`: il modello formula la risposta dalle voci. Vuole `match: llm` |
| `instructions` | `""` | solo con `composed`: chi parla, tono, cosa evitare |

- **`reply: fixed`**, per manuali e testi che non vanno cambiati: la risposta è
  `answer`, alla lettera. Il modello legge solo le `question`, **non** le
  `answer`: ciò che serve a scegliere deve stare nella domanda.
- **`reply: composed`**, per aziende e professionisti: il modello legge tutte le
  voci del reparto e la conversazione, e scrive una risposta sul caso del
  visitatore. Può unire più voci. Le chiamate restano 2, con più token.
- Con `composed` il codice controlla ogni risposta: cifre, prezzi, percentuali,
  link ed email devono trovarsi nelle `answer` delle voci usate. Altrimenti il
  visitatore riceve quelle voci come sono scritte e il log scrive `composed reply
  not sent`.
- **Il controllo non vede il resto**: una promessa senza cifre ("è gratis", "te
  lo facciamo subito"), un numero scritto in lettere o una cifra vera riferita
  alla cosa sbagliata possono passare. Dove serve la lettera esatta (condizioni,
  testi legali) metti le voci in un reparto a parte con `reply: fixed`.
- `instructions` dà lo stile, non i fatti: prezzi e servizi vanno nelle voci. Una
  cifra scritta solo qui fa scartare la risposta.
- Usa `match: llm` per un bot vero. `keyword` cerca le parole della domanda
  dentro il messaggio, anche come pezzi di altre parole: basta un "un" in
  comune per dare una risposta sbagliata.
- Con `match: llm`, se il modello si guasta decide `keyword`, la risposta è
  `answer` alla lettera e il log scrive
  `the model failed, using keywords`.
- Nessuna voce adatta: transfer verso un altro reparto.

### Handler `form`

<!-- model: handler.form -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `intro` | `""` | frase prima della prima domanda |
| `extract` | `llm` | `llm`: il modello ricava i campi da frasi libere; `simple`: ogni risposta vale per il campo chiesto |
| `fields` | — | i campi, almeno uno, chiesti in quest'ordine |
| `consent` | `null` | richiesta di consenso; senza, il form non lo chiede |
| `confirm` | `"Ecco il riepilogo:\n{summary}\nConfermi l'invio? (sì/no)"` | riepilogo; `{summary}` elenca i campi |
| `confirm_again` | `"Rispondi sì per inviare o no per correggere."` | la risposta alla conferma non era né sì né no |
| `submit_to` | — | nome di una voce di `outputs` |
| `blocked_email_domains` | `["10minutemail.com", "getnada.com", "guerrillamail.com", "maildrop.cc", "mailinator.com", "sharklasers.com", "temp-mail.org", "tempmail.com", "trashmail.com", "yopmail.com"]` | domini email rifiutati; se la scrivi sostituisce l'elenco |
| `done` | `"Grazie, richiesta inviata."` | invio riuscito |
| `failed` | `"Non sono riuscito a inviare la richiesta, riprova più tardi."` | invio fallito; indica un contatto alternativo |
| `skip_words` | `["salta", "no", "nessuno"]` | risposte che saltano un campo facoltativo |
| `yes_words` | `["si", "sì", "s", "ok", "certo", "confermo", "va bene", "acconsento", "invia", "yes"]` | risposte che valgono sì |
| `no_words` | `["no", "n", "non acconsento"]` | risposte che valgono no |

Ogni voce di `fields`:

<!-- model: form.field -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `name` | — | lettere minuscole, numeri e `_`, senza accenti; diventa `{name}` |
| `ask` | — | la domanda |
| `label` | `""` | nome nel riepilogo; se manca si usa `name` |
| `type` | `text` | `text`, `email`, `phone`, `number`, `choice` |
| `required` | `true` | `false`: si può saltare. La domanda deve dire come ("scrivi salta") |
| `choices` | `[]` | opzioni, obbligatorie con `type: choice` |
| `pattern` | `null` | espressione regolare che deve coprire tutto il valore |
| `invalid` | `""` | messaggio se il valore non va bene; se manca, uno adatto al tipo |

`consent`:

<!-- model: form.consent -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `ask` | — | la domanda, con il link all'informativa |
| `refused` | `"Va bene, non invio nulla. Se cambi idea sono qui."` | risposta senza consenso |

Comportamento da conoscere:

- **Serve `sticky: true`.** Senza, la seconda risposta torna al triage e il
  form si perde. La validazione non lo segnala.
- **Al consenso, tutto ciò che non è in `yes_words` vale no** e chiude il form.
  Il confronto è sulla frase intera: "sì grazie" è un rifiuto. Scrivi nella
  domanda "Rispondi sì o no" e, se vuoi, aggiungi varianti a `yes_words`.
- `yes_words`, `no_words` e `skip_words` sostituiscono l'elenco predefinito:
  riscrivilo per intero.
- "No" alla conferma ricomincia dal primo campo.
- **Il form non risponde a domande** e non passa ad altri reparti: chi chiede
  "quanto costa?" a metà si sente ripetere la domanda, e con `extract: simple`
  quel testo diventa il valore del campo. Metti "annulla" tra le frasi di
  uscita e dillo nell'`intro`.
- Uscire annulla la raccolta: al rientro si riparte da capo.
- I valori li controlla il codice: `email` va in minuscolo; `phone` perde
  spazi, punti e trattini e deve avere da 6 a 15 cifre, con `+` iniziale
  facoltativo, e non essere palesemente finto; `number` resta il testo scritto;
  `choice` vuole una delle opzioni (con `extract: llm` il modello può ricavarla
  dalla frase). Massimo 500 caratteri. Un `text` accetta qualunque cosa: per
  date e orari usa `pattern` o fai confermare a una persona.

### Handler `rag`

<!-- model: handler.rag -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `collection` | `null` | nome della raccolta; se manca, il `tenant` |

Richiede `components.vector_store`: se manca, la validazione passa ma il primo
messaggio al reparto dà errore 500. Non c'è un comando per caricare documenti:
serve un [archivio plugin](estendere.md#archivio-documenti). Il modello riceve
i 4 brani trovati e **solo l'ultimo messaggio**, senza la conversazione
precedente. Nessun brano trovato: transfer.

### Handler `custom`

Nessuna opzione. È una dimostrazione con ordini finti.

## Destinazioni: `outputs`

Ogni voce ha un nome a scelta, da usare in `submit_to`:

<!-- model: output -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `type` | — | `webhook`, `memory` o un plugin |
| `options` | `{}` | impostazioni del tipo scelto |

### Output `webhook`

<!-- model: output.webhook -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `url` | — | `https://…`, `http://…` o `${VARIABILE}` |
| `method` | `POST` | `POST` o `GET` |
| `body` | `json` | solo per POST: `json` o `form` |
| `params` | `null` | nome del parametro → testo con `{campo}`; se manca, invia tutto |
| `headers` | `{}` | intestazioni HTTP |
| `timeout_seconds` | `5.0` | attesa per tentativo, massimo 60 |
| `retries` | `2` | tentativi in più, da 0 a 5 |

- Campi disponibili in `params`: quelli del form più `{submitted_at}`,
  `{consent_at}` (ora UTC), `{consent_text}`, `{tenant}`, `{department}`. Il
  consenso è la prova da conservare: mandalo.
- I valori partono sempre come **testo**, in un oggetto piatto: niente numeri,
  elenchi o oggetti annidati nel JSON. Se servono, scrivi un output plugin.
- Riuscito vuol dire risposta 2xx. Errori di rete e 5xx si ritentano, un 4xx
  no. Dopo un errore a metà, **lo stesso contatto può arrivare due volte**: chi
  riceve dovrebbe tollerarlo.
- Il visitatore aspetta durante l'invio: con i valori predefiniti fino a circa
  16 secondi.
- Una variabile d'ambiente mancante si scopre solo all'invio: il visitatore
  legge `failed` e il log ne scrive il nome.

### Output `memory`

<!-- model: output.memory -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `fail` | `false` | `true`: ogni invio fallisce, per provare `failed` |

Tiene i dati in memoria: solo per i test, mai per un cliente.

## Modello: `llm_options`

### LLM `openai_compatible`

<!-- model: llm.openai_compatible -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `base_url` | `"https://api.mistral.ai/v1"` | indirizzo del servizio, senza `/chat/completions` |
| `model` | `mistral-small-latest` | nome del modello |
| `api_key_env` | `MISTRAL_API_KEY` | **nome** della variabile con la chiave |
| `timeout_seconds` | `20.0` | massimo 120 |
| `max_tokens` | `600` | lunghezza massima di una risposta |

Il servizio deve accettare `response_format` di tipo `json_schema`. La
variabile della chiave deve esistere anche se il servizio non la chiede (per
esempio un modello locale): metti un valore qualsiasi.

### LLM `claude`

<!-- model: llm.claude -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `model` | `claude-sonnet-5-6` | nome del modello |
| `api_key_env` | `ANTHROPIC_API_KEY` | **nome** della variabile con la chiave |
| `effort` | `low` | `low`, `medium`, `high`, o `null` per modelli che non lo prevedono |
| `timeout_seconds` | `30.0` | massimo 120 |
| `max_tokens` | `4000` | comprende il ragionamento; massimo 16000 |

Vuole l'extra `deptbot[claude]`. Non garantisce il trattamento in UE: è per le
prove, non il predefinito di un cliente.

### Quante chiamate al modello

| Situazione | Chiamate |
|---|---|
| FAQ `match: keyword` | 1 (triage) |
| FAQ `match: llm`, o `rag` | 2 |
| messaggio passato a un secondo reparto | fino a 4 |
| messaggio che apre un form `extract: llm` | 2 |
| risposta dentro un form `extract: llm` | 1 |
| consenso, conferma, frase di uscita, `extract: simple` in corso | 0 |

Un'uscita strutturata non valida o un errore temporaneo aggiungono un nuovo
tentativo. Il triage riceve tutta la conversazione conservata
(`history_messages`), quindi i token crescono con la sua lunghezza.

## Server e widget: `server`

<!-- model: server -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `allowed_origins` | `[]` | siti autorizzati, come `https://www.example.com`, senza `/` finale; vuoto = tutti |
| `max_message_chars` | `1000` | massimo 10000; il widget si ferma comunque a 1000 |
| `messages_per_minute` | `10` | per visitatore; conta anche l'apertura della chat |
| `reply_delay_seconds` | `0` | attesa minima prima della risposta, da 0 a 30 |
| `messages_per_session` | `50` | per conversazione |
| `messages_per_visitor_per_day` | `100` | per visitatore |
| `messages_per_day` | `500` | tutto il tenant: è il tetto alla spesa |
| `max_open_sessions` | `500` | conversazioni aperte insieme |
| `session_idle_minutes` | `30` | poi la conversazione si cancella |
| `history_messages` | `20` | messaggi ricordati, minimo 4, contando anche quelli del bot |
| `privacy_url` | `""` | link nel widget, solo `http(s)://` |
| `title` | `"Assistente"` | titolo del widget |

- `https://example.com` e `https://www.example.com` sono due origini diverse:
  elencale entrambe se il sito risponde a entrambe.
- `allowed_origins` ferma i browser, non un programma che chiama l'API: contro
  gli abusi valgono i limiti.
- Un visitatore è un indirizzo IP. Dietro un proxy serve `--trusted-proxies`.
- `messages_per_minute` sotto 8 può bloccare chi compila un form.

## Revisione: `review`

Come si usa: [guida pratica, sezione 13](../README.md#13-rileggere-le-conversazioni).

<!-- model: review -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `enabled` | `false` | salva le conversazioni di sito e Telegram |
| `retention_days` | `30` | giorni dall'ultimo messaggio, da 1 a 90; poi si cancellano |
| `notice` | `"Per migliorare il servizio, questa conversazione viene conservata per un periodo limitato."` | aggiunto al benvenuto quando è accesa; non può essere vuoto |

- `deptbot serve --review` la accende senza modificare il file.
- I file stanno in `~/.deptbot/revisione` o nella cartella indicata da
  `DEPTBOT_REVIEW_DIR`. Una cartella dentro un progetto git viene rifiutata.
- Prima di scrivere vengono oscurati i campi dei form (tranne `choice`), quelli
  di `extract`, email, numeri di almeno 6 cifre, codici fiscali e IBAN. Un
  plugin che raccoglie dati personali deve dichiararli in `extract`. Un nome
  scritto in una frase qualsiasi **può restare leggibile**.
- **Non accenderla per un cliente senza una decisione esplicita**: l'informativa
  privacy deve dirlo.

## Telegram: `telegram`

Creazione del bot, link e privacy sono nella
[guida pratica, sezione 12](../README.md#12-il-chatbot-su-telegram).

<!-- model: telegram -->
| Chiave | Predefinito | Significato |
|---|---|---|
| `token_env` | `TELEGRAM_BOT_TOKEN` | **nome** della variabile con il token, mai il token |
| `welcome` | `""` | risposta a `/start`; se manca, il `welcome` generale |
| `notice` | `"Stai parlando con un assistente automatico."` | aggiunto al benvenuto |
| `privacy_label` | `"Informativa sulla privacy:"` | testo prima di `server.privacy_url` |
| `unsupported_reply` | `"Per ora so leggere solo messaggi di testo."` | foto, vocali, adesivi |
| `too_long_reply` | `"Il messaggio è troppo lungo: puoi scriverlo più breve?"` | oltre `max_message_chars` |
| `slow_down_reply` | `"Stai scrivendo troppo in fretta: aspetta un momento e riprova."` | oltre `messages_per_minute` |
| `start_label` | `"Ricomincia da capo"` | descrizione di `/start` nel menu |
| `menu_label` | `"Torna al menu principale"` | descrizione di `/menu` |
| `privacy_command_label` | `"Informativa sulla privacy"` | descrizione di `/privacy` |

- Si accende con `deptbot serve` solo se la variabile contiene il token. Se
  manca, il sito parte lo stesso e il Terminale scrive `spento`.
- Un bot Telegram per tenant e **un solo programma acceso** per bot: per le
  prove creane un secondo.
- Reparti, form, uscite e limiti sono gli stessi del sito. Tetto giornaliero e
  conversazioni aperte sono in comune tra i due canali.
- I messaggi passano dai server di Telegram, senza garanzia di restare in UE:
  **non accenderlo per un cliente senza una decisione esplicita** del
  proprietario del progetto.
