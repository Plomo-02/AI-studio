# RAG & Agent Lab — analisi e piano di sviluppo

Piano del 28 ottobre 2026. Aggiornamento al 29 ottobre: primo incremento CLI e baseline di retrieval disponibili; [STATO.md](STATO.md) descrive ciò che è stato implementato e verificato. Il piano seguente rimane il riferimento per il sistema completo.

Questa analisi approfondisce la specifica iniziale in `PROJECT.md`. Il `README.md` è il brief autonomo da usare come prompt di sviluppo. Le scelte qui indicate sono decisioni progettuali proposte, non prestazioni già misurate.

Aggiornamento vincolante del 29 ottobre: l'utente ha scelto OpenRouter per tutte le chiamate ai modelli, inclusi embedding e agenti. Il generatore corrente usa `qwen/qwen3.7-flash`; l'indice vettoriale usa `qwen/qwen3-embedding-8b` tramite OpenRouter. Frontend, API, ricerca lessicale/densa/ibrida e primi percorsi reali sono verificati. Le proposte sotto relative a generatori o embedding locali sono superate; il tokenizer E5 resta il riferimento del chunking della baseline e non esegue inferenza. Dettagli in [DECISIONI.md](DECISIONI.md) e [STATO.md](STATO.md).

## 1. Decisione principale

Realizzare un laboratorio visuale nel quale si possano costruire, eseguire e confrontare sia pipeline RAG sia sistemi agentici. Il valore del progetto sarà mostrare come una modifica cambia le evidenze recuperate, le risposte, il costo e la latenza.

Il lavoro procede attraverso una prima versione completa del RAG, poi una versione con editor e singolo agente, infine gli esperimenti multiagente e di ottimizzazione automatica. Ogni fase deve lasciare un sistema eseguibile e un risultato verificabile.

Il frontend rende visibile un motore reale: il grafo salvato ed esportato è la configurazione eseguita dal backend. Gli agenti che rispondono alle domande sono distinti dall'ottimizzatore che modifica i workflow.

### Competenze da sviluppare

| Area | Lavoro concreto |
| --- | --- |
| Rappresentazione dei documenti | Parsing, gerarchie, chunk e riferimenti alla fonte |
| Information retrieval | BM25, embedding, ricerca esatta, fusione dei ranking e reranking |
| Sistemi agentici | Stato, strumenti, routing, collaborazione e terminazione |
| Ingegneria software | Contratti tipizzati, persistenza, job, eventi e gestione degli errori |
| Frontend | Editor di grafi, configurazione dei nodi e ispezione degli intermedi |
| Valutazione | Benchmark, ablation, separazione sviluppo/test e analisi dei costi |

La prima versione usa modelli preaddestrati. Un successivo reranker o classificatore di routing addestrato sul dominio può aggiungere esperienza di training; non è una dipendenza del primo risultato.

## 2. Prodotto e perimetro

L'utente deve poter caricare una raccolta di documenti, scegliere o costruire una pipeline, fare domande, vedere le fonti, modificare una scelta e confrontare due esecuzioni.

### Viste principali

| Vista | Comportamento previsto |
| --- | --- |
| Documenti | Upload, stato di parsing, testo estratto, sezioni, pagine e versioni |
| RAG | Grafi di preparazione e risposta, configurazione dei nodi, ricerca e citazioni |
| Agenti | Ruoli, strumenti, routing, stato e limiti delle esecuzioni |
| Esperimenti | Domande, configurazioni confrontate, metriche, tempi, costi e singoli errori |

Le viste RAG e Agenti condividono lo stesso componente canvas, con registri di nodi diversi. Selezionare un nodo apre il pannello di configurazione e i relativi artefatti. Le posizioni grafiche restano separate dalla semantica del workflow.

### Prima versione completa del RAG

- Markdown e PDF con testo estraibile; file non supportati o senza testo producono un esito esplicito.
- Un corpus coerente, manifesto delle fonti e un primo set di domande revisionate.
- Chunking a token, baseline BM25, risposte con citazioni tramite almeno un generatore reale configurato.
- Configurazioni salvabili, esecuzione da CLI, trace e report JSON/CSV.
- Misure separate di retrieval e risposta.

### Prima versione completa del laboratorio

Aggiungere editor RAG eseguibile, retrieval vettoriale e ibrido, confronto delle versioni, un agente che usa il retrieval e un editor agentico minimo. Il multiagente e l'ottimizzatore sono i traguardi successivi, con baseline già disponibili per valutarli.

OCR, GraphRAG, formati Office, scraping generale, memoria fra conversazioni, collaborazione in tempo reale e gestione di più organizzazioni restano estensioni. Il primo prodotto è utilizzabile localmente da una persona.

## 3. Stack raccomandato e motivazioni

| Componente | Scelta iniziale | Motivo |
| --- | --- | --- |
| Frontend | React, TypeScript, Vite | Applicazione interattiva con build locale semplice |
| Editor | React Flow, pacchetto `@xyflow/react` | Nodi, collegamenti e personalizzazione già disponibili |
| API e contratti | Python 3.12, FastAPI, Pydantic | Dominio AI in Python e schemi validati |
| Metadati | SQLite, con accesso concentrato in repository dedicati | Esecuzione locale senza servizio database separato |
| Artefatti | File locali immutabili identificati da hash | Trasparenza, esportabilità e cache |
| Retrieval lessicale | BM25 con tokenizzazione documentata | Baseline economica e leggibile |
| Retrieval vettoriale | Sentence Transformers e ricerca esatta NumPy | Evita un database vettoriale prima che la scala lo richieda |
| Embedding | Candidato iniziale `intfloat/multilingual-e5-small` | Domande anche italiane su documentazione inglese |
| Generazione | Interfaccia sostituibile e un adattatore reale iniziale | Separazione fra pipeline e provider |
| Orchestrazione RAG | Esecutore DAG ristretto con registro di nodi | Semantica semplice e ispezionabile |
| Orchestrazione agentica | Adattatore LangGraph introdotto nella fase agentica | Gestione di stato e percorsi dinamici |
| Test | pytest; test frontend mirati e un percorso E2E | Verifica dei comportamenti che determinano i risultati |

Bloccare le versioni delle dipendenze al primo setup verificato e salvarne il lockfile. Bloccare anche revisione degli embedding e identificativo del generatore. Non inventare versioni compatibili prima di averne verificato l'installazione.

React Flow è documentato con il pacchetto `@xyflow/react`; il backend continuerà a validare il grafo indipendentemente dal frontend. [Documentazione ufficiale](https://reactflow.dev/learn).

Per E5 usare i prefissi previsti `query: ` e `passage: `, embedding normalizzati e conteggio dei token che includa titoli, prefissi e token speciali. Il modello ha embedding di 384 dimensioni e un limite di 512 token: prevenire e registrare il troncamento. La revisione effettiva sarà fissata nel manifesto. [Model card degli autori](https://huggingface.co/intfloat/multilingual-e5-small/raw/main/README.md).

Il generatore locale o remoto sarà scelto al primo setup in base alle risorse e alla configurazione disponibili. Deve supportare italiano e contesto sufficiente; per la fase agentica occorre verificare anche l'affidabilità delle chiamate a strumenti. Un cambio di generatore è un nuovo esperimento.

### Esecuzioni lunghe

Separare API e worker locale. Per il primo deployment locale basta un worker singolo con job persistiti, coda limitata, acquisizione atomica del job, heartbeat e cancellazione cooperativa. Iniziare senza esecuzioni concorrenti delle generazioni; aggiungerle soltanto dopo aver misurato i limiti.

Un job interrotto dal riavvio deve risultare interrotto e poter essere rilanciato con un nuovo tentativo tracciato. Non promettere ripresa di chiamate LLM a metà. La documentazione FastAPI distingue i piccoli task in-process dai carichi pesanti che possono richiedere strumenti separati. [Riferimento](https://fastapi.tiangolo.com/tutorial/background-tasks/#caveat).

## 4. Dati e benchmark iniziale

### Corpus proposto

Selezionare 30–50 pagine della documentazione FastAPI da un commit preciso del repository ufficiale, concentrandosi su un insieme coerente: parametri, validazione, dipendenze, errori e task in background. Conservare URL, commit, percorso, hash, lingua e attribuzione. La licenza MIT è presente nel [repository ufficiale](https://github.com/fastapi/fastapi/blob/master/LICENSE).

Questo dominio permette domande verificabili e vicine al backend del progetto. Aggiungere pochi PDF testuali con provenienza chiara per verificare il formato; non trattare versioni Markdown e PDF dello stesso contenuto come fonti indipendenti.

Un problema già verificato: alcune pagine Markdown di FastAPI includono codice tramite riferimenti ad altri file. Il downloader dovrà risolvere tali inclusioni dal medesimo commit, mantenendo la provenienza, oppure escludere esplicitamente le pagine interessate dal corpus iniziale. Una pagina con snippet mancanti non va considerata acquisita correttamente. [Esempio ufficiale](https://raw.githubusercontent.com/fastapi/fastapi/master/docs/en/docs/tutorial/first-steps.md).

### Preparazione delle domande

Partire con 20 domande di sviluppo per verificare il percorso completo. Prima dei confronti sistematici, costruire circa 100 domande revisionate e congelare uno split stratificato 60 sviluppo / 40 test.

| Tipo | Totale proposto | Sviluppo | Test |
| --- | --- | --- | --- |
| Risposta diretta da una fonte | 45 | 27 | 18 |
| Combinazione di più evidenze | 25 | 15 | 10 |
| Procedura o spiegazione di codice | 15 | 9 | 6 |
| Non rispondibile dal corpus | 15 | 9 | 6 |

La ripartizione è un obiettivo di raccolta, non un dataset già disponibile. Tenere insieme nello stesso split parafrasi della medesima domanda. Annotare lingua e tipo per analisi separate; confrontare tutti i sistemi sulle stesse domande.

Ogni esempio contiene `question_id`, testo, risposta attesa o criteri di correttezza, `answerable`, tipo, split e insiemi alternativi di evidenze sufficienti. Un insieme può richiedere due passaggi diversi per rispondere correttamente.

Le evidenze fanno riferimento a versione del documento e intervalli nel testo canonico, con pagina o sezione. I riferimenti non usano soltanto gli ID dei chunk, che cambiano con il chunking. Congelare parser e normalizzazione nei primi confronti; gli esperimenti su parser diversi richiederanno una mappatura delle evidenze verificata.

Il corpus indicizzato contiene le fonti necessarie anche alle domande di test: è normale per un RAG. Le risposte e le etichette del test restano escluse da selezione dei parametri, prompt e ottimizzazione. Una futura collezione documentale separata misurerà la generalizzazione della configurazione.

Le domande sintetiche sono bozze da revisionare. Per dichiarare una domanda non rispondibile occorre controllare l'intero corpus, non soltanto un chunk. Un modello può conoscere la risposta da pretraining: il benchmark valuta anche se rispetta il vincolo delle fonti disponibili.

## 5. Architettura del sistema

```mermaid
flowchart TD
    UI[Interfaccia React e canvas] --> API[FastAPI e validazione]
    API --> DB[SQLite: grafi, versioni, job e run]
    API --> W[Worker locale]
    W --> RG[Esecutore RAG]
    W --> AG[Runtime agentico]
    AG --> RT[Strumenti di retrieval versionati]
    RT --> RG
    RG --> STORE[Documenti, chunk e indici]
    RG --> LLM[Adattatore generativo]
    AG --> LLM
    W --> EV[Eventi e artefatti]
    EV --> UI
    EV --> BENCH[Valutazione e confronti]
    OPT[Ottimizzatore su sviluppo] --> API
    BENCH --> OPT
```

### Oggetti principali

| Oggetto | Contenuti essenziali |
| --- | --- |
| CollectionVersion | Manifesto immutabile dei documenti e relative versioni |
| DocumentVersion | Fonte, hash, formato, versione del parser e unità di testo |
| Chunk | Intervalli di origine, testo, metadati e versione del chunker |
| IndexArtifact | Chunk indicizzati, embedding/revisione, dimensione e normalizzazione |
| GraphVersion | Tipo di grafo, nodi, archi, parametri, budget e hash semantico |
| Run | Snapshot dei grafi e dati, stato, tentativi, tempi e uso dei modelli |
| NodeRun | Input/output come riferimenti ad artefatti, errori e metriche del nodo |
| BenchmarkVersion | Domande, evidenze, split e hash |
| Evaluation | Risultati per domanda, aggregati, criteri e versione del valutatore |

I grafi sono bozze modificabili fino al salvataggio di una versione immutabile. Una run già iniziata resta legata alla propria versione anche se il canvas viene modificato.

### Contratto dei nodi

Ogni tipo di nodo dichiara schema dei parametri, porte di input/output e handler Python. Gli archi collegano porte tipizzate come `Documents`, `Chunks`, `IndexRef`, `Query`, `Evidence[]` e `Answer`.

Validare nodi sconosciuti, porte incompatibili, parametri fuori intervallo, riferimenti mancanti, percorsi non raggiungibili e uscite obbligatorie. I grafi di preparazione e query sono DAG. I cicli agentici sono ammessi solo con limiti applicati dal runtime.

Un nodo terminale restituisce un artefatto di risposta con testo, citazioni, stato di astensione ed evidenze utilizzate. Le citazioni devono poter essere aperte sulla versione corretta della fonte.

### API previste

Questi sono contratti da implementare, non endpoint già disponibili:

| Operazione | Contratto proposto |
| --- | --- |
| Registrare documenti | `POST /collections/{id}/documents` |
| Salvare un grafo | `POST /graphs` |
| Validare una bozza | `POST /graphs/validate` |
| Creare una versione | `POST /graphs/{id}/versions` |
| Avviare una run | `POST /runs`, con snapshot e identificativo idempotente |
| Stato e risultato | `GET /runs/{id}` |
| Eventi incrementali | `GET /runs/{id}/events?after=...`, prima polling, poi SSE |
| Richiedere cancellazione | `POST /runs/{id}/cancel` |
| Avviare un confronto | `POST /evaluations` |

I job restituiscono subito il proprio identificativo. Gli eventi hanno numero progressivo per recuperare aggiornamenti dopo una disconnessione. Frontend, CLI ed esperimenti usano gli stessi servizi applicativi.

## 6. Pipeline RAG e baseline

```mermaid
flowchart LR
    D[Documenti] --> P[Parsing e provenienza]
    P --> C[Chunking]
    C --> B[Indice BM25]
    C --> E[Embedding e indice vettoriale]
    Q[Domanda] --> R[Retrieval configurabile]
    B --> R
    E --> R
    R --> K[Reranking opzionale]
    K --> X[Contesto entro il budget]
    X --> G[Generatore con citazioni]
```

Configurazione iniziale da registrare: chunk di massimo 384 token, overlap di 48, top-k pari a 5, reranking disattivato. Contare i token con il tokenizer dell'embedding e rispettare il suo limite totale; il budget di contesto della generazione usa invece il tokenizer o conteggio dichiarato dal generatore.

La prima baseline usa BM25. La variante vettoriale mantiene invariati chunk, prompt e generatore. Il retrieval ibrido fonde i ranking, per esempio con Reciprocal Rank Fusion; non sommare direttamente punteggi BM25 e similarità coseno con scale diverse.

I filtri sui metadati selezionano prima i documenti eleggibili. Il contesto elimina duplicati, conserva riferimenti alle fonti e registra quali evidenze vengono escluse dal limite di token. L'output del retrieval e il contesto effettivamente inviato al generatore sono entrambi ispezionabili.

Separare tre baseline: recupero senza generazione, generatore senza retrieval per stimare la conoscenza preesistente, RAG con lo stesso generatore. Un'uscita estrattiva o uno stub sono utili per testare l'infrastruttura, ma non sostituiscono il benchmark con generazione reale.

## 7. Agenti e ottimizzatore

### Primo agente

Esporre `search_knowledge(query, filters, top_k)` e `read_source(source_ref, range)` con input validati e limiti di output. Gli strumenti restituiscono evidenze e provenienza; l'agente compone la risposta finale. Il retrieval richiamato è una versione precisa del sottografo RAG, così ogni ricerca non incorpora inutilmente un'altra generazione di risposta.

Stato iniziale: domanda, evidenze trovate, chiamate effettuate, messaggi operativi, budget residuo, risposta e stato finale. Come configurazione iniziale: massimo 6 turni decisionali, 6 tool call e 90 secondi per domanda, con un limite esplicito aggiuntivo ai token. Questi valori sono ipotesi di budget da misurare e fissare prima del confronto.

Un turno può chiedere strumenti oppure terminare. Verificare budget anche prima di eseguire più chiamate richieste nello stesso turno. Gli errori dei tool consumano budget e restano nella trace. Al limite il sistema restituisce un esito parziale o un'astensione motivata.

LangGraph sarà dietro un adattatore: gli oggetti di dominio non dipendono dal formato interno del framework. Le sue funzionalità di stato, persistenza e streaming sono pertinenti a questa fase; checkpoint persistenti e memoria fra conversazioni sono capacità distinte. [Workflow e agenti](https://docs.langchain.com/oss/python/langgraph/workflows-agents), [persistenza](https://docs.langchain.com/oss/python/langgraph/persistence).

### Configurazione multiagente candidata

```mermaid
flowchart TD
    Q[Domanda] --> P[Pianificatore]
    P --> R[Ricercatore con strumenti RAG]
    R --> V[Verificatore delle evidenze e della bozza]
    V -->|Sufficiente| A[Risposta con citazioni]
    V -->|Ricerca mirata e budget residuo| R
    V -->|Limite raggiunto| U[Risposta parziale o astensione]
```

Il verificatore deve indicare una lacuna concreta e una prossima azione consentita; un giudizio generico non giustifica un ciclo indefinito. La verifica semantica resta fallibile e verrà confrontata con le evidenze annotate.

La trace mostra stato, chiamate, evidenze e motivazioni operative esplicite. Non rappresenta una lettura del ragionamento interno del modello.

### Ottimizzatore dei workflow

È un processo distinto che propone patch ai grafi e confronta configurazioni sullo sviluppo. Parte da uno spazio ristretto: chunking, overlap, top-k, modalità di retrieval e, successivamente, routing e budget agentici.

Ogni proposta è una modifica strutturata validata, con motivazione e previsione dell'effetto. Registrare genitore, patch, tentativo, risultato ed eventuale fallimento. Iniziare con un massimo di 5 candidati e un budget esplicito per esperimento; confrontare con ricerca casuale o griglia avente lo stesso budget.

Selezionare sullo sviluppo rispettando vincoli di latenza e costo dichiarati. Riportare anche le configurazioni non dominate nel rapporto qualità/costo. Il test finale non entra nel ciclo di ottimizzazione.

## 8. Persistenza, cache e comportamento operativo

La chiave della cache include tipo e versione del nodo, parametri, hash degli artefatti a monte, revisione del modello e politica di normalizzazione. Layout e colori non entrano nell'hash semantico.

Cambiare chunking invalida chunk e indici dipendenti. Cambiare modello di embedding richiede un indice compatibile. Cambiare prompt o generatore riusa il retrieval quando gli altri input sono invariati. Riordinare un layout non avvia nuovi job.

Ogni run conserva manifesti, configurazioni, risultati intermedi, errori, richieste al modello, token riportati o stimati e versione del listino eventualmente usato per il costo. Valori assenti rimangono assenti; non diventano zeri. Per modelli locali separare tempi e risorse dalle stime economiche di un'API.

Le run di benchmark non riusano risposte generative in cache come se fossero nuove esecuzioni. Distinguerle da replay e misurare separatamente indici già caricati e avvio a freddo. Anche con temperatura zero un'API esterna può variare: registrare i parametri e ripetere i confronti principali.

Limiti essenziali al dominio: documenti trattati come dati, strumenti limitati al progetto, credenziali solo lato backend, limiti a dimensione degli upload e argomenti dei tool. Renderizzare gli estratti senza eseguire HTML o istruzioni contenute nei documenti. Non introdurre esecuzione arbitraria di codice come nodo del primo editor.

## 9. Valutazione e confronti controllati

### Metriche

| Metrica | Definizione operativa |
| --- | --- |
| Evidence Recall@5 | Frazione delle evidenze necessarie coperte dai primi 5 chunk, media sulle domande rispondibili |
| Complete evidence rate | Frazione di domande per cui il retrieval recupera un insieme completo di evidenze sufficienti |
| Correttezza | Rubrica 0 / 0,5 / 1 per risposta errata, parziale o completa rispetto al riferimento |
| Validità delle citazioni | Riferimenti esistenti, apribili e associati alla run corretta |
| Supporto delle citazioni | Affermazioni citate effettivamente giustificate dai passaggi indicati |
| Astensione | Astensione corretta su domande non rispondibili e copertura sulle rispondibili |
| Agenti | Successo del compito, errori dei tool, terminazioni e limiti raggiunti |
| Efficienza | Token, chiamate, costo, latenza mediana/p95 e tempo di indicizzazione |

Per Evidence Recall@5, un'evidenza è coperta quando almeno l'80% del suo intervallo canonico è contenuto nell'unione degli intervalli dei chunk recuperati della medesima fonte/versione. Per insiemi alternativi sufficienti, usare il miglior insieme coperto. La soglia è una regola proposta da congelare prima del test; non è una metrica standard da presentare senza definizione. Domande senza evidenze attese non entrano nel denominatore.

Per agenti con più ricerche, aggiungere copertura cumulativa e copertura del contesto finale. Non confrontare l'unione di molti risultati agentici con Recall@5 del RAG come se avessero lo stesso budget.

La validità di un ID di citazione è un controllo deterministico, mentre il supporto semantico richiede una rubrica o un valutatore. Ragas offre metriche pertinenti; usarle come misure complementari e verificare manualmente un sottoinsieme stratificato fissato. Registrare anche modello, prompt, costo e variabilità del valutatore. [Metriche Ragas](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/), [Faithfulness](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/).

### Matrice degli esperimenti

| ID | Modifica rispetto al controllo | Elementi fissi |
| --- | --- | --- |
| E0 | BM25, chunking a token, top-k 5 | Corpus e domande di sviluppo |
| E1 | Generazione senza fonti contro RAG BM25 | Generatore, domanda e impostazioni di decoding |
| E2 | Retrieval vettoriale contro BM25 | Chunk, prompt, generatore e top-k |
| E3 | Ibrido contro vettoriale | Stessi indici, chunk e budget del contesto |
| E4 | Chunking per sezioni contro token | Retrieval, generatore e limiti massimi dei chunk |
| E5 | Reranking attivo contro disattivo | Stesso insieme di candidati e contesto finale massimo |
| E6 | Singolo agente contro RAG fisso | Stesse fonti, generatore e strumenti di recupero |
| E7 | Multiagente contro singolo agente | Stesso RAG e budget aggregato di chiamate/token |
| E8 | Ottimizzazione agentica contro ricerca semplice | Stesso spazio, sviluppo e budget di valutazione |

La sigla E di questa analisi identifica confronti scientifici; le fasi M sotto identificano consegne software. Aggiornano la numerazione descrittiva della specifica iniziale.

Tre ripetizioni per i confronti generativi principali; retrieval deterministico una volta per configurazione, salvo misure di latenza. Effettuare confronti appaiati sulle stesse domande; raggruppare parafrasi o domande molto simili anche nel ricampionamento per gli intervalli. Quaranta domande di test offrono un primo controllo, non una stima definitiva delle capacità generali.

Un esperimento è valido anche se non migliora il punteggio. Non fissare una soglia di accuratezza arbitraria prima della baseline. Per la selezione, fissare vincoli di costo/latenza e rubrica sullo sviluppo, poi verificare i finalisti sul test.

## 10. Fasi, dipendenze e criteri di completamento

| Fase | Consegna | Criterio verificabile |
| --- | --- | --- |
| M0 — Fondamenta | Struttura del progetto, corpus pilota, manifesti e 20 domande di sviluppo | Fonti leggibili, inclusioni risolte o escluse, evidenze controllate |
| M1 — RAG completo da CLI | Parsing, chunking, BM25, generatore reale, citazioni, trace e report | Una domanda percorre l'intero flusso; risultato ed evidenze sono riesaminabili |
| M2 — Laboratorio RAG | API/worker, editor, versioni, retrieval vettoriale/ibrido e confronto | Un cambiamento nel canvas modifica la configurazione eseguita; reload ed export preservano la semantica |
| M3 — Agente ed editor minimo | Tool RAG versionati, stato, budget, grafo agentico e trace | L'agente usa evidenze reali; budget e terminazione sono verificati |
| M4 — Confronto multiagente | Ruoli separati e valutazione a budget comparabile | Report per domanda contro singolo agente, con qualità e costo |
| M5 — Ottimizzatore | Proposte strutturate e ricerca limitata su sviluppo | Patch valide, confronto con ricerca semplice, nessun uso del test |
| M6 — Consegna portfolio | Test finale, demo e istruzioni da ambiente pulito | Un'altra persona ripete la baseline e interpreta risultati e limiti |

Reranking e chunking per sezioni entrano come esperimenti dopo M2; non devono bloccare l'editor minimo. Prima del primo confronto sistematico completare e congelare il benchmark da circa 100 domande.

### Prime attività nell'ordine

1. Creare il progetto isolato con configurazione e dipendenze bloccate.
2. Implementare manifesti, tipi di artefatti e validazione dei grafi.
3. Acquisire il corpus pilota, controllare il testo e annotare le prime evidenze.
4. Chiudere il percorso CLI di retrieval e generazione prima del canvas.
5. Esportare un report per domanda e analizzare gli errori.
6. Collegare API ed editor agli stessi servizi già verificati.

I criteri di completamento hanno precedenza sulle scadenze. Non è ancora possibile stimare responsabilmente una data di consegna senza conoscere disponibilità settimanale, ambiente e throughput del generatore. Alla fine di M1 si potranno stimare le fasi restanti con misure effettive.

## 11. Verifica tecnica e risorse

Test mirati su provenienza e intervalli, conteggio token, filtri di retrieval, incompatibilità degli indici, validazione dei grafi, invalidazione della cache, budget degli agenti e stato dei job. Un test integrato verifica che export, import e salvataggio mantengano lo stesso workflow semantico. Il percorso UI comprende upload, esecuzione, apertura di una citazione e confronto di una modifica.

Gli stub deterministici servono ai test e devono essere riconoscibili. Le metriche di prodotto e la demo conclusiva usano esecuzioni reali. Se manca un provider, il software mostra la parte non configurata e il report non attribuisce punteggi di generazione a uno stub.

La prima scala è 30–50 documenti e al massimo circa 10.000 chunk. Una matrice di 10.000 embedding float32 da 384 dimensioni occupa circa 15 MB, esclusi testi, modelli e metadati: la ricerca esatta è quindi una scelta iniziale ragionevole, da misurare sulla macchina disponibile.

Parsing, BM25 e ricerca possono funzionare su CPU. Generazione ed eventuale reranking determinano gran parte di tempi e risorse. Kaggle può essere usato in seguito per embedding in batch o training, mentre l'applicazione e i job persistenti richiedono un ambiente distinto dal notebook temporaneo.

Per un esperimento, stimare `domande × ripetizioni × configurazioni × chiamate medie` prima dell'avvio. Ad esempio 60 domande, 3 ripetizioni e 2 configurazioni producono 360 esecuzioni di domanda, cui si aggiungono le chiamate dei valutatori e degli agenti. Registrare un limite di token/chiamate prima di lanciare il batch.

## 12. Rischi e decisioni da verificare

| Rischio | Risposta progettuale |
| --- | --- |
| Troppo lavoro sul canvas prima del RAG | M1 obbligatorio e servizi condivisi fra CLI e API |
| Agenti più costosi senza vantaggi | Baseline singola e confronto a budget aggregato |
| Citazioni plausibili ma sbagliate | Provenienza verificabile e valutazione semantica separata |
| Documentazione acquisita incompleta | Audit delle inclusioni e manifesto delle esclusioni |
| Ottimizzazione sul benchmark | Sviluppo separato e test escluso dalla ricerca |
| Variazioni nascoste fra confronti | Snapshot di corpus, grafi, modelli e prompt |
| Job persi o ripetuti | Persistenza, idempotenza, heartbeat e tentativi registrati |
| Dipendenza da una grande infrastruttura | Avvio locale, storage semplice e adattatori sostituibili |

Al primo setup restano da verificare: hardware disponibile, provider reale e suo budget, commit del corpus e versioni installabili. Queste scelte non impediscono di implementare contratti, retrieval e test. Il passaggio alla generazione reale richiede un provider effettivamente configurato; nessun risultato viene dichiarato completo in sua assenza.

## 13. Come usare i documenti

- `README.md`: prompt autonomo per avviare il lavoro anche in una nuova chat.
- `ANALISI.md`: motivazioni, contratti, piano sperimentale e criteri di completamento aggiornati.
- `PROJECT.md`: specifica iniziale della visione del prodotto.

Quando questa analisi dettaglia o aggiorna una scelta della specifica iniziale, usare questa analisi. Nuove istruzioni esplicite dell'utente aggiornano il piano. Durante lo sviluppo distinguere sempre comportamento previsto, comportamento implementato e risultato verificato.

## Fonti tecniche consultate

Fonti primarie consultate il 28 ottobre 2026; le decisioni architetturali e i budget proposti sono elaborazione progettuale.

- [React Flow — Quick Start](https://reactflow.dev/learn).
- [FastAPI — Background Tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/).
- [FastAPI — repository e licenza](https://github.com/fastapi/fastapi/blob/master/LICENSE).
- [FastAPI — esempio Markdown con inclusioni](https://raw.githubusercontent.com/fastapi/fastapi/master/docs/en/docs/tutorial/first-steps.md).
- [Multilingual E5 Small — model card](https://huggingface.co/intfloat/multilingual-e5-small/raw/main/README.md).
- [LangGraph — workflow e agenti](https://docs.langchain.com/oss/python/langgraph/workflows-agents).
- [LangGraph — persistenza](https://docs.langchain.com/oss/python/langgraph/persistence).
- [Ragas — metriche](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/).
- [Ragas — Faithfulness](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/).
