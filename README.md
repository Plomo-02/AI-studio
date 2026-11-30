# AI Studio

Laboratorio per costruire ed esaminare pipeline RAG e sistemi agentici. Il progetto nasce per imparare AI engineering e confrontare configurazioni con esperimenti riproducibili.

**Stato al 30 novembre 2026:** CLI, API FastAPI e frontend React funzionanti. Editor visuale Flowgraph con 25 tipi di nodo query (multi-query, HyDE, retrieval, reranking, MMR, agenti prompt/ReAct/Self-RAG/revisore/loop agentico, router e decision model Jev/Laya, strumenti locali e MCP HTTP, GraphRAG e Agent Graph) e 4 tipi di nodo ingestion (esecuzione pipeline ingestion via wizard/API dedicata); nodi duplicabili e più versioni di indice nella stessa pipeline. Dieci chunking selezionabili e versionati; BM25, ricerca densa, ibrida RRF e GraphRAG configurabile con Agent Graph. Consulente LangGraph con esperti per dominio, confronto delle proposte e costruzione deterministica di nuove bozze. Tutti i modelli passano da OpenRouter (più Laya locale opzionale). Worker esterno persistente ed editor visuale DAG ingestion restano da implementare.

Il workflow visuale eseguibile si chiama **Flowgraph**; **GraphRAG** indica il
recupero su un grafo di conoscenza. Il consulente può ora produrre prima un
[progetto teorico JSON separato](documentazione/PROGETTO_TEORICO_FLOWGRAPH.md),
con revisione ed export, fermandosi prima della conversione nel Flowgraph.

Primo [audit degli errori e pilota teorico reale](documentazione/ANALISI_ERRORI_CONSULENTE.md):
JSON valido, ma contraddizioni nel contenuto approvate dal revisore. Correzioni
locali e risultati sperimentali rimangono distinti.

[Studio completo dei parametri e piano degli specialisti](documentazione/studi/capacita-specialisti-2026-11-09/README.md):
catalogo dei contratti configurabili, copertura UI/API, prompt e tool proposti
per ogni dominio. Studio del 9 novembre, senza nuove implementazioni o inferenze.

## Frontend locale

### macOS

Con `uv` disponibile, dalla radice del progetto:

```bash
bash scripts/bootstrap-macos.sh
bash scripts/build-ui.sh
.venv/bin/python -m raglab prepare --corpus .cache/macos-fastapi-pilot
bash scripts/start-ui.sh
```

Il bootstrap installa Python 3.12.16 e Node 24.11.0 soltanto nel progetto; usa `uv.lock`
con `--locked` e verifica il checksum dell'archivio Node ufficiale. La build usa
`npm ci` e `frontend/package-lock.json`. `prepare` scarica il tokenizer e il corpus
pubblico a revisioni fissate, senza inferenza. Il server resta nel terminale e si
arresta con Ctrl+C. Per cambiare workspace: `RAG_WORKSPACE=percorso bash scripts/start-ui.sh`.

La copia Mac non comprende chiavi o dati privati del PC. BM25 funziona senza
OpenRouter; generazione, embedding e consulente richiedono configurazione nell'account.
Comandi e verifiche dell'8 novembre: [setup Mac](documentazione/SETUP_MACOS.md).

Trace opzionali con [Langfuse locale e Docker](documentazione/LANGFUSE_LOCALE.md).
Prove reali solo dev, confronti con le baseline e log dei fallimenti:
[Novera e MultiHop-RAG sul Mac](documentazione/VALUTAZIONE_MACOS_DEV.md).

### Windows

Da cmd, nella cartella del progetto:

```cmd
scripts\start-ui.cmd
```

Aprire [http://127.0.0.1:8000](http://127.0.0.1:8000). Il comando apre il browser e mantiene il server in background anche dopo la chiusura della finestra. I log sono in `.cache/ui-server/`. L'interfaccia permette di inserire domande, scegliere metodo e parametri di ricerca, leggere la risposta, espandere i chunk, aprire il documento sulla versione corretta e rivedere run precedenti.

Tre modalità: **Lessicale BM25**, **Semantica densa**, **Ibrida RRF**. Le ultime due usano `qwen/qwen3-embedding-8b` tramite OpenRouter, con vettori normalizzati di 4096 dimensioni e ricerca esatta NumPy. Per un corpus nuovo, il pulsante **Prepara embedding** mostra prima il budget e salva i vettori in cache. Il corpus pilota è già preparato. BM25 lavora meglio con parole inglesi sul corpus inglese; embedding e ibrida permettono anche ricerche multilingue. La generazione richiede comunque una risposta in italiano.

Le schede **Metriche** e **Trace** mostrano tempi, token, costi e passaggi. Recall, Precision, MRR e nDCG richiedono una delle domande annotate; sulle domande libere rimangono assenti. Il pulsante **Valuta qualità · 1 chiamata** aggiunge una valutazione OpenRouter di faithfulness e pertinenza; la correttezza richiede una risposta di riferimento. Sono stime LLM su rubrica 0/0,5/1, distinte dalle metriche deterministiche e con costo separato. Una valutazione già salvata viene riaperta senza un'altra chiamata.

Per compilare il frontend da sorgente (Node 24 LTS, oppure Node 22.12+):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build-ui.ps1
```

La build richiede Node, l'avvio del server compilato richiede soltanto l'ambiente Python. Nel setup corrente è presente Node 24 isolato in `.tools`; il file `frontend/package-lock.json` blocca le dipendenze. Per sviluppo: `npm run dev` dalla cartella `frontend`, con API sulla porta 8000. Il server locale serializza i lavori costosi. Il consulente conserva lavori e checkpoint su disco, con ripresa esplicita; non è presente un worker esterno che riavvia automaticamente i lavori.

## Account e documenti personali

Al primo accesso crea un account. Se vuoi ritrovare il laboratorio già presente, seleziona **Associa laboratorio esistente** nel form del primo account. Apri **Configurazione** per impostare chiave e modelli, salvare i **Predefiniti di parsing**, caricare PDF/Markdown, scegliere parser e chunking e creare l’indice. I nuovi caricamenti ereditano i predefiniti del tuo account; ogni importazione può avere un override. La chiave .env esistente può essere importata esplicitamente dal proprietario; non viene ereditata dagli altri utenti. [Guida completa](documentazione/FRONTEND_UTENTI_PDF.md).

## Pipeline a grafi

La scheda **Grafi** permette di inserire nodi, collegare le porte e impostare i parametri di ogni passaggio. Il nodo Retrieval espone metodo, top-k, candidati, costante RRF, soglia, limite per documento e filtri. Multi-query e HyDE preparano la ricerca; MMR e reranking lavorano sui candidati, con ordine modificabile. Ogni run conserva il grafo esatto e permette di leggere input, output, tempi, consumi e costi dei nodi. Sono disponibili template, bozza automatica, versioni salvate e import/export JSON.

**Esegui grafo** avvia il percorso configurato. Il piano mostra il massimo di chiamate e i requisiti dell'indice denso. Disattivare la risposta finale lascia attivi gli altri nodi AI del grafo. Impostazioni, regole di ordinamento e verifiche sono nella [guida ai grafi](documentazione/GRAFI.md).

[Contratti specialisti e compilazione Flowgraph](documentazione/CONTRATTI_SPECIALISTI_FLOWGRAPH.md): consultazione tecnica in modalità teorica, schemi GraphRAG completi, migrazione del nodo contesto e compilazione verificata dei tre template iniziali.

## Consulente di progetto

Aprire **Consulente** nella barra laterale, descrivere obiettivo e vincoli e scegliere se migliorare il grafo, crearne uno oppure ricevere un'analisi. Analista e coordinatore sono separati; gli esperti dispongono soltanto degli strumenti del proprio dominio. GraphRAG e ricerca lessicale/vettoriale ricevono lo stesso profilo dei documenti e il report chunking. Sono disponibili anche specialisti per memoria, query, contesto, architetture, prompt e tool.

Report, messaggi, critica e verifica indipendente accompagnano le anteprime. Il golden dataset opzionale permette confronti sulle domande dev e una verifica test separata. **Crea bozza nel grafo** compila la proposta con codice deterministico, salva e ricontrolla il grafo; **Apri nel canvas** permette di usarlo conservando la possibilità di annullare. Le risorse sperimentali non cambiano l'indice attivo. Lavori, budget, log e checkpoint sono privati dell'account e scaricabili. [Guida, limiti e verifiche](documentazione/CONSULENTE.md).

È disponibile un [dataset sintetico riproducibile](data/synthetic-advisor-v1/README.md) con 16 documenti e 64 domande. La [valutazione end to end del 7 novembre](documentazione/VALUTAZIONE_CONSULENTE_SINTETICA.md) conserva anche gli esiti negativi: pipeline semplice funzionante, memoria verificata su due sessioni, limiti su astensione/calcolo e proposta GraphRAG non valida. La suite automatica (492 test raccolti, di cui 1 skipped specifico per piattaforma) verifica il codice; la qualità delle proposte viene misurata e discussa separatamente nel rapporto.

## GraphRAG

La scheda **GraphRAG** crea un grafo da uno o più documenti: struttura, co-occorrenze, estrazione LLM libera o con schema. Configura normalizzazione, comunità, sintesi e budget, poi esplora nodi, archi e citazioni. Cerca con seed lessicali/densi/ibridi e scegli BFS, DFS, espansione pesata, Personalized PageRank o percorsi tra estremi. Sono disponibili ricerca locale, per comunità e combinata, filtri e fusione con retrieval sui chunk.

**Usa nel canvas** collega GraphRAG alla pipeline con multi-query, HyDE, MMR e reranking. Gli embedding del grafo si preparano esplicitamente, separati da quelli dei chunk. La costruzione mostra piano, avanzamento, costi e interruzione; le versioni sono immutabili e compatibili con il chunking di partenza. Le risposte mantengono le citazioni dei passaggi originali. Impostazioni, formule e limiti nella [guida GraphRAG](documentazione/GRAPHRAG.md).

**Agent Graph** sceglie ricerca e traversata per ogni domanda usando la struttura campionata del grafo e una politica configurabile. Si attiva nella scheda GraphRAG oppure dal canvas; decisione, motivazione e parametri effettivi sono registrati nella run. Una richiesta OpenRouter di pianificazione, senza retry automatici; filtri e versione restano fissati dall’utente. Opzioni e limiti nella [guida Agent Graph](documentazione/AGENT_GRAPH.md).

## Conversazioni, memoria e Query Rewrite

Il pannello **Conversazione** crea e riapre chat separate per indice. **Memoria** configura buffer, finestre a turni/token, sintesi progressive, sintesi + finestra e recupero lessicale/denso/ibrido dei turni passati, con limiti di contesto e chiamate. La cronologia è persistita in SQLite, separata dalla memoria selezionata per il modello.

Nel Playground e in GraphRAG è disponibile **Rewrite con memoria**; nel canvas il nodo **Query Rewrite** precede multi-query, HyDE e Agent Graph. Mantiene la domanda originale e rende autonomi i riferimenti della domanda di seguito. Ambiguità, fallback, query risolta e ricordi usati sono visibili. Il primo turno contestuale salta il rewrite; la modalità Sempre permette riscrittura anche senza chat. Tutta l’inferenza usa OpenRouter. Impostazioni, architetture e limiti nella [guida Memoria e Rewrite](documentazione/MEMORIA_REWRITE.md).

## Scegliere il chunking

Nel canvas il nodo **Indice → Modifica chunking** prepara una versione per il solo nodo scelto. Duplicando Indice e Retrieval puoi cercare con chunking, filtri e top-k differenti nella stessa pipeline. Gli agenti collegano prompt, strumenti e server MCP; frecce e nodi sono modificabili. Guida: [Agenti e pipeline componibili](documentazione/AGENTI_COMPOSIZIONE.md).

La libreria dei nodi è organizzata in categorie con ricerca. **Strumenti locali → Nuovo tool** registra funzioni personalizzate tramite endpoint POST JSON e le rende selezionabili nella lista offerta agli agenti. Sono inclusi un servizio Python di esempio, schema dei parametri, prova dell'endpoint e credenziali private. Guida: [Tool personalizzati](documentazione/TOOL_PERSONALIZZATI.md).

Il canvas mostra il **flusso reale della run**: frecce attraversate, rami inattivi, nodi esclusi o non raggiunti e dati ricevuti da ogni collegamento. Le query, gli indici e gli strumenti seguono le porte collegate. Guida: [Dal canvas all'esecuzione reale](documentazione/FLUSSO_GRAFO.md).

Tutte le dieci strategie sono disponibili per PDF e Markdown. L’anteprima parent–child raggruppa i child sotto il parent e ne evidenzia il testo nel contesto. Per modificare OCR, tabelle o immagini di una fonte esistente usare **Corpus → Modifica parsing**.

Dal menu **Chunking**, scegliere una strategia e i parametri, selezionare un documento e premere **Genera anteprima**. Il pannello mostra testo, token e intervalli dei chunk; parent–child e sentence window mostrano anche il contesto espanso. **Crea e attiva versione** ricrea i chunk sull'intero corpus senza modificare le fonti. **Versioni salvate** permette di tornare a un altro indice, mantenendo utilizzabili le run precedenti e le loro citazioni.

| Strategia | Confini e comportamento |
| --- | --- |
| Token | Finestre a token, default 384 con overlap 48; baseline originale conservata |
| Caratteri | Finestre Unicode, default 1.200 caratteri, con limite aggiuntivo a token |
| Frasi | Raggruppa frasi intere entro il budget |
| Paragrafi | Raggruppa paragrafi delimitati da righe vuote |
| Ricorsivo | Paragrafi → righe → frasi → parole → token |
| Structure-aware | Sezioni Markdown e blocchi di prosa, liste, tabelle e codice |
| Code-aware | Blocchi Markdown e confini tra funzioni/classi Python tramite AST, senza eseguire codice |
| Semantico | Embedding di gruppi di frasi e tagli alla discontinuità di significato |
| Parent–child | Cerca child di massimo 384 token e passa al modello parent di massimo 1.536 token |
| Sentence window | Cerca ogni frase e passa al modello anche le vicine, default una per lato |

Sono limiti massimi, contati con il tokenizer E5 congelato. Unità brevi restano brevi. Le strategie a unità preferiscono overlap di unità intere entro il valore richiesto; unità troppo lunghe hanno un fallback a token. Solo la finestra a token garantisce l'overlap esatto. Semantico e sentence window non aggiungono overlap ai passaggi indicizzati. La separazione in frasi è euristica, con possibili ambiguità per abbreviazioni e codice. Structure-aware usa la struttura canonica disponibile. La CLI di base estrae il testo dei PDF; il caricamento dal frontend permette prima analisi del layout, ricostruzione delle tabelle, descrizioni delle immagini e OCR configurabile.

Il chunking semantico usa **Qwen3 Embedding 8B via OpenRouter**, con vettori normalizzati. Frasi brevi vengono raggruppate prima dell'embedding, default minimo 64 token. Distanza adiacente `1 − coseno`: un valore almeno 0,25 introduce un confine; il limite massimo del chunk può forzare altri tagli. Soglia, minimo e buffer di gruppi vicini sono configurabili. Il piano gratuito mostra chiamate, cache e stima conservativa dei costi per anteprima e corpus. I pulsanti indicano quando usano OpenRouter; il backend verifica il budget prima della prima chiamata, senza retry automatici. Report di costo, errori e confini sono conservati in `workspace/chunking-preparations/`; la versione dell'indice conserva i riferimenti ai vettori che hanno determinato i confini.

In parent–child ogni child salva l'intervallo originale e un riferimento all'intervallo del parent. La ricerca confronta i child; il compositore del contesto legge i parent dal documento canonico e deduplica quelli condivisi. Sentence window espande l'intervallo alle frasi vicine. Se il contesto ampliato non rientra nel budget della query, viene usato il passaggio piccolo e la scelta è registrata. Le citazioni indicano il testo effettivamente inviato al modello. Recall@5 misura i passaggi cercati; **Evidenze nel contesto del modello** misura la copertura dopo espansione e budget, con la stessa soglia dell'80% sulle domande annotate.

Cambiare chunking crea una versione anche per la ricerca densa. Gli embedding dei nuovi chunk si preparano esplicitamente nel Playground con **Prepara embedding**; non vengono confusi con quelli usati per scegliere i confini semantici. Testi identici possono riusare la cache.

Da CLI, per esempio:

```cmd
.venv\Scripts\python.exe -m raglab ingest data\fastapi-pilot --chunking parent_child --chunk-tokens 384 --parent-tokens 1536 --overlap 48
```

Possibili estensioni successive: contextual chunking con un LLM e segmentazione dedicata di FAQ. Il frontend dispone già di parsing PDF per layout, tabelle, immagini e OCR prima del chunking. Late chunking richiederebbe un endpoint che esponga rappresentazioni a livello di token; non è implementato dall'attuale API embedding.

## Avvio su Windows

Dalla radice del progetto, con Python disponibile:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bootstrap.ps1
.\.venv\Scripts\python.exe -m raglab prepare
.\.venv\Scripts\python.exe -m raglab ingest data\fastapi-pilot
.\.venv\Scripts\python.exe -m raglab search "How do I raise HTTPException?"
```

Il bootstrap usa uv 0.13.6, Python 3.12 e `uv.lock`. Installa l'ambiente in `.venv`, con runtime, cache e temporanei nel progetto. `prepare` scarica il tokenizer E5 e il corpus alle revisioni fissate; dopo la preparazione, ricerca e valutazione funzionano offline. Il tokenizer pesa circa 17 MB; non vengono scaricati i pesi del modello di embedding.

Il comando `search` restituisce i percorsi di un report HTML e della trace JSON. Aprire il report HTML nel browser: ogni fonte collega l'estratto evidenziato e il file della versione usata. Una fonte si può leggere anche da CLI:

```powershell
.\.venv\Scripts\python.exe -m raglab source ID_DELLA_RUN S1
```

Per una propria raccolta:

```powershell
.\.venv\Scripts\python.exe -m raglab --workspace workspace-personale ingest "C:\percorso\documenti"
.\.venv\Scripts\python.exe -m raglab --workspace workspace-personale search "La tua domanda"
```

Con il parser CLI di base sono accettati `.md` UTF-8 e `.pdf` con testo estraibile, massimo 20 MiB per file. I PDF cifrati e quelli interamente privi di testo sono rifiutati. In un PDF misto, pagine prive di testo non producono chunk; il parser CLI di base non usa OCR. Il frontend permette invece il parsing avanzato descritto sotto. Per il filtro per file usare `--filter name=guida.md`; nel corpus pilota il nome include `documents/`.

Dal frontend **Configurazione** si gestiscono account, chiave OpenRouter cifrata, modelli generativi/vision/embedding e upload PDF/Markdown con immagini allegate. Piano e parsing sono espliciti, con tabelle configurabili, descrizione delle immagini attiva di default, OCR e parser OpenRouter. Anteprima, provenienza e chunking precedono l'indicizzazione. I dati e le credenziali sono separati per account. Guida completa: [Configurazione personale e PDF](documentazione/FRONTEND_UTENTI_PDF.md).

## OpenRouter

Tutte le chiamate ai modelli passano da OpenRouter: generazione, embedding, valutazione, pianificazione Agent Graph e agenti iterativi. Parsing, BM25, conteggio dei token e similarità vettoriale restano locali e non effettuano inferenza. Gli strumenti MCP contattano separatamente il server configurato dall'utente. Endpoint dei modelli: `/api/v1/chat/completions` e `/api/v1/embeddings` sul dominio OpenRouter.

Da **cmd**, nella cartella del progetto:

```cmd
if not exist .env copy .env.example .env
notepad .env
```

Configurazione minima del file:

```dotenv
OPENROUTER_API_KEY=LA_TUA_CHIAVE_OPENROUTER
RAG_LLM_MODEL=qwen/qwen3.7-flash
RAG_LLM_REASONING_ENABLED=false
```

Il modello indicato è il default scelto per la prima prova. Non vengono effettuate richieste senza chiave. Per usare soltanto la finestra cmd corrente:

```cmd
set "OPENROUTER_API_KEY=LA_TUA_CHIAVE_OPENROUTER"
set "RAG_LLM_MODEL=qwen/qwen3.7-flash"
set "RAG_LLM_REASONING_ENABLED=false"
.venv\Scripts\python.exe -m raglab doctor
.venv\Scripts\python.exe -m raglab ask "When are FastAPI background tasks run?"
```

Le variabili della shell prevalgono sul `.env`; `doctor` controlla la configurazione senza chiamare le API e senza mostrare la chiave. Il file `.env` è escluso da Git. La vecchia variabile `RAG_LLM_API_KEY` rimane un alias: `OPENROUTER_API_KEY` ha precedenza. Il precedente `RAG_LLM_BASE_URL`, se presente, deve indicare OpenRouter. Rimuovere `RAG_LLM_ENABLE_THINKING`: ora si usa `RAG_LLM_REASONING_ENABLED`.

`RAG_LLM_REASONING_ENABLED=false` invia `reasoning: {"enabled": false}`; `true` richiede il ragionamento; `default` o vuoto omette il parametro. La possibilità di disattivarlo dipende dal modello scelto. Non viene inviato il parametro proprietario `enable_thinking`. La richiesta usa JSON mode; la validazione locale delle citazioni rimane obbligatoria. [Reasoning OpenRouter](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens).

La richiesta imposta `provider.require_parameters=true` e `provider.allow_fallbacks=false`: i parametri richiesti non devono essere scartati e non si richiedono fallback verso altri upstream. Con `RAG_LLM_PROVIDERS` si possono indicare gli slug OpenRouter ammessi, separati da virgola; senza elenco, OpenRouter seleziona l'upstream. Il provider effettivo viene registrato quando riportato nella risposta. Tutti questi instradamenti avvengono attraverso OpenRouter. [Routing OpenRouter](https://openrouter.ai/docs/guides/routing/provider-selection).

Il contesto è limitato con il tokenizer E5; il controllo del budget generativo usa una stima conservativa basata sui byte UTF-8 e il limite di output, **non il tokenizer del generatore**. I consumi effettivi sono quelli restituiti da OpenRouter. Il report conserva `usage.cost` in USD come costo riportato, anche quando l'output viene rifiutato; valori mancanti rimangono `null`. Questo controllo operativo non costituisce un tetto monetario garantito: il limite economico va impostato anche sulla chiave OpenRouter. [Risposta Chat Completions](https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion).

Per gli embedding il modello iniziale è Qwen3 Embedding 8B, instradato attraverso OpenRouter all'upstream `deepinfra/us`, senza fallback. La cache dipende da testo, tipo di input, modello, provider, revisione della politica e normalizzazione. I documenti sono inviati senza prefisso; la domanda usa l'istruzione di retrieval prevista da Qwen. Ogni input e batch è controllato con una stima conservativa basata sui byte, senza troncamento implicito. L'indicizzazione è limitata a 50 richieste, 500.000 token stimati e 300 secondi; una cache parziale viene conservata in caso di errore.

```cmd
.venv\Scripts\python.exe -m raglab embed --plan
.venv\Scripts\python.exe -m raglab embed
.venv\Scripts\python.exe -m raglab search "Come dichiaro un parametro facoltativo?" --mode dense
.venv\Scripts\python.exe -m raglab ask "Come dichiaro un parametro facoltativo?" --mode hybrid --candidate-k 20 --rrf-k 60
```

RRF somma `1 / (rrf_k + rank)` per ogni classifica in cui compare il chunk. Si fondono al massimo `candidate_k` candidati per metodo e poi si tengono i primi `top_k`. Si conservano score e posizioni dei due metodi. BM25 ha score non limitati; il coseno è nell'intervallo [-1,1]; RRF ha una scala propria. Nessuno di questi valori è una probabilità di correttezza.

Senza configurazione, `ask` salva retrieval e trace con stato `blocked_configuration` e termina con codice 2. Con contesto vuoto produce un'astensione esplicita senza richiesta HTTP. Con evidenze disponibili, l'astensione semantica è affidata al modello e deve ancora essere valutata. Il controllo delle citazioni verifica riferimenti reali, non garantisce che ogni affermazione sia supportata.

## Baseline e verifiche

```powershell
.\.venv\Scripts\python.exe scripts\build_questions.py
.\.venv\Scripts\python.exe -m raglab evaluate
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check src tests scripts
```

Il pilota comprende 30 pagine FastAPI in inglese, con snippet risolti dallo stesso commit, licenza e manifesto degli hash. Le 20 domande sono tutte di sviluppo: 17 rispondibili e 3 non rispondibili. Le evidenze sono state controllate dall'assistente tramite corrispondenza dei passaggi; manca ancora la revisione umana. Non è il benchmark finale da circa 100 domande e non esiste ancora uno split di test congelato.

Risultato della baseline BM25: Evidence Recall@5 **0,7941** e complete evidence rate **0,7647** sulle 17 domande rispondibili. Sono misure del solo retrieval. Le domande senza evidenze attese non entrano nel denominatore; non viene attribuito alcun punteggio di generazione o astensione a queste esecuzioni. Il report completo è in [documentazione/risultati](documentazione/risultati/README.md).

## Grafi e struttura

```powershell
.\.venv\Scripts\python.exe -m raglab graph export examples\graphs
.\.venv\Scripts\python.exe -m raglab graph validate examples\graphs\query.json
.\.venv\Scripts\python.exe -m raglab search "HTTPException" --graph examples\graphs\query.json
```

I grafi Flowgraph usano porte tipizzate e vengono eseguiti dal motore DAG (con 25 tipi di nodo query componibili, incluso il nodo incapsulato a cicli limitati `agent_loop`, oltre ai 4 contratti ingestion). `--graph` è la configurazione effettiva: i suoi parametri prevalgono sui flag CLI corrispondenti. Il layout non entra nell'hash semantico. I report salvano snapshot dei grafi; modifiche successive non cambiano le run precedenti. L'editor visuale resta dedicato al Flowgraph query (senza cicli arbitrari esterni tra nodi diversi o codice arbitrario).

| Percorso | Contenuto |
| --- | --- |
| `src/raglab/` | Contratti, parsing, chunking, retrieval, motore, storage, generazione e CLI |
| `frontend/` | Frontend React/TypeScript/Vite e lockfile npm |
| `tests/` | Test unitari e percorso CLI con documenti reali |
| `data/fastapi-pilot/` | Corpus, attribuzione, manifesti e annotazioni di sviluppo |
| `examples/graphs/` | Configurazioni eseguibili di preparazione e query |
| `workspace/` | SQLite, artefatti identificati da hash, indici, trace e report locali |
| `documentazione/` | Visione, piano, decisioni e stato verificato |

Gli indici sono snapshot immutabili riutilizzabili tra domande; un nuovo chunking produce un nuovo indice. L'archivio deduplica gli artefatti per contenuto. La cache degli embedding evita nuove chiamate per testi identici con la stessa configurazione; non vengono riutilizzate risposte generative come nuove esecuzioni. L'esecuzione streaming Flowgraph, gli esperimenti, i build GraphRAG e il consulente girano come job in-process asincroni con recupero delle run interrotte al riavvio; restano fuori scope un worker esterno persistente multi-processo e una cache generale dei nodi intermedi.

Documentazione: [stato di sviluppo](documentazione/STATO.md), [decisioni tecniche](documentazione/DECISIONI.md), [decisioni sull'agente suggeritore](documentazione/DECISIONI_AGENTE_SUGGERITORE.md), [brief](documentazione/README.md), [analisi](documentazione/ANALISI.md), [visione iniziale](documentazione/PROJECT.md).
