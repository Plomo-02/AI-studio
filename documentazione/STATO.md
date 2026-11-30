# Stato verificato

Aggiornato il 30 novembre 2026. Questo file descrive l'implementazione verificata del codice; ANALISI.md conserva il piano storico completo.

[Prima run dal comando TOML](valutazioni/novera-counselor-runs/20261116T092845Z-9125cb/README.md), 16 novembre 2026: Langfuse locale avviato e trace ricevuta, ma consulenza arrestata in discussion. GraphRAG ha risposto a una risposta di Classic RAG usando `kind=answer` e `reply_to` non valido; quattro rifiuti identici, limite di passi. 16 chiamate, 0,03783685 USD riportati, nessun holdout, nessun progetto o Flowgraph nuovo. Totale campagna prudente con riserve 0,268356646/0,50 USD.

[Correzione del dialogo tra specialisti](valutazioni/novera-counselor-runs/20261116T092845Z-9125cb/README.md#correzione-verificata-offline). Il backend distingue domande pendenti e risposte da integrare nel report. Nel caso Novera, omette il messaggio facoltativo improprio, conserva il report validato e spiega la decisione in Attività e log e Langfuse. Le domande pendenti richiedono ancora una risposta esplicita. Riproduzione offline dello scambio storico e caso con inbox mista superati nella suite mirata (58 test). Ruff e build frontend superati.

[Seconda run reale](valutazioni/novera-counselor-runs/20261116T100154Z-20498d/README.md): il protocollo GraphRAG/Classic RAG è superato e gli specialisti arrivano al progetto. Il critico trova una dipendenza `rerank` assente, ma il validatore rifiuta il finding perché quella dipendenza non esiste. Tre rifiuti e una quarta chiamata senza costo riportato fermano la run prima del ritorno al progettista. Totale prudente campagna 0,367171471/0,50 USD. La correzione successiva deve validare i finding di dipendenze mancanti contro il catalogo nodi senza richiedere che la dipendenza sia già nel progetto.

[Correzione validator dei finding](../src/raglab/advisor/design.py) e [test](../tests/test_advisor_collaboration.py): ora `missing_dependency` può indicare un nodo assente solo se `node_type` è nel catalogo e coincide con `dependency`; gli ID arbitrari, gli auto-collegamenti e le dipendenze già presenti restano rifiutati. La run seguente non ha raggiunto il critico, quindi la verifica live di questo percorso resta aperta. Altra correzione: [diagnostica e guida ricetta](../src/raglab/advisor/specifications.py) distinguono componenti senza mapping, extra e duplicati; il prompt colloca alternative future fuori dalla pipeline primaria. **59 test mirati**, Ruff e controllo formato superati.

[Run successive](valutazioni/novera-counselor-runs/20261116T203113Z-31659e/README.md) mostrano due blocchi distinti: il primo progetto includeva `future_hybrid` senza mapping (rifiuto corretto, messaggio diagnostico insufficiente); il secondo si è fermato al guard di costo prima della revisione. Totale prudente campagna **0,459901151/0,50 USD**, residuo **0,040098849 USD**. Il piano TOML impedisce altre run da 0,08 USD. La revisione live dopo la patch non è ancora verificata.

[Avvio Novera con TOML e un comando](AVVIO_RUN_NOVERA_TOML.md): configurazione senza credenziali, controllo del budget cumulativo, percorsi nuovi per ogni run, avvio di Langfuse locale e flush delle trace. Il comando è stato verificato in modalità piano e nella run live del 16 novembre citata sopra.

## Nuova run reale del counselor — 13 novembre 2026

[Run GLM con ricetta v2](valutazioni/consulente-specialisti-2026-11-13/glm-full-3/README.md): 29 chiamate per 0,09506996 USD riportati; un ciclo `revise` corregge quattro dipendenze mancanti; progetto finale `coherent` e compilazione fedele delle scelte tipizzate. Nuovo indice locale con 16 documenti/88 chunk, indice attivo invariato; due interrogazioni dev reali con multi-query e BM25 riuscite in modalità `retrieval_only`, 0,00005612 USD. Nessuna risposta generata, confronto di qualità o holdout misurati. Nove output intermedi rifiutati e corretti. Le domande dev sono state importate ma il counselor non le ha ricevute (`dataset_id=null`). Il parsing nuovo richiede riallineamento delle evidenze golden prima di calcolare metriche di retrieval. Totale campagna riportato 0,181813546 USD; con riserve per costi sconosciuti 0,230519796 USD su 0,50 USD autorizzati.

## Fedeltà del Flowgraph compilato — 13 novembre 2026

[Contratto e limiti della traduzione](FEDELTA_FLOWGRAPH_COMPILATO.md): ricetta v2 con scelta esplicita di indice riusato o ricostruito, candidato chunking/parsing e specifica multi-query. Il compilatore crea la dipendenza dal nuovo indice e, quando previsto, costruisce il KG da quell'indice. La prova confronta anche nodi, parametri query, risorse, binding e collegamenti. La ricetta v1 della run GLM è ora rifiutata; non è stata reinterpretata come un nuovo progetto approvato. Verifica offline: 20 test focalizzati, suite completa con 486 superati e uno saltato; percorso esecutivo con generatore simulato. Nessuna nuova valutazione reale del counselor o della qualità delle risposte.

## Collaborazione del counselor — correzioni successive alla run

[Run completa GLM su tutti i ruoli pertinenti](valutazioni/consulente-specialisti-2026-11-10/glm-full-1/README.md): budget complessivo 0,50 USD autorizzato; 16 nuove chiamate, 0,039143 USD riportati, consulenza teorica completata con critico `coherent` e un tool `list_resources` usato. I comportamenti fissi di generate vengono riconosciuti. Non si attiva una seconda revisione del progetto. La diagnosi storica del compilatore rivela perdita di multi-query e del chunking strutturale proposto, nonostante `preservation=passed`. La correzione del 13 novembre rende la vecchia ricetta non compilabile e richiede una nuova ricetta v2 revisionata; i risultati della run non sono stati riscritti. Nessuna pipeline eseguita o bozza applicata. Totale campagna: 0,086687466 USD riportati più tre richieste storiche dal costo sconosciuto; totale riportato più riserve 0,124194091 USD entro 0,50 USD.

[GLM low nel runtime di tutti i ruoli](GLM_COUNSELOR_RUNTIME.md): nuove consulenze con GLM 5.3 Flash, ragionamento low nativo nel trasporto OpenRouter e configurazione persistita; UI allineata. Specialisti, progettista e critico ricevono ora istruzioni e controlli fissi di generate, distinti dai parametri configurabili e dalla qualità semantica non garantita. Verifiche: Ruff, 466 test superati e uno saltato, build frontend superata. La run reale successiva è documentata sopra.

[Prova GLM 5.3 Flash sul critico](valutazioni/consulente-specialisti-2026-11-10/CONFRONTO_GLM.md): l'endpoint richiede ragionamento attivo. Dopo due HTTP 400 e una risposta troncata a 16.384 token, GLM con effort low produce una revisione formalmente valida in una chiamata, 68,9 secondi e 0,00530745 USD riportati. Ritira la falsa critica Qwen sul collegamento e riconosce i parametri reali di generate; propone però un agente senza considerare le policy già nel runtime. Prova di un solo critico, non di tutto il counselor. Quattro richieste totali, 0,01748240 USD nuovi costi riportati e due richieste dal costo sconosciuto. Campagna: 75 richieste/tentativi e 0,047544466 USD riportati; conteggio comprensivo delle riserve 0,085051091 USD entro il tetto 0,12 USD. Nessuna superiorità generale dimostrata.

[Verifica reale dei nuovi controlli](valutazioni/consulente-specialisti-2026-11-10/attempt-5/resume-4/README.md): quattro chiamate del critico, 0,002250138 USD riportati, arresto per quattro correzioni non valide su `generate.require_sources`. Il backend blocca il parametro inesistente prima dell'inoltro; il modello non recepisce il feedback. Nessun tool richiesto e nessuno specialista riaperto. Il checkpoint individuale resta verificato solo offline. Totale campagna aggiornato: 71 richieste/tentativi e 0,030062066 USD riportati più una richiesta storica dal costo sconosciuto.

[Correzioni del flusso dopo il fallimento GraphRAG](CORREZIONI_FLUSSO_REVISIONE.md): riparazioni con checkpoint individuale, coda e storico persistiti prima delle chiamate, fase di riparazione distinta da fine lavoro, report precedente e motivo di riattivazione per ogni specialista; domande con risposta obbligatoria oppure blocco/rifiuto esplicito; critiche tipizzate su dipendenze e parametri verificate dal codice prima dell'inoltro. I giudizi semantici restano soggetti a errore del modello. Verifiche offline, nessun nuovo costo OpenRouter.

Verifiche aggiornate di questo intervento: Ruff superato; suite completa sul Mac con **462 superati, uno saltato**.

[Ripresa reale con progettista e critico](valutazioni/consulente-specialisti-2026-11-10/attempt-5/RIPRESE.md): autorizzate altre 30 richieste entro 0,12 USD, totale campagna 67 richieste/tentativi e 0,027811928 USD riportati più una richiesta storica dal costo sconosciuto. Corretto il campo delle risposte a revisioni assenti (38 test mirati e Ruff superati). Il critico emette un giudizio negativo con alcuni problemi non sostenuti dal progetto; il ciclo riattiva gli specialisti, ma si ferma su GraphRAG durante la riparazione. Nessun tool invocato. Restano problemi di controllo semantico dei rilievi e checkpoint dei singoli specialisti; nessun miglioramento empirico della qualità RAG dimostrato.

[Verifica reale successiva](valutazioni/consulente-specialisti-2026-11-10/attempt-5/README.md): 21 chiamate, 0,006930118 USD riportati, arresto al tetto residuo di richieste prima di progettista e critico. Requisiti con provenienza corretti dopo feedback, specifiche generative presenti, dialogo Query–Classic RAG collegato correttamente; una domanda a Prompt irrisolta, zero tool invocati e otto output rifiutati. Questa run non verifica ancora il ciclo reale del critico. Campagna complessiva: 50 richieste/tentativi, 0,018730768 USD riportati e una richiesta dal costo sconosciuto.

[Correzioni e limiti](CORREZIONI_COLLABORAZIONE_CONSULENTE.md): requisiti vincolanti con origine testuale verificata, messaggi con destinatari validi e risposte collegate, consegna senza ripetizioni, configurazioni proposte oppure esclusione/blocco esplicito, tool di lettura più pertinenti al critico, rilievi indirizzati ai responsabili e revisioni limitate con risposte puntuali e dissensi conservati. Le verifiche sono offline; non è stata ripetuta una run pagata e non è dimostrato un miglioramento della qualità del modello.

Verifiche: suite completa 456 superati e uno saltato; Ruff superato. Dopo l'ultima correzione per conservare gli hash dei progetti storici in compilazione, 28 test specialisti/compilazione superati, compreso il nuovo caso di compatibilità.

## Contratti specialisti e compilazione Flowgraph — 10 novembre 2026

[Run reale Novera con nuovi contratti](valutazioni/consulente-specialisti-2026-11-10/README.md): il quarto tentativo ha completato una consulenza teorica dopo avere limitato lo schema di ciascuno specialista ai campi del proprio dominio. 23 chiamate OpenRouter, 0,010333378 USD riportati nel tentativo riuscito; 29 richieste/tentativi e 0,011800650 USD riportati nell'intera campagna, più una richiesta dal costo sconosciuto. 47 test mirati e Ruff superati. Il critico ha detto `coherent`, ma `flowgraph_recipe=null`, nessun tool specialista è stato usato, la pipeline non è stata eseguita e la qualità RAG non è stata misurata. Langfuse non era disponibile in questa run perché Docker non era attivo; trace interna ed eventi esportati sono conservati.

[Implementazione e limiti verificati](CONTRATTI_SPECIALISTI_FLOWGRAPH.md). Ora `context` ha uno schema dedicato; gli specialisti partecipano al progetto teorico con consultazioni di sola lettura. GraphRAG espone contratti completi. Le specifiche selezionate si compilano in tre template con verifica campo per campo. Risorse mancanti e qualità non misurata restano esplicite. Il piano completo per tutti i domini rimane parziale.

## Studio completo dei parametri e piano degli specialisti — snapshot precedente

[Studio e piano per dominio](studi/capacita-specialisti-2026-11-09/README.md):
54 famiglie configurabili/input, 463 campi diretti e 908 percorsi annidati,
25 tipi di nodo e 106 operazioni API. Copertura verificata dei responsabili,
prompt proposti, tool pertinenti e condizioni di efficacia UI/backend.
Tutti i 16 ruoli attuali sono coperti; due competenze aggiuntive, modelli/runtime
ed esperimenti/valutazione, sono soltanto proposte. Nessuna modifica al counselor
o al supporto dei modelli locali, nessuna inferenza o benchmark nuovo.

## Rivalutazione reale del protocollo — 9 novembre 2026

- [Campagna Novera dev dopo le correzioni](valutazioni/rivalutazione-protocollo-2026-11-09/README.md):
  budget esplicito 0,30 USD; 58 tentativi API, 57 completati e un HTTP 429.
  Subtotale noto 0,020839782 USD; un costo sconosciuto, totale `null`.
- Proposta teorica approvata dal revisore ma alternativa con embedding locali
  incompatibile con OpenRouter. Semplice fermata dal provider; GraphRAG incompleto
  per KG non selezionato; memoria rifiutata per porta incompatibile e poi fermata
  a 1.997.101 token stimati su due milioni. Uso API riportato: 590.759 token.
- Otto rilievi di proposta/costruzione, anche di classi già note, e due problemi
  distinti di provider/valutazione. Due nuove fixture strutturali riprodotte offline.
  Nessuna pipeline costruita o qualità delle risposte confrontata; conversazioni,
  calcolo e astensione rimangono non rivalutati end-to-end.
- Contratti completi osservati in sei payload GraphRAG; nessun graph probe/pilot
  invocato. Un payload di verifica nel secondo round esclude i verdetti diretti.
  Tre messaggi distinti consegnati su sette pubblicati; consegna non è risoluzione.
- [Report degli agenti aggiornato](rapporti/interazioni-agenti-2026-11-08/report.md)
  nelle sezioni modificate e con la nuova rivalutazione. Copia storica conservata.
  Nessuna modifica al prodotto durante la raccolta, nessun holdout o MultiHop.

## Correzioni del protocollo — 9 novembre 2026

- [Primo intervento dopo l'audit](CORREZIONI_PROTOCOLLO_CONSULENTE.md): schemi tool
  GraphRAG completi, inbox ordinata per sequenza e filtrata per round/profilo,
  destinatari specialisti aggiunti durante le discussioni disponibili ed eventi
  con gli ID dei messaggi consegnati. Vietata l'esecuzione di tool nell'ultimo turno.
- Il verificatore non riceve più i verdetti diretti del critico o le proprie
  revisioni precedenti. I report e il candidato possono comunque riflettere
  correzioni già richieste: non è una cecità assoluta dell'intera catena.
- Ultima suite sul codice di prodotto: **419 test superati, uno escluso Windows,
  29,22 s**; Ruff e build TypeScript/Vite superati. Sette nuovi casi di regressione.
  Sono controlli locali con modelli simulati, non una rivalutazione della qualità LLM.
- Server avviato sullo stesso workspace `.cache/macos-advisor-audit`, porta 8000;
  pagina HTTP 200 e bundle aggiornato verificati. Nessuna inferenza o spesa nuova.
- Restano aperti risoluzione dei messaggi, richieste tardive del supervisore,
  allineamento generale dei report, profilo teorico compatto e affidabilità semantica
  delle revisioni. La successiva rivalutazione è documentata separatamente sopra.

## Verifica della copia Mac — 8 novembre 2026

- [Report delle interazioni del consulente](rapporti/interazioni-agenti-2026-11-08/report.md):
  16 ruoli, 19 varianti di prompt, 16 tool, contratti e passaggi reali archiviati.
  Audit offline con zero nuove inferenze e nessuna modifica al runtime. Dei 12
  messaggi pubblicati nelle quattro prove dev esaminate, due risultano nelle
  inbox dei destinatari; non misura il passaggio indiretto tramite report.
  Documentati anche troncamento degli schemi GraphRAG e limiti dell'indipendenza
  del verificatore. È lo snapshot precedente alle
  [correzioni successive](CORREZIONI_PROTOCOLLO_CONSULENTE.md); i dati storici restano invariati.

- Setup locale aggiunto: `scripts/bootstrap-macos.sh`, `scripts/build-ui.sh`, `scripts/start-ui.sh`. Python 3.12.16, Node 24.11.0; installazione con lockfile. `uv.lock` successivamente aggiornato per l'extra opzionale Langfuse, `package-lock.json` conservato.
- Verifica Mac precedente: **412 test superati, uno escluso perché specifico di Windows**, 49,67 s in cartella temporanea isolata. Include audit offline, riferimenti del revisore e diagnostica delle chiamate. Comandi e passaggi nel [registro Mac](SETUP_MACOS.md).
- TypeScript/Vite, helper del canvas e Ruff superati sul Mac. Restano gli avvisi di build React Flow e dimensione bundle.
- Browser reale: account di prova in workspace sintetico isolato, canvas con 16 documenti/24 chunk, ricerca BM25 di un quesito dev, trace e apertura della fonte versionata. Zero richieste API e nessun errore JavaScript osservato. Non è una valutazione della qualità generativa.
- Corretto `scripts/experiments/evaluate_advisor.py` senza `--live`: la prova di annullamento non richiede più credenziali; un provider che rifiuta ogni inferenza impedisce output simulati o richieste accidentali. Annotazioni e sei controlli offline verificati.
- Nuova chiave salvata dall'utente nell'account locale: autenticazione HTTP 200 e 139 chiamate reali completate. Campagna dev-only Novera/MultiHop entro il budget autorizzato di 1 USD; subtotale noto 0,03406806 USD, quattro vecchi tentativi 401 a costo sconosciuto, totale `null`. Holdout non eseguito. [Risultati e limiti](VALUTAZIONE_MACOS_DEV.md).
- Docker e [Langfuse locale](LANGFUSE_LOCALE.md) installati e attivi, trace reali ricevute e dettaglio di un errore verificato nel browser. Integrazione opzionale per consulente, ruoli, pipeline, nodi, OpenRouter e tool; segreti/reasoning oscurati.
- Template validati e schemi pertinenti forniti all'assemblatore; errori delle porte dettagliati. Politica opt-in `corpus_or_calculator` conserva il grounding documentale e ammette solo numeri verificati sull'ultimo risultato del tool. Audit conservato sul fallimento del worker. Ultime correzioni provate localmente, non rivalutate via LLM.
- Il blocco temporaneo della revisione automatica per limite di utilizzo Codex è rientrato: server UI avviato sulla porta 8000 con il nuovo codice. Pinning Docker per digest ancora da completare; compose usa tag.
- [Progetto teorico e Flowgraph](PROGETTO_TEORICO_FLOWGRAPH.md): nuova modalità `design`, iniziale nel consulente. Analista, progettista e revisore restituiscono JSON versionato e revisione separata, senza benchmark, preparazione o costruzione. Export persistente e controlli del backend. Nome Flowgraph applicato al workflow frontend, distinto da GraphRAG. Nuovo compilatore da JSON teorico al Flowgraph ancora da implementare dopo la valutazione del progetto.
- Chiavi, workspace e database privati del PC non trasferiti. Il laboratorio e la chiave Mac sono nuovi.
- Accesso GitHub via Git non autenticato: cronologia non recuperata. Nessun commit, checkout o pubblicazione; copia conservata.
- [Analisi del dataset e delle cause dei fallimenti](ANALISI_DATASET_CONSULENTE.md). Nuova campagna: pipeline semplice non valida, GraphRAG incompleto, memoria approvata ma non costruita per limite di query; calcolo 462 correttamente eseguito ma rifiutato dal validatore precedente. Compilatore vincolato e confronto controllato delle architetture da completare.

Le prove elencate sotto appartengono al lavoro precedente sul PC, salvo dove esplicitamente indicato.

Programma di [analisi e correzione degli errori del counselor](PIANO_CORREZIONE_CONSULENTE.md):
primo blocco offline eseguito e un pilota teorico reale autorizzato. [Risultati](ANALISI_ERRORI_CONSULENTE.md):
143 richieste storiche censite, 13 errori riproducibili, 12 controlli semantici
preparati ma non ancora valutati dal revisore. Pilota di tre chiamate, 0,00131814 USD;
JSON valido e revisore favorevole, ma verifica tecnica successiva richiede revisione.
Corretti input dell'analista, regole condivise, riferimenti del revisore e
diagnostica; correzioni dopo il pilota non rivalutate con una seconda proposta LLM.
Compilatore nuovo, stati delle capability e confronti delle architetture restano aperti.

| Fase / Area | Stato reale nel codice |
| --- | --- |
| M0 (Fondamenta & pilota) | Implementato: manifesti, corpus pilota FastAPI e 20 domande dev (revisione umana delle domande e benchmark ~100 domande restano attività aperte) |
| M1 (CLI & generazione) | Implementato: CLI, percorso generativo OpenRouter e controlli citazionali verificati (campagna generativa sistematica e revisione umana pilota aperte) |
| M2 (API, UI, ricerca, GraphRAG, job in-process) | Implementato: API FastAPI, frontend React/TypeScript, Flowgraph a 25 nodi query (+ 4 contratti ingestion), ricerca BM25/densa/ibrida, 10 strategie di chunking, GraphRAG, job asincroni in-process e ripresa interrotti; restano fuori scope worker esterno persistente ed editor visuale DAG ingestion |
| M3–M4 (Agenti singoli, tool & multi-agente) | Implementato: nodi `agent`, `react_agent`, `self_rag`, `reflection_agent`, `agent_loop`, `tools`, `mcp_tools`, `graph_agent` e Consulente LangGraph a 16 ruoli |
| M5 (Ricerca parametri & compilazione) | Implementato in parte: ricerca esaustiva su griglia `experiments.py` con split dev/test e compilatore deterministico Flowgraph; ottimizzatore iterativo autonomo e riallineamento automatico span dopo re-parsing restano aperti |

## Eseguito

- Ambiente isolato con Python 3.12.16 e dipendenze risolte in uv.lock.
- Acquisizione di 30 pagine FastAPI con snippet risolti e zero esclusioni.
- Baseline originale conservata: 272 chunk, dimensione massima 384 token E5 e overlap 48.
- Preparazione di 20 domande dev con citazioni univoche controllate, 17 rispondibili e 3 non rispondibili.
- Valutazione del solo retrieval: Evidence Recall@5 0,7941176471; complete evidence rate 0,7647058824.
- Ricerca CLI, esportazione/importazione grafi, apertura delle versioni delle fonti e report HTML/JSON.
- Verifica del comportamento senza provider: retrieval conservato, stato blocked_configuration, nessuna risposta simulata.
- Tutte le chiamate generative instradate attraverso OpenRouter, modello default `qwen/qwen3.7-flash`, controllo `reasoning.enabled`, costi e upstream persistiti se riportati.
- Frontend React/TypeScript collegato a FastAPI: domanda, risposta, fonti, chunk, metriche, trace, corpus, cronologia ed export.
- Tre modalità reali: BM25, coseno su embedding Qwen3 8B OpenRouter, ibrida RRF con candidati e costante configurabili.
- Indice semantico pilota: 272 vettori float32 normalizzati da 4096 dimensioni; 17 chiamate completate, 82.352 token, 0,00082352 USD riportati. Il primo tentativo è stato rifiutato per la diversa capitalizzazione dell'ID del modello; costo 0,00004593 USD conservato nel report di errore. La validazione ora gestisce la capitalizzazione.
- Prima run generativa dal browser `c7a79a021a344c309e622b9399a202e1`: 2003 token, 0,00006509 USD riportati da OpenRouter. Valutazione LLM esplicita: 0,00008307 USD. Sono prove singole, non risultati aggregati di qualità.
- Dieci strategie effettive: token, caratteri, frasi, paragrafi, ricorsivo, structure-aware, code-aware, semantico, parent–child e sentence window. Configurazione, anteprima, attivazione e ritorno alle versioni precedenti dal frontend; stesse funzioni nel grafo e nella CLI.
- Parent–child: ricerca su child di massimo 384 token e contesto parent di massimo 1.536, entrambi configurabili. Contesti condivisi deduplicati e fallback al child quando necessario per il budget. Intervalli cercati e inviati conservati nella trace; fonti delle run precedenti verificate dopo il cambio di indice.
- Preview semantica reale su `background-tasks.md`: 15 chunk, 19 unità per embedding, 2 richieste OpenRouter, 0,00001484 USD riportati; ripetizione da cache con zero nuove richieste. È una prova funzionale, senza valutazione aggregata della qualità della segmentazione.
- Metrica separata per le evidenze effettivamente presenti nel contesto del modello, dopo espansione e budget; Recall@5 continua a misurare i passaggi indicizzati recuperati.
- Canvas React Flow con porte tipizzate, inserimento e collegamento nodi, inspector, template, undo, layout, import/export, bozza locale e versioni SQLite.
- Pipeline componibili con duplicazione di tutti i nodi, frecce modificabili, risultato selezionabile, indici e chunking indipendenti. Agenti prompt/ReAct/Self-RAG/revisore, router A/B, strumenti locali e MCP HTTP con connessioni private dell'account. Guida: [AGENTI_COMPOSIZIONE.md](AGENTI_COMPOSIZIONE.md).
- Tool personalizzati POST JSON per funzioni Python e altri servizi: schema validato prima della chiamata, registro privato, token cifrati, selezione per nodo, prova manuale, modifica/eliminazione e budget/trace dell'agente. Libreria dei nodi divisa in sette categorie richiudibili con ricerca. Guida: [TOOL_PERSONALIZZATI.md](TOOL_PERSONALIZZATI.md).
- Flusso reale derivato dai trasferimenti del motore: artefatti per ogni freccia, propagazione dei rami inattivi, query e tool limitati alle connessioni, contesto del risultato selezionato, MMR senza ingresso domanda e vettori limitati alle evidenze collegate. Canvas e trace distinguono eseguito, saltato, escluso e non raggiunto. Guida: [FLUSSO_GRAFO.md](FLUSSO_GRAFO.md).
- Decision model Jev/Laya con API System One, router facile/difficile con porta modello, loop agente/revisore, trace e log in diretta con arresto cooperativo, catalogo MCP con OAuth e negoziazione del protocollo. Accesso alla memoria visibile nel workspace e politica della chat applicata anche agli agenti, con override per nodo. Guida: [DECISIONI_LOOP_MCP_TRACE.md](DECISIONI_LOOP_MCP_TRACE.md).
- Sezione Golden dataset nella barra laterale: caricamento JSON/CSV o creazione manuale, controllo di risposte e fonti, compatibilità con il corpus, copie versionate, esportazione e selezione persistente condivisa con gli esperimenti. Editor unico riutilizzato. Guida: [GOLDEN_DATASET.md](GOLDEN_DATASET.md).
- Consulente di progetto LangGraph disponibile nella barra laterale: analista e coordinatore separati, strumenti limitati per esperto, documenti e chunking prima delle analisi RAG parallele, memoria, messaggi, critica e verifica indipendente, revisioni limitate. Confronto opzionale sul golden dataset con split dev/test separati; costruttore deterministico di nuove bozze con preparazioni senza attivazione, salvataggio/rilettura e prova funzionale. Lavori privati con checkpoint SQLite, budget atomici, log, arresto e ripresa esplicita. Guida: [CONSULENTE.md](CONSULENTE.md).
- Valutazione del consulente su Novera sintetico: 16 documenti, 64 domande dev/test e due serie reali di tre scenari. Pipeline semplice costruita con recupero alla pari con la baseline; memoria corretta su 4/4 turni, ma casi di astensione/calcolo non risolti; proposta GraphRAG rifiutata perché non valida. Correzioni a contratti/feedback, impronta del catalogo fra processi e budget espliciti per prova. Dati e risultati negativi versionati; 257 richieste reali, 0,061733106 USD riportati. Rapporto: [VALUTAZIONE_CONSULENTE_SINTETICA.md](VALUTAZIONE_CONSULENTE_SINTETICA.md).
- Prova reale del consulente su due brevi documenti pubblici/sintetici: dieci richieste a `qwen/qwen3.7-flash`, 0,00255402 USD riportati; proposta verificata, costruzione/rilettura e prova funzionale superate. È una verifica di integrazione, senza punteggi aggregati di qualità.
- Ricerca esaustiva dei parametri con baseline, dataset privati JSON/CSV o editor, annotazioni sul testo canonico, separazione dev/test, classifica e applicazione alla bozza. Limiti condivisi di chiamate e token anche per agenti e giudici; storico, arresto e nuove versioni chunking senza attivazione. Pulsante Scheda tecnica con prompt, contratti, grafo, modelli, tool e limiti: download Markdown e stampa browser. Guida: [ESPERIMENTI_DATASET_EXPORT.md](ESPERIMENTI_DATASET_EXPORT.md).
- Nodi eseguibili multi-query, HyDE, reranking OpenRouter e MMR locale; impostazioni estese del retrieval anche nel Playground. Ordine reale dei postprocessori modificabile.
- Pipeline reale `ef8ff637cc124040a97945b0b5a4ef80`: 7 richieste, 0,00171255 USD riportati. Costi comprensivi di preparazione query, embedding, reranking e risposta; artefatti ispezionabili per nodo. Prova funzionale, senza punteggi aggregati di qualità.
- GraphRAG: quattro costruzioni (struttura, co-occorrenze, LLM libera/con schema), normalizzazione/alias, comunità Louvain/componenti/label propagation e sintesi estrattive/LLM configurabili. Snapshot vincolati all'indice, provenienza letterale, piano, avanzamento, interruzione cooperativa e cache. Nessun worker persistente o retry automatico.
- Ricerca GraphRAG locale, per comunità, combinata e per percorsi; seed lessicali/densi/ibridi; BFS/DFS/espansione pesata/Personalized PageRank; direzione, filtri e limiti espliciti. Fusione con retrieval sui chunk e integrazione nel canvas con multi-query/HyDE/MMR/reranking. Esploratore con fonti e tracce; embedding di nodi/comunità distinti dai chunk.
- Prova reale GraphRAG `350b7c6b2ed84ca1bfb678d79cd46cee`: un chunk di background-tasks, 7 nodi, 8 archi, 2 comunità. Estrazione e sintesi 0,00011146 USD; embedding del grafo 0,00000433 USD; query semantica e risposta italiana con citazione 0,000014926 USD. Totale 5 richieste e 0,000130716 USD riportati. Ricostruzione da cache con zero richieste. È una verifica funzionale, senza confronto aggregato della qualità.
- Verifica automatica baseline consolidata: **492 test raccolti** (`491 passed, 1 skipped` specifico Windows), TypeScript, helper del canvas e Ruff senza errori. Verificati anche dataset, split dev/test, ranking reale, budget condivisi, interruzione, esportazione senza credenziali e salvataggi concorrenti su Windows.
- Golden dataset verificato nel browser su desktop e mobile: importazione personale, fonti originali, esportazione, nuova versione immutabile e selezione condivisa persistente negli esperimenti. Ripetuta anche la QA degli esperimenti; zero errori JavaScript e nessuna chiamata a modelli a pagamento.
- Consulente verificato nel browser desktop e mobile: confronto golden, report/messaggi, esportazione, costruzione e riapertura della bozza, undo e persistenza dopo refresh; zero errori JavaScript e zero richieste a pagamento durante la QA. Sedici test dedicati coprono anche dipendenze RAG, riprese, budget, permessi, allegati Markdown, preparazioni e limiti sperimentali.
- QA browser su desktop e mobile, fonti, espansione chunk, trace, corpus e valutazione reale: superata senza errori JavaScript.
- QA aggiuntiva sulle dieci anteprime, creazione/attivazione di un indice parent–child, domanda sul nuovo indice, contesto citato, selezione della baseline e persistenza dopo refresh: superata. Baseline lasciata attiva, versione parent–child disponibile nel selettore. Script `scripts/check_chunking.py`, con `--semantic` per abilitare la preview tramite OpenRouter.

## Stato sintetico e limiti aperti

1. Fissare un budget per i confronti generativi sistematici; chiave e prima risposta reale sono verificate.
2. Completare le prove di astensione e analizzare gli errori sulle domande di sviluppo.
3. Definire il budget delle valutazioni generative e aggiungere il relativo report per domanda.
4. Rivedere manualmente il pilota prima di ampliare/congelare il benchmark (~100 domande).

La suite automatica corrente conta 492 test raccolti (`491 passed, 1 skipped` specifico Windows). I PDF sono verificati con fixture testuali sintetiche nei test; il corpus sperimentale attuale contiene Markdown. Worker esterno persistente multi-processo e canvas visuale DAG dedicato all'ingestion restano fuori implementazione. Agent Graph esegue una pianificazione vincolata a singola decisione, distinta dagli agenti iterativi e dal nodo incapsulato `agent_loop`.

## Verifiche ripetibili

I comandi dalla radice sono nel README. La suite richiede il tokenizer preparato da `raglab prepare`; non scarica modelli durante i test. Comprende parsing PDF/Markdown, Unicode e token, intervalli, filtri, budget del contesto, citazioni, grafi, artefatti, errori HTTP e un percorso CLI con processi separati. Gli stub generativi sono confinati ai test.

QA del canvas: desktop/mobile, salvataggio, import/export, filtri, MMR, pipeline OpenRouter completa, fonti e persistenza verificati senza errori JavaScript. Anche collegamento manuale delle porte, inversione MMR/reranking e drag dei nodi sono verificati. Dettagli in [GRAFI.md](GRAFI.md).

QA GraphRAG: desktop/mobile, versioni strutturali e co-occorrenze, quattro traversate, comunità, percorsi, citazioni esatte, export, canvas con MMR e prova OpenRouter superati senza errori JavaScript. Script `scripts/check_knowledge.py`; dettagli in [GRAPHRAG.md](GRAPHRAG.md).

Agent Graph: pianificazione OpenRouter della ricerca per domanda, catalogo strutturale limitato, opzioni e cap espliciti, porta piano tipizzata, filtri/versione protetti, rifiuto delle scelte non valide e fallback manuale opzionale. Due prove reali hanno scelto locale/BFS e comunità/BFS per 0,00026425 USD complessivi; canvas e mobile verificati. Non è ancora un agente iterativo che ripianifica dai risultati. Guida: [AGENT_GRAPH.md](AGENT_GRAPH.md).

Memoria conversazionale e Query Rewrite: chat persistenti isolate per indice, revisioni, otto strategie di contesto, riassunti progressivi con provenienza e cache, recupero BM25/denso/ibrido dei turni e riscrittura prima di multi-query/HyDE/Agent Graph. Domanda originale e query risolta distinte; storico usato per i riferimenti, fonti della risposta sempre documentali. Prova reale: cinque esecuzioni e otto chiamate per 0,00023431 USD, inclusi risposta citata, recupero denso e sintesi. Profili condivisi tra chat, memoria procedurale appresa e grafi temporali di ricordi restano estensioni. Guida [MEMORIA_REWRITE.md](MEMORIA_REWRITE.md).


## Configurazione utenti e PDF

Account e login nel frontend, workspace e runtime separati, chiavi OpenRouter cifrate o temporanee. Upload PDF/Markdown, piano senza inferenza, parsing locale/layout o multimodale/OpenRouter, sette rappresentazioni delle tabelle, intestazioni configurabili, sei strategie immagini, OCR off/auto/tutte le pagine. Modelli embedding selezionabili, immagini/testo/vettori con cache e spazi separati. Metadati e fonti distinguono letture e descrizioni del modello dal testo estratto. Prova reale con Gemini 2.5 Flash Lite e Gemini Embedding 2, desktop/mobile e logout. Guida [FRONTEND_UTENTI_PDF.md](FRONTEND_UTENTI_PDF.md).


Parità PDF/Markdown verificata: tutte e dieci le strategie con tokenizer E5, tabelle condivise e immagini Markdown allegate/incorporate, parametri PDF separati. Anteprima con gruppi parent, navigazione tra child e riferimento evidenziato. Corpus → Modifica parsing riusa gli originali senza upload. QA desktop/mobile sul corpus isolato: Markdown 15 parent/44 child, PDF 8 parent/20 child, zero chiamate AI e zero errori JavaScript. Sono conteggi delle fixture di verifica, non del corpus utente. Script `scripts/check_format_parity.py`.


Predefiniti di parsing per account: pannello disponibile senza file selezionato, salvataggio di parser/OCR/tabelle/immagini/output e budget. Nuovi upload con snapshot dei default, override indipendenti e pulsante per applicare i default a un’importazione esistente. Verificati isolamento, persistenza dopo riavvio, conservazione delle credenziali e percorso browser desktop/mobile senza inferenza. Script `scripts/check_parsing_defaults.py`.
