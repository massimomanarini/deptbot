# Guida per gli agenti: costruire il chatbot di un cliente

Questa parte della guida è per chi **realizza** il chatbot di un cliente: di
solito un agente AI (Claude Code o simili), guidato da una persona che non
scrive codice. La [guida pratica](../README.md) spiega le stesse cose in modo
più discorsivo.

Qui trovi il comportamento del codice **com'è oggi**. Gli ADR in `docs/adr/`
descrivono invece dove si vuole arrivare: non dare per disponibile una
funzione solo perché è in un ADR o nella roadmap.

| File | Quando leggerlo |
|---|---|
| questo | sempre, per primo: metodo, scelte, limiti |
| [riferimento.md](riferimento.md) | mentre scrivi il YAML: ogni chiave, tipo e valore predefinito |
| [ricette.md](ricette.md) | per partire da un caso simile, e per scrivere buone FAQ |
| [estendere.md](estendere.md) | solo se il YAML non basta e serve un plugin Python |
| [collaudo.md](collaudo.md) | per provare il bot, metterlo online e capire gli errori |

Se devi modificare **il framework** (`src/deptbot/`) e non il bot di un
cliente, le regole sono in [AGENTS.md](../../../AGENTS.md).

## 1. Il modello mentale

Un bot è **un file YAML**, il *tenant*. Contiene dei **reparti**
(`departments`); ogni reparto ha un **handler**, cioè un modo di rispondere.

Per ogni messaggio:

1. Se il visitatore è in un reparto e scrive una **frase di uscita**
   (`exit_phrases`), torna al menu. Il confronto ignora maiuscole e
   punteggiatura, ma la frase deve essere **tutto** il messaggio.
2. Se è in un reparto con `sticky: true`, il messaggio va a quel reparto.
3. Altrimenti il **triage** sceglie il reparto: il modello legge la
   conversazione e, di ogni reparto, `id`, `description` ed `examples`.
   Se la sua sicurezza è sotto 0,5 il bot risponde `low_confidence_reply`.
4. Il reparto risponde, oppure dice "non è roba mia" (*transfer*): il triage
   riprova **una sola volta** escludendo quel reparto. Se nessuno lo prende,
   la risposta è `out_of_scope_reply`.
5. Se il modello non risponde (chiave, rete, quota), la risposta è
   `error_reply` e la conversazione resta dov'era.

Conseguenze pratiche:

- La qualità del bot dipende soprattutto da `description` ed `examples`.
- `sticky: true` serve quando il reparto **fa domande** e aspetta risposte.
  Un `form` deve averlo; una FAQ di norma no.

## 2. Quale handler usare

| Il cliente vuole… | Usa | Codice? |
|---|---|---|
| rispondere sui servizi di un'azienda o di un professionista, adattandosi a chi scrive | `faq` con `match: llm` e `reply: composed` | no |
| riportare un manuale o testi da non cambiare | `faq` con `match: llm` (`reply: fixed`) | no |
| raccogliere contatti, preventivi, prenotazioni **da confermare** | `form` + `outputs` | no |
| mandare i dati a Zapier, Make, un CRM con webhook, una pagina PHP | output `webhook` | no |
| ricevere i dati per email | webhook verso un servizio che invia email, oppure un output plugin | [ricetta](estendere.md#output-email) |
| consultare un gestionale (disponibilità, listino) | un handler plugin | [ricetta](estendere.md#handler-consultazione) |
| rispondere anche su Telegram | la sezione `telegram` | no |
| rispondere da manuali e documenti lunghi | `rag` | serve un archivio plugin: [ricetta](estendere.md#archivio-documenti) |

Scegli sempre la soluzione più in alto che basta. `faq` con
`reply: fixed` risponde **parola per parola** con il testo scritto da te. Con
`reply: composed` il modello riformula, e il codice blocca cifre e indirizzi che
non sono nelle voci ([dettagli e limiti](riferimento.md#handler-faq)). `rag` fa
scrivere la risposta al modello senza controlli: non usarlo per prezzi,
condizioni o promesse.

L'handler `custom` è un **esempio finto** (ordini inventati, scritti nel
codice). Non usarlo per un cliente: copiane l'idea in un plugin.

## 3. Cosa chiedere prima di iniziare

Raccogli queste informazioni. Quelle con **(blocca)** servono per andare
online; per una prova usa un segnaposto evidente e dillo nella consegna.

1. **Scopo**: solo informazioni, o anche contatti?
2. **Contenuti (blocca)**: sito, listino, FAQ esistenti. Chi li conferma?
3. **Cosa il bot non deve dire**: sconti, consulenze, temi delicati.
4. **Contatto alternativo (blocca)**: email, telefono o pagina da indicare
   quando il bot non sa rispondere, raggiunge un limite o si guasta.
5. **Tono**: tu o lei, nome dell'azienda, frase di benvenuto.
6. **Dati da raccogliere**: solo quelli necessari a richiamare la persona.
   Quali sono facoltativi?
7. **Destinazione dei dati (blocca se c'è un form)**: indirizzo, GET o POST,
   nomi esatti dei parametri, eventuale token.
8. **Privacy (blocca)**: link all'informativa e testo del consenso, approvati
   dal cliente o dal suo legale.
9. **Siti (blocca)**: domini su cui comparirà il widget, con e senza `www`.
10. **Modello**: di base Mistral, perché i dati devono restare in UE. Un altro
    fornitore lo decide il proprietario del progetto.
11. **Telegram**: serve? I messaggi escono dai soli server UE: decide il cliente.
12. **Revisione**: si possono conservare le conversazioni per qualche giorno, per
    migliorare il bot? Va scritto nell'informativa: decide il cliente.
13. **Traffico previsto e spesa massima**: per i limiti della sezione `server`.

**Non inventare mai** prezzi, tempi, garanzie, contatti o testi legali. Se un
dato manca, scrivi una risposta che rimanda al contatto alternativo.

## 4. Procedura

1. **Prepara l'ambiente** dalla cartella del repository:

   ```bash
   python3 -m venv .venv && source .venv/bin/activate
   pip install -e ".[dev]"
   ```

   `dev` comprende già server, Claude SDK e pytest.
2. **Parti da un esempio**: `configs/massimo-manarini.yaml` (sole FAQ) o
   `configs/siti-veloci.yaml` (FAQ e contatto), oppure una
   [ricetta](ricette.md). Cambia `tenant`: diventa parte degli indirizzi,
   quindi usa minuscole, numeri e trattini.
3. **Scrivi le frasi generali**, poi i reparti, poi `outputs` e `server`. Per
   ogni chiave controlla il [riferimento](riferimento.md).
4. **Valida** dopo ogni modifica: `deptbot validate percorso/file.yaml`.
5. **Scrivi i dialoghi di prova** ([collaudo](collaudo.md#dialoghi)): almeno
   una domanda per reparto, una fuori tema e, se c'è un form, invio riuscito,
   consenso negato e annullamento.
6. **Prova con il modello finto**, senza chiavi né costi:
   `deptbot serve file.yaml --llm default --demo`.
7. **Prova con il modello vero**: `deptbot check file.yaml`, poi fai nella
   pagina di prova le domande come le scriverebbe un cliente, errori compresi.
   Il modello finto non dice nulla sulla qualità del triage vero.
8. **Consegna** (sezione 6).

## 5. Regole da non violare

- **Il repository è pubblico.** Niente chiavi, token, indirizzi segreti di
  webhook o dati di persone. I dati di un cliente vero ci entrano solo se il
  proprietario del progetto lo ha detto; altrimenti tieni YAML e plugin in una
  cartella fuori dal repository: tutti i comandi accettano qualsiasi percorso.
- **Segreti solo in variabili d'ambiente.** Il YAML ne contiene il nome
  (`api_key_env: MISTRAL_API_KEY`, `"${LEAD_TOKEN}"`). Non chiedere alla
  persona di incollare una chiave in chat: dille quale variabile impostare.
- **Niente comportamento di un cliente nel framework.** Va nel YAML o in un
  plugin.
- **Sapere un codice non è identificarsi.** Non mostrare dati personali a chi
  scrive un numero d'ordine o di polizza: chiunque può provarne altri. Oggi il
  framework **non ha** un accesso verificato, quindi bot in aree riservate e
  dati personali non si possono ancora fare. Se servono, fermati e dillo.
- **I permessi si applicano nel codice**, mai chiedendo al modello di
  comportarsi bene.
- **Non allentare la validazione** e non modificare un test perché passi.
- **Le domande aperte** in [OPEN_QUESTIONS.md](../../OPEN_QUESTIONS.md)
  (fornitore, hosting, lingue) le decide il proprietario.

## 6. Quando il lavoro è finito

- [ ] `deptbot validate` dice `OK`.
- [ ] I dialoghi di prova passano.
- [ ] `deptbot check` dice `OK` con il modello scelto, oppure hai scritto che
      non è stato provato e perché.
- [ ] Ogni prezzo, orario e contatto viene da una fonte del cliente.
- [ ] Nessun segreto nei file (`git diff` riletto).
- [ ] Un invio di prova del form è arrivato a destinazione, con tutti i
      parametri compilati.
- [ ] `allowed_origins`, `privacy_url` e `limit_reply` sono compilati.

Alla persona riferisci, in parole semplici: cosa sa fare il bot, cosa hai
provato davvero e cosa no, quali segnaposto restano, quali variabili
d'ambiente impostare e quali decisioni spettano a lei.

## 7. Cosa oggi non c'è

Non prometterlo e non simularlo nel YAML:

- accesso verificato, aree riservate, azioni che modificano dati;
- statistiche e pannello di controllo online; le conversazioni si possono
  conservare e rileggere solo sul computer del bot ([revisione](collaudo.md#rileggere-le-conversazioni-vere));
- passaggio a un operatore umano in chat (si può raccogliere il contatto);
- caricamento automatico di documenti o lettura di un sito;
- allegati, immagini, pulsanti e testo formattato; link cliccabili nel widget
  (su Telegram lo sono);
- altri canali, come WhatsApp o Messenger;
- testi del widget in altre lingue o modificabili dal YAML;
- conferma del contatto con codice via email o SMS;
- più processi o server per lo stesso bot: sessioni e conteggi sono in
  memoria.
