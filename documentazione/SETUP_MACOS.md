# Setup e verifica macOS

8 novembre 2026, Mac arm64. La copia proviene dalla ZIP del commit
`7972f8b02eb5829889fbcb9f54ca2a45c29837d3`; il repository locale è ancora senza commit.
`git ls-remote origin HEAD` con prompt disabilitato richiede autenticazione GitHub.
Non sono stati modificati riferimenti Git, creati commit o recuperati dati privati.

## Installazione ripetibile

```bash
bash scripts/bootstrap-macos.sh
bash scripts/build-ui.sh
.venv/bin/python -m raglab prepare --corpus .cache/macos-fastapi-pilot
bash scripts/start-ui.sh
```

Prerequisito: `uv` disponibile nel PATH (verificato 0.13.7). Il bootstrap fissa
Python 3.12.16 e Node 24.11.0, verifica SHA-256 dell'archivio ufficiale Node e
installa soltanto in `.venv`, `.tools` e `.cache`. Non usa installazioni globali.
`uv sync --locked` conserva la risoluzione Python; `npm ci` conserva quella npm.
Sono supportati arm64 e x86_64; la verifica di questa sessione riguarda arm64.

`prepare` scarica il tokenizer E5 alla revisione
`614241f622f53c4eeff9890bdc4f31cfecc418b3` e 30 documenti pubblici FastAPI alla
revisione fissata nel codice. Il corpus è stato preparato in cache separata per
conservare quello versionato. Non scarica pesi e non effettua inferenza.

Avvio in primo piano, URL predefinito <http://127.0.0.1:8000>, Ctrl+C per arrestare.
`--port 8001` cambia porta. `RAG_WORKSPACE=percorso` sceglie il workspace.
Per sviluppo, aggiungere al PATH il `bin` Node in `.tools`, avviare il backend
e usare `npm run dev` da `frontend/`.

## Dati sintetici senza credenziali

```bash
.venv/bin/python scripts/evaluate_advisor.py \
  --workspace .cache/macos-advisor-demo \
  --output .cache/macos-advisor-demo/results
RAG_WORKSPACE=.cache/macos-advisor-demo bash scripts/start-ui.sh
```

Al primo account locale, **Associa laboratorio esistente** rende disponibili
il corpus e i dataset importati. È un laboratorio sintetico nuovo, non quello
privato del PC. Senza questa opzione l'account ha un workspace separato.

La modalità senza `--live` importa e valida i riferimenti, controlla input,
annullamento e isolamento. Un provider che solleva sempre un errore rende
impossibile produrre una risposta simulata o una chiamata LLM. In precedenza
l'accodamento del lavoro di prova richiedeva comunque una chiave e terminava
con HTTP 422: corretto, con regressione senza credenziali.

Non eseguire `--live` senza stima e budget esplicito dell'utente. I default
economici dello script non costituiscono autorizzazione a spendere.

## Comandi e risultati iniziali

Registro della prima ricognizione, prima della configurazione della chiave e
della campagna reale. Per lo stato finale vedere le sezioni successive.

- `uv sync --python 3.12 --managed-python --locked`: riuscito; Python 3.12.16, 79 pacchetti installati. Il nuovo bootstrap usa direttamente 3.12.16.
- `bash scripts/bootstrap-macos.sh`: riuscito; checksum Node verificato, v24.11.0.
- `bash scripts/build-ui.sh`: `npm ci`, TypeScript e Vite riusciti. Avvisi su `use client` di React Flow e bundle JS oltre 500 kB; nessun errore di build.
- `raglab prepare --corpus .cache/macos-fastapi-pilot`: 30 documenti, zero esclusioni, tokenizer disponibile.
- Prima suite prima della preparazione: 331 superati, 33 falliti per tokenizer mancante, uno escluso. Ripetizione dopo preparazione: 364 superati, uno escluso in 26,18 s. Il caso escluso verifica la condivisione file specifica di Windows.
- `pytest -q tests/test_synthetic_advisor_dataset.py` dopo la correzione: 4 superati, inclusa la nuova regressione offline, in 3,08 s.
- `ruff check src tests scripts`: superato. `bash -n` sui tre nuovi script: superato.
- `node scripts/check_graph_helpers.mjs`: superato con Node locale.
- `evaluate_advisor.py` offline su `.cache/macos-advisor-audit`: 16 documenti, 24 chunk con E5 e configurazione 256/32, 64 domande, 32 dev/32 test; fonti valide e tutti e sei i controlli superati, zero chiamate remote.
- Hash del dataset originale: 19/19 corrispondenti al manifesto.
- `raglab doctor`: Python 3.12.16, tokenizer disponibile, `llm_configured=false`, chiave OpenRouter mancante. Nessuna chiamata LLM reale verificata.

Suite completa dopo la regressione offline: 365 superati, uno escluso, 26,50 s.
Tre ulteriori casi sul contratto delle citazioni verificano calcolo con/senza
obbligo di fonti e astensione esplicita nel loop: 30 test mirati complessivi
superati. Usano risposte simulate esclusivamente nei test, non misurano qualità LLM.

**Suite alla fine della prima ricognizione: 368 superati, uno escluso in 25,89 s.**
Ruff ripetuto sullo stato finale: superato.

Su richiesta dell'utente è stata infine aperta la configurazione OpenRouter
nel browser accanto alla chat, sul campo vuoto della chiave dell'account locale
di prova. Nessuna chiave letta o inserita dall'agente; nessuna inferenza avviata.
La presenza della chiave non era attestata da questa prima ricognizione.

## Browser reale

Server avviato con `RAG_WORKSPACE=.cache/macos-advisor-audit bash scripts/start-ui.sh`.
Creato soltanto un account QA locale su questo workspace isolato. Verificati:
associazione del corpus sintetico, caricamento del canvas esistente, generazione
disattivata, quesito dev sul timeout di Aster, cinque chunk recuperati, trace
del flusso reale, apertura della fonte originale nella versione corretta.
La fonte in testa contiene il timeout annotato di 17 secondi.

Run `4c287b3f23db44d78bcb2106e7c5edf1`: `retrieval_only`, zero richieste/token API,
zero errori JavaScript osservati. Screenshot in `.cache/macos-browser-qa.jpg`.
Questo percorso non misura qualità LLM, GraphRAG, memoria o comportamento mobile.
Non sono stati trasferiti chiavi, configurazioni o dati privati del PC.

## Prosecuzione: chiave, Langfuse e campagna dev

L'utente ha salvato una nuova chiave nell'account `mac-qa-novera` dopo il rifiuto
HTTP 401 della precedente. Verificata con endpoint gratuito delle chiavi HTTP
200, poi con 139 chiamate effettive OpenRouter. Nessuna chiave stampata o copiata
in `.env`. Il [rapporto dev](VALUTAZIONE_MACOS_DEV.md) documenta fallimenti e
misure; nessuna domanda test/holdout eseguita. La chiave Mac è nuova, non
recuperata dal PC.

Installati Docker ufficiale Apple Silicon e Langfuse locale: guida
[LANGFUSE_LOCALE.md](LANGFUSE_LOCALE.md). Dipendenze opzionali risolte con
`uv sync --extra observability`, lock aggiornato; installazioni successive
con `uv sync --locked --extra observability`. Server/worker 4.76.0, SDK 4.18.0.
Verificati salute HTTP 200, SDK e API; browser reale su lista e dettaglio della
trace del calcolo fallito. Screenshot `.cache/langfuse-calcolo.jpg`.

Campagna eseguita come modulo, conservando il ledger degli errori precedenti:

```bash
.venv/bin/python -m scripts.run_diagnostic_campaign \
  --account-root .cache/macos-advisor-audit --account mac-qa-novera \
  --workspace .cache/campaign-live-v3 \
  --output documentazione/valutazioni/macos-dev-v3 \
  --budget-usd 1 \
  --previous-ledger documentazione/valutazioni/macos-dev-v2/provider-calls.json
```

È un comando **a pagamento**, riportato per riproducibilità, non da lanciare
durante il setup ordinario. Richiede fonti MultiHop in `.cache/multihop-original`,
la chiave dell'account e un output nuovo. Autorizzazione in questa sessione:
massimo 1 USD cumulativo; non azzerare il registro fra i tentativi.

Verifica finale dopo le correzioni:

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check src tests scripts
bash -n scripts/bootstrap-macos.sh scripts/build-ui.sh scripts/start-ui.sh scripts/langfuse-local.sh
bash scripts/build-ui.sh
```

**378 superati, uno escluso in 31,21 s**, Ruff e sintassi shell superati;
TypeScript/Vite riusciti, stessi avvisi di bundle/React Flow. Log locali:
`.cache/caveman-final-tests.log`, `.cache/caveman-final-build.log`.
64 test mirati precedenti superati; nove sui grafi dopo l'ultima regressione.
Replay dell'output reale conservato `462`: accettato dal validatore aggiornato,
zero nuove chiamate. Le fixture generative nei test non sono benchmark LLM.

Al termine della campagna rimaneva il processo precedente sulla porta 8000: il riavvio
finale e il pinning per digest delle immagini sono stati fermati prima
dell'esecuzione dalla revisione automatica dell'approvazione, per limite di
utilizzo Codex. Il blocco non deriva dall'applicazione o da OpenRouter. La build
e i file aggiornati sono pronti; quel processo non ha caricato il nuovo codice.


## Progetto teorico e nome Flowgraph

Nel turno successivo il limite temporaneo della revisione è rientrato.
Il controllo `lsof -nP -iTCP:8000 -sTCP:LISTEN` non rilevava più un server;
avviato `RAG_WORKSPACE=.cache/macos-advisor-audit bash scripts/start-ui.sh`.
Dopo l'ultima modifica al contesto del revisore è stato riavviato lo stesso
processo della sessione: PID finale 62197, avvio completato sulla porta 8000.
Chiavi e dati dell'account conservati. Pinning immagini per digest ancora aperto.

Implementati [progetto teorico JSON e revisione separata](PROGETTO_TEORICO_FLOWGRAPH.md),
export, blocco costruzione/tool/benchmark nel percorso teorico e nome Flowgraph
nelle superfici del workflow frontend. Dieci nuovi casi di test. Comandi:

```bash
.venv/bin/python -m pytest -q tests/test_advisor.py tests/test_graphs.py tests/test_observability.py
.venv/bin/python -m pytest -q
.venv/bin/ruff check src tests scripts
bash scripts/build-ui.sh
```

Prima verifica mirata: 38 superati; successivamente aggiunto il caso di ripresa
teorica dopo chiarimento. **Suite completa finale: 388 superati, uno escluso
Windows, 27,03 s**. Ruff e build superati, avvisi React Flow/bundle conservati.
Log `.cache/design-full-tests.log`, `.cache/design-ui-build.log`.

QA browser su `.cache/design-ui-preview-v1`/porta 8001, corpus sintetico,
esempio manuale chiaramente etichettato: workspace Flowgraph, modalità teorica
predefinita, benchmark non proposti in quella modalità, lettura del progetto e
revisione distinta. JSON manuale in `documentazione/esempi/progetto-pipeline-v1.json`,
screenshot `.cache/design-flowgraph-qa.jpg`. Nessun risultato LLM simulato
presentato come valutazione reale e nessuna chiamata a pagamento in questa fase.

Controllo helper frontend aggiuntivo: `.tools/node-v24.11.0-darwin-arm64/bin/node scripts/check_graph_helpers.mjs` superato. Aggiornati i selettori delle etichette Flowgraph in `check_graph_studio.py`, `check_memory.py`, `check_setup.py`, `check_knowledge.py` e `check_graph_agent.py`; questi script browser completi non sono stati rilanciati. La QA di questa sessione usa il browser controllato e l'esempio manuale descritto sopra.

## Audit offline e primo pilota teorico reale

[Consuntivo](ANALISI_ERRORI_CONSULENTE.md), registro delle run e fixture in
`documentazione/valutazioni/analisi-errori-dev-v1/`. Comandi eseguiti:

```bash
.venv/bin/python -m scripts.analyze_advisor_errors --output documentazione/valutazioni/analisi-errori-dev-v1
.venv/bin/python -m scripts.build_advisor_design_controls
.venv/bin/python -m scripts.evaluate_advisor_design_reviews --output documentazione/valutazioni/analisi-errori-dev-v1/design-reviews-pending.json
.venv/bin/python -m scripts.run_advisor_design_pilot --output documentazione/valutazioni/analisi-errori-dev-v1
```

Queste preparazioni non invocano modelli: 143 richieste archiviate censite,
13 fixture storiche rifiutate dai validatori correnti e 12 controlli teorici
preparati. Nessuna delle dodici revisioni raccolta: stato pending, punteggio null.

Dopo la stima conservativa e l'autorizzazione esplicita di massimo 0,03 USD:

```bash
.venv/bin/python -m scripts.run_advisor_design_pilot --output documentazione/valutazioni/analisi-errori-dev-v1 --live --budget-usd 0.03
```

Tre chiamate reali a Qwen3.7 Flash via OpenRouter, 32.548 token API complessivi,
0,00131814 USD riportati, nessun costo sconosciuto. JSON valido, 15 riferimenti
risolvibili; giudizio coherent del revisore, ma successiva verifica tecnica con
esito da rivedere. Nessun Flowgraph costruito/eseguito e nessuna domanda holdout.
Il protocollo originale e i risultati sono conservati senza riscrittura.

Correzioni successive circoscritte: rimozione dei node_types dal contesto teorico
dell'analista, conservazione dei vincoli nei chiarimenti, regole condivise su
OpenRouter e metriche, riferimenti del revisore versione 2, diagnostica delle
risposte incomplete e allineamento del limite output nel provider del test.
Nessuna seconda proposta LLM dopo queste correzioni.

```bash
.venv/bin/python -m pytest -q --basetemp .cache/pytest-error-block-final
.venv/bin/ruff check src tests scripts
```

**412 test superati, uno escluso Windows, 49,67 s**, Ruff superato. Ultimi 79
test mirati superati. Una verifica mirata sovrapposta alla suite aveva incontrato
un conflitto sulla cartella temporanea di pytest; la verifica finale è isolata e
sequenziale. Log `.cache/error-block-final-verification.log`.

Langfuse: lookup dell'osservazione radice HTTP 200 via API v2 e albero della trace
verificato nel browser, con tre ruoli/tre generazioni. L'endpoint legacy traces
restituisce 404 sulla versione 4; non è un errore del pilota. Screenshot
`.cache/advisor-design-pilot-trace.jpg`, trace `4f5bd7fc08586b92bbf2dd05c052330a`.

Metodo Caveman applicato attraverso le istruzioni disponibili. Nessun tool
Caveman esposto nella sessione e nessun runtime/risparmio Caveman attestato.
I costi reali sono quelli dei ledger OpenRouter, non stime attribuite al plugin.

Server di questa sessione ricaricato dopo i controlli: nessuna consulenza attiva,
PID precedente 62197 arrestato e nuovo processo 71201 avviato sullo stesso
workspace `.cache/macos-advisor-audit`. Verifica HTTP 200 e titolo Flowgraph;
nessuna inferenza durante il riavvio. Il pilota resta nel workspace sintetico
isolato `.cache/advisor-design-pilot-v1`, con risultati esportati nel rapporto.

## Ripresa del 9 novembre — protocollo del consulente

Completato il [consuntivo delle correzioni](CORREZIONI_PROTOCOLLO_CONSULENTE.md)
e aggiornate le guide. Ultima suite del codice di prodotto: 419 superati,
uno escluso Windows, 29,22 s; Ruff e build superati. I comandi e i limiti sono
nel consuntivo. Nessuna modifica al codice di prodotto dopo quei controlli.

Il server precedente non era più in ascolto sulla porta 8000. Repository
locale del consulente letto senza modifiche: un job annullato, nessuno attivo.
Avvio riuscito, PID 48328, stesso workspace:

```sh
RAG_WORKSPACE=.cache/macos-advisor-audit bash scripts/start-ui.sh --port 8000
```

HTTP 200, titolo «AI Studio — Workspace Flowgraph» e nuova etichetta del log
presenti nel bundle servito. Non è una nuova prova browser o della qualità LLM.
Il precedente rifiuto della revisione automatica per limite d'uso non ha impedito
questa attivazione. Primo tentativo con `--host` rifiutato: il parser espone
`--port` e usa già loopback. La verifica HTTP è riuscita con accesso locale
consentito. Nessuna chiave mostrata, inferenza o spesa nuova.

## Rivalutazione dev del 9 novembre

Eseguita la [campagna autorizzata](valutazioni/rivalutazione-protocollo-2026-11-09/README.md)
nel workspace isolato `.cache/rivalutazione-protocollo-2026-11-09-attempt-2`.
58 tentativi OpenRouter, 57 completati e uno 429. Subtotale noto 0,020839782 USD;
totale `null` per il costo sconosciuto. Nessun holdout o modifica al prodotto.
Il primo avvio errato del solo harness è preservato, con zero chiamate.
La memoria si arresta per limite preventivo: 1.997.101 token stimati riservati,
590.759 token riportati dalle risposte completate. Non si dichiara qualità
end-to-end delle risposte o della memoria. Ruff e due nuovi replay offline
superati; l’ultima suite del prodotto resta 419/uno escluso perché i sorgenti
non sono stati modificati durante la raccolta. Report Markdown/HTML aggiornato.
