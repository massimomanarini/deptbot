# Ricette

Configurazioni complete da copiare e adattare. I dati sono inventati. Ogni
blocco è verificato dai test, quindi `deptbot validate` lo accetta com'è.

## Scrivere i reparti

Il triage sceglie leggendo `description` ed `examples`. Perché scelga bene:

- **Una frase concreta** in `description`: "Domande su prezzi, tempi di
  consegna e pagamento", non "Informazioni generali".
- **Da 4 a 8 `examples`** con parole diverse tra loro, comprese forme brevi e
  sgrammaticate ("prezzi?", "quanto viene un sito").
- **Reparti che non si sovrappongono.** Se due possono rispondere alla stessa
  domanda, uniscili o scrivi il confine nella descrizione: "Costi dei corsi.
  Non le iscrizioni".
- **Pochi reparti.** Uno solo di FAQ va bene per iniziare; dividilo quando gli
  argomenti sono davvero distinti.

## Scrivere le FAQ

- Scegli `reply`: `composed` per il sito di un'azienda o di un professionista,
  `fixed` per un manuale o testi da non cambiare.
- Con `composed` le `answer` sono i **fatti** da cui il modello parte: scrivili
  completi e precisi, compreso ciò che **non** è incluso e per chi è adatta ogni
  offerta. Quello che manca, il bot non lo può dire. In `instructions` metti chi
  parla, tu o lei, e cosa evitare.
- Una voce per **ogni domanda vera**, non una per pagina del sito.
- Nella `question` metti la domanda e, tra parentesi, i sinonimi: il modello
  sceglie leggendo solo quella (con `composed` legge anche le risposte).
- L'`answer` deve **reggersi da sola**, perché con `fixed` il visitatore legge solo lei: di'
  "Il pacchetto Silver costa 399 €", non "Sì, 399 €".
- Due o tre frasi. Testo semplice: il widget rispetta gli a capo, ma mostra
  grassetti, elenchi Markdown e link come testo.
- Chiudi con il passo successivo quando ha senso ("Vuoi essere ricontattato?
  Scrivi: ricontattami") e controlla che quella frase porti davvero al form.
- Prevedi le domande **scomode**: rimborsi, reclami, "sei un robot?", "posso
  parlare con una persona?". Se il cliente non ha una risposta ufficiale,
  rimanda al contatto.
- Se due voci danno la stessa risposta, tienine una con più sinonimi.
- Informazioni che scadono (promozioni, chiusure) vanno segnalate nella
  consegna: qualcuno dovrà aggiornare il file.

## Solo FAQ

```yaml
version: 1
tenant: palestra-esempio
welcome: >-
  Ciao! Sono l'assistente automatico della palestra. Chiedimi di orari,
  abbonamenti e corsi.
low_confidence_reply: "Non ho capito bene. Posso parlarti di orari, abbonamenti e corsi."
out_of_scope_reply: "Su questo non ho informazioni. Scrivici a info@example.com."
error_reply: "Ho un problema tecnico. Riprova tra poco o scrivici a info@example.com."
limit_reply: "Per oggi non posso continuare. Scrivici a info@example.com."

components:
  llm: openai_compatible
llm_options:
  model: "mistral-small-latest"
  api_key_env: MISTRAL_API_KEY

departments:
  - id: orari_e_prezzi
    handler: faq
    description: "Orari di apertura, giorni di chiusura, abbonamenti e prezzi"
    examples:
      - "a che ora aprite?"
      - "siete aperti la domenica"
      - "quanto costa un mese"
      - "prezzi?"
    options:
      match: llm
      reply: composed
      instructions: "Parli a nome della palestra, dando del tu, con tono cordiale."
      faq:
        - question: "Quali sono gli orari? (apertura, chiusura, domenica, festivi)"
          answer: "Siamo aperti dal lunedì al venerdì dalle 7 alle 22 e il sabato dalle 9 alle 18. La domenica siamo chiusi."
        - question: "Quanto costa l'abbonamento? (prezzo, mensile, annuale)"
          answer: "L'abbonamento mensile costa 50 €, quello annuale 480 €."

  - id: corsi
    handler: faq
    description: "Corsi di gruppo: quali sono, per chi, come si prenotano. Non i prezzi degli abbonamenti"
    examples:
      - "fate yoga?"
      - "che corsi avete"
      - "come prenoto una lezione"
    options:
      match: llm
      reply: composed
      instructions: "Parli a nome della palestra, dando del tu, con tono cordiale."
      faq:
        - question: "Quali corsi ci sono? (yoga, pilates, spinning, lezioni)"
          answer: "Abbiamo yoga, pilates e spinning, tutti adatti anche a chi comincia."
        - question: "Come si prenota un corso? (prenotazione, posto, iscrizione)"
          answer: "Si prenota alla reception, fino a un'ora prima della lezione."

server:
  title: "Palestra Esempio"
  privacy_url: "https://example.com/privacy"
  allowed_origins: ["https://example.com", "https://www.example.com"]
```

## FAQ e richiesta di appuntamento

Il bot raccoglie una **richiesta**, non fissa l'appuntamento: non conosce
l'agenda. I testi devono dirlo.

```yaml
version: 1
tenant: studio-esempio
welcome: "Buongiorno! Posso darle informazioni sullo studio o raccogliere una richiesta di appuntamento."
low_confidence_reply: "Non ho capito. Posso parlarle dei servizi o raccogliere una richiesta di appuntamento."
out_of_scope_reply: "Su questo non so risponderle. Può scrivere a studio@example.com."
exit_phrases: ["menu", "annulla", "esci", "basta"]
exit_reply: "Va bene, non ho inviato nulla. Mi chieda pure altro."
limit_reply: "Per ora non posso continuare. Può scrivere a studio@example.com."

components:
  llm: openai_compatible
llm_options:
  model: "mistral-small-latest"
  api_key_env: MISTRAL_API_KEY

outputs:
  segreteria:
    type: webhook
    options:
      url: "${SEGRETERIA_WEBHOOK_URL}"
      headers: {Authorization: "Bearer ${SEGRETERIA_TOKEN}"}
      params:
        nominativo: "{nome}"
        telefono: "{telefono}"
        email: "{email}"
        servizio: "{servizio}"
        preferenza: "{quando}"
        origine: "chatbot {tenant}"
        consenso_il: "{consent_at}"
        consenso_testo: "{consent_text}"

departments:
  - id: informazioni
    handler: faq
    description: "Servizi dello studio, sede, orari"
    examples: ["dove siete?", "che servizi offrite", "orari dello studio"]
    options:
      match: llm
      reply: composed
      instructions: "Parli a nome dello studio, dando del lei, con tono professionale. Non dare consulenze."
      faq:
        - question: "Dove si trova lo studio? (indirizzo, sede, parcheggio)"
          answer: "Lo studio è in via Esempio 1, a Bologna. C'è un parcheggio pubblico di fronte."

  - id: appuntamento
    handler: form
    description: "L'utente vuole un appuntamento o essere richiamato"
    examples: ["vorrei un appuntamento", "posso prenotare una consulenza?", "mi richiamate?"]
    sticky: true
    options:
      intro: "Volentieri. Le faccio qualche domanda; per interrompere scriva annulla."
      fields:
        - {name: nome, label: Nome e cognome, ask: "Il suo nome e cognome?"}
        - {name: telefono, label: Telefono, type: phone, ask: "A che numero possiamo richiamarla?"}
        - {name: email, label: Email, type: email, required: false, ask: "La sua email? (scriva salta se preferisce)"}
        - name: servizio
          label: Servizio
          type: choice
          choices: ["Prima consulenza", "Controllo", "Altro"]
          ask: "Per quale servizio? Prima consulenza, Controllo o Altro."
          invalid: "Scelga tra Prima consulenza, Controllo e Altro."
        - {name: quando, label: Preferenza, ask: "Quali giorni e orari preferisce?"}
      consent:
        ask: "Acconsente a essere ricontattato con questi dati? Informativa: https://example.com/privacy. Risponda sì o no."
        refused: "Va bene, non ho inviato nulla."
      yes_words: ["sì", "si", "ok", "certo", "va bene", "acconsento", "confermo", "sì grazie", "si grazie", "sì acconsento"]
      confirm: "Riepilogo:\n{summary}\nInvio la richiesta? (sì/no)"
      submit_to: segreteria
      done: "Grazie {nome}. La segreteria la richiamerà per concordare l'orario."
      failed: "Non sono riuscito a inviare la richiesta. Scriva a studio@example.com."

server:
  title: "Studio Esempio"
  privacy_url: "https://example.com/privacy"
  allowed_origins: ["https://www.example.com"]
```

## Due form con destinazioni diverse

Commerciale e assistenza, ognuno con i suoi campi. Le descrizioni segnano il
confine: chi è già cliente e chi non lo è.

```yaml
outputs:
  commerciale:
    type: webhook
    options: {url: "${COMMERCIALE_WEBHOOK_URL}"}
  assistenza:
    type: webhook
    options: {url: "${ASSISTENZA_WEBHOOK_URL}"}

departments:
  - id: preventivo
    handler: form
    description: "Un nuovo cliente chiede un preventivo o vuole comprare"
    examples: ["vorrei un preventivo", "voglio comprare", "mi fate un'offerta?"]
    sticky: true
    options:
      fields:
        - {name: nome, ask: "Come ti chiami?"}
        - {name: email, type: email, ask: "La tua email?"}
        - {name: richiesta, ask: "Di cosa hai bisogno?"}
      consent: {ask: "Possiamo usare questi dati per risponderti? (sì/no)"}
      submit_to: commerciale

  - id: problema
    handler: form
    description: "Chi è già cliente segnala un guasto o un problema"
    examples: ["il sito non funziona", "ho un problema", "non riesco ad accedere"]
    sticky: true
    options:
      fields:
        - {name: email, type: email, ask: "Con quale email sei registrato?"}
        - {name: descrizione, ask: "Descrivi il problema."}
      consent: {ask: "Possiamo usare questi dati per aiutarti? (sì/no)"}
      submit_to: assistenza
```

L'email dell'assistenza serve a chi risponde: il bot **non** deve usarla per
mostrare dati del cliente.

## Collegare la destinazione

**Webhook con JSON (Zapier, Make, n8n e simili).** `method: POST`,
`body: json`. Se l'indirizzo contiene un codice segreto, mettilo in una
variabile. Fai un invio di prova prima di mappare i campi dall'altra parte: di
solito li riconoscono dal primo messaggio ricevuto.

**Pagina PHP con `$_POST`.** Serve `body: form`; con `json`, `$_POST` resta
vuoto.

```yaml
outputs:
  lead:
    type: webhook
    options:
      url: "https://www.example.com/contatti.php"
      method: POST
      body: form
      params: {nome: "{nome} {cognome}", tel: "{telefono}", mail: "{email}"}
```

**GET.** I dati finiscono nell'indirizzo e quindi, spesso, nei log di chi
riceve. Usalo solo se la destinazione non accetta POST.

**Più destinazioni per lo stesso form.** Non si può: `submit_to` è uno solo.
Smista dal servizio che riceve, o scrivi un output plugin.

## Bot in un'altra lingua

Scrivi nella lingua scelta tutte le frasi generali, le FAQ e i testi del form,
**compresi** tutti quelli della sezione `telegram`, se c'è, `confirm_again`, `invalid` di ogni campo, `yes_words`, `no_words`
e `skip_words`. Restano in italiano i pulsanti e gli avvisi del widget. Per due
lingue fai due file con `tenant` diversi e metti il `data-tenant` giusto in ogni
versione del sito.
