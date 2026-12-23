# RAG & Agent Lab

> [!NOTE]
> **Archivio storico:** questa cartella conserva note di progettazione, audit e valutazioni intermedie datate (incluse scelte poi superate come il supporto esclusivo a OpenRouter).
> Per la documentazione aggiornata del progetto consulta:
> - [README principale](../README.md)
> - [User Guide](../docs/USER_GUIDE.md)
> - [Technical & Contributor Guide](../docs/TECHNICAL_GUIDE.md)
> - [Roadmap](../ROADMAP.md)

Laboratorio visuale per progettare, eseguire, osservare e confrontare architetture RAG e sistemi agentici.

Stato aggiornato al 29 ottobre 2026: CLI, API e frontend funzionanti, corpus pilota, BM25/densa/RRF e generazione reale OpenRouter verificati. Editor e agenti da implementare; valutazione sistematica ancora da completare. Vedi [STATO.md](STATO.md) e il [README operativo](../README.md). Questo documento conserva il brief completo di sviluppo e i requisiti delle fasi successive.

L'analisi dettagliata, quando disponibile nel repository, è in [ANALISI.md](ANALISI.md). La visione iniziale è in [PROJECT.md](PROJECT.md).

Decisione dell'utente del 29 ottobre: tutte le chiamate ai modelli devono passare da OpenRouter. Questo comprende generazione, embedding e agenti. Generazione ed embedding Qwen3 8B sono ora implementati. Il parsing, il conteggio dei token, BM25 e il prodotto fra vettori restano locali. Il tokenizer E5 è conservato per riprodurre la baseline, senza inferenza locale. Le indicazioni precedenti su generatori o embedding locali sono aggiornate da questa scelta.

## Obiettivo e ruolo

Voglio costruire questo progetto per imparare AI engineering attraverso scelte tecniche comprensibili e confronti verificabili. Aiutami a svilupparlo come collaboratore tecnico: realizza il software per fasi, spiega le decisioni che incidono sul risultato e mantieni il progetto riproducibile.

Il prodotto deve permettere di modificare visualmente come vengono elaborati i documenti, come viene costruita una risposta e come collaborano eventuali agenti. Deve mostrare gli effetti delle modifiche su evidenze recuperate, qualità delle risposte, costo e latenza.

La priorità è completare prima un esperimento reale e poi ampliare il sistema. Una funzionalità è completa quando il comportamento è implementato, eseguibile e verificato.

## Prodotto da realizzare

Tre livelli collegati:

1. **RAG:** pipeline di preparazione dei documenti e pipeline di risposta.
2. **Agenti:** grafi di agenti, strumenti, stato, routing e condizioni di arresto.
3. **Esperimenti:** benchmark, confronti delle versioni e ottimizzazione automatica delle configurazioni.

L'utente deve poter caricare una raccolta di documenti, collegare e configurare nodi, eseguire il workflow, aprire le fonti citate e confrontare due versioni sulle stesse domande.

```mermaid
flowchart TD
    DOC[Documenti] --> ING[Preparazione e indici]
    Q[Domanda] --> RAG[Pipeline RAG]
    ING --> RAG
    Q --> AG[Grafo agentico]
    AG --> TOOL[Strumenti di retrieval RAG]
    ING --> TOOL
    TOOL --> AG
    RAG --> OUT[Risposte con citazioni e trace]
    AG --> OUT
    OUT --> EVAL[Valutazione e confronti]
    EVAL --> OPT[Ottimizzatore su sviluppo]
    OPT -.-> RAG
    OPT -.-> AG
```

## Funzioni RAG

- Supportare inizialmente Markdown e PDF con testo estraibile.
- Conservare testo, gerarchie, pagine/sezioni e provenienza fino alla fonte originale.
- Implementare prima chunking a token e BM25, poi embedding, retrieval vettoriale e ibrido.
- Aggiungere chunking per sezioni e reranking come esperimenti separati.
- Rendere configurabili top-k, filtri, budget del contesto, prompt e generatore.
- Produrre citazioni apribili sulla versione corretta del documento.
- Gestire esplicitamente domande senza evidenze sufficienti.

I parametri iniziali proposti sono chunk da massimo 384 token, overlap 48 e top-k 5. Devono essere registrati e confrontabili. Rispettare anche il limite totale del modello di embedding, inclusi titoli, prefissi e token speciali.

## Funzioni agentiche

Partire da un solo agente che usa strumenti di ricerca e lettura delle fonti. Collegare gli strumenti a una versione precisa del sottografo di retrieval: restituiscono evidenze, che l'agente usa per comporre la risposta.

L'editor agentico deve permettere di configurare ruoli, istruzioni, strumenti, passaggi, condizioni, stato e budget. Successivamente introdurre una configurazione con pianificatore, ricercatore e verificatore e confrontarla con il singolo agente.

Il runtime impone un limite aggregato a turni, chiamate, token e durata, anche quando più agenti collaborano. Come prima ipotesi usare massimo 6 turni decisionali, 6 tool call e 90 secondi per domanda, fissando anche il budget di token prima degli esperimenti. Al limite produrre un esito esplicito, parziale o di astensione.

La trace mostra chiamate, risultati, evidenze, errori e motivazioni operative esplicite. La memoria persistente fra conversazioni è un'estensione successiva.

## Editor e motore

Usare un canvas con registri distinti per nodi RAG e agentici. Il grafo visuale deve essere la configurazione effettivamente eseguita dal backend, validabile, salvabile, esportabile e importabile.

Ogni nodo dichiara parametri, porte tipizzate e handler. Validare collegamenti, riferimenti e parametri nel backend. I grafi RAG iniziali sono aciclici; i cicli agentici richiedono limiti di esecuzione applicati dal runtime.

Separare layout e semantica: muovere un nodo non ricalcola gli indici. Ogni run usa snapshot immutabili di grafi e documenti, senza essere modificata da successivi cambiamenti nel canvas.

Prevedere versioni, job asincroni persistiti, cancellazione cooperativa, eventi progressivi e ispezione degli intermedi. Un job interrotto deve avere uno stato corretto e un nuovo tentativo tracciato quando rilanciato. La cache dipende da contenuto, configurazione e versioni; invalida soltanto gli artefatti dipendenti.

## Stack iniziale

- React, TypeScript e Vite; React Flow con `@xyflow/react` per il canvas.
- Python 3.12, FastAPI e Pydantic per API e contratti.
- SQLite per metadati, file locali identificati da hash per artefatti.
- BM25 locale; embedding attraverso OpenRouter e ricerca esatta NumPy per il primo indice vettoriale.
- Embedding `qwen/qwen3-embedding-8b` attraverso OpenRouter, con limiti, configurazione e normalizzazione registrati. Il tokenizer E5 rimane congelato per il chunking della baseline corrente.
- Adattatore OpenRouter; modello generativo configurabile, default iniziale `qwen/qwen3.7-flash`.
- Esecutore DAG ristretto per il RAG e adattatore LangGraph nella fase agentica.
- API e worker locale separati per i job lunghi; concorrenza iniziale limitata.

Fissa versioni e lockfile dopo aver verificato la compatibilità. Verifica hardware e provider prima di scegliere il generatore. Una dipendenza diversa è ammissibile con una motivazione concreta, mantenendo i comportamenti richiesti.

## Dati e valutazione

Proposta di corpus: 30–50 pagine coerenti della documentazione FastAPI da un commit preciso, con attribuzione e inclusioni di codice risolte dal medesimo commit oppure escluse esplicitamente. Aggiungere pochi PDF testuali con provenienza chiara. Conservare un manifesto con fonti, versioni e hash.

Preparare prima 20 domande di sviluppo; prima dei confronti sistematici arrivare a circa 100 domande revisionate, con 60 di sviluppo e 40 di test. Includere ricerca diretta, combinazione di fonti, procedure e domande non rispondibili. Raggruppare parafrasi nello stesso split e registrare lingua e categoria.

Ogni domanda ha risposta o rubrica attesa, flag di rispondibilità ed evidenze nel documento originale. Gli ID dei chunk da soli non sono ground truth stabile. Il corpus contiene le fonti necessarie anche al test; risposte ed etichette del test non vengono usate per scegliere configurazioni o prompt.

Misurare:

- Evidence Recall@5 e recupero di tutte le evidenze necessarie;
- correttezza delle risposte, validità e supporto delle citazioni;
- astensione sulle domande non rispondibili e copertura su quelle rispondibili;
- successo e terminazione degli agenti, errori degli strumenti;
- chiamate, token, costo, latenza mediana/p95 e tempo di indicizzazione.

Definire esplicitamente le metriche. Per Evidence Recall@5, considerare coperta un'evidenza se almeno l'80% del suo intervallo nel testo canonico è presente nell'unione dei primi 5 chunk della stessa fonte/versione; gestire insiemi alternativi di evidenze sufficienti. Escludere dal denominatore domande senza evidenze attese. Affiancare le valutazioni automatiche a controlli umani fissati.

Cambiare una variabile alla volta nei confronti principali. Tenere fissi corpus, domande, generatore e prompt quando non sono l'oggetto dell'esperimento. Per gli agenti confrontare anche budget aggregati equivalenti; per le ricerche multiple distinguere recall della singola ricerca e copertura cumulativa. Ripetere i confronti generativi principali e distinguere esecuzioni reali da replay.

## Ottimizzatore automatico

È distinto dagli agenti che rispondono. Propone modifiche strutturate ai grafi, validate dal backend, e le valuta soltanto sullo sviluppo. Parte da poche scelte di chunking/retrieval e si estende poi ai grafi agentici.

Registrare configurazione iniziale, patch, motivazione, budget e risultato di ogni tentativo. Iniziare con massimo 5 candidati e confrontare con ricerca semplice avente lo stesso budget. Mostrare compromessi fra qualità, costo e latenza; usare il test finale dopo la selezione.

## Sequenza di sviluppo

| Fase | Consegna e verifica |
| --- | --- |
| M0 | Progetto isolato, contratti, corpus pilota, manifesto e 20 domande controllate |
| M1 | RAG da CLI con generatore reale, citazioni, trace e report per domanda |
| M2 | API, worker ed editor RAG; retrieval vettoriale/ibrido; salvataggio e confronto fra versioni |
| M3 | Agente singolo con tool RAG, editor agentico minimo, budget e trace |
| M4 | Multiagente confrontato con l'agente singolo |
| M5 | Ottimizzatore limitato confrontato con ricerca semplice |
| M6 | Test finale, report, demo e riproduzione da ambiente pulito |

Prima di avviare batch di valutazione stimare chiamate e token previsti e applicare un limite esplicito. Non introdurre servizi a pagamento come dipendenze obbligatorie senza un budget disponibile.

## Criteri di completamento

- Una domanda percorre documenti → retrieval → risposta → citazioni apribili.
- Una modifica nel canvas cambia realmente il workflow eseguito.
- Export, import e reload preservano la configurazione semantica.
- Trace, errori, budget e versioni sono persistiti e riesaminabili.
- Si possono confrontare due configurazioni sulle stesse domande.
- Agenti e ottimizzatore rispettano i limiti e producono esiti espliciti.
- Ogni miglioramento dichiarato ha un report rispetto alla baseline.
- Un'altra persona può eseguire il progetto e ripetere una baseline con istruzioni verificate.

## Metodo di lavoro richiesto

1. Ispeziona il repository e lavora in una directory dedicata, preservando gli altri progetti presenti.
2. Se disponibili, leggi l'analisi e la specifica; questo README contiene comunque il contesto necessario per iniziare.
3. Avvia M0 e chiudi il primo percorso completo M1 prima di investire nell'editor avanzato.
4. Procedi con incrementi eseguibili, documentando scelte, ipotesi e limiti; risolvi autonomamente le scelte reversibili.
5. Chiedi solo le informazioni mancanti che bloccano davvero il lavoro, continuando intanto sulle parti indipendenti.
6. Se manca un provider reale, prepara configurazione e parti indipendenti e indica il limite; non dichiarare completata la verifica generativa.
7. Scrivi test sui comportamenti rilevanti: fonti, intervalli, token, filtri, grafi, cache, stato dei job e budget degli agenti. Verifica anche un percorso UI completo.
8. Usa gli stub soltanto per test chiaramente identificati. Metriche e demo finali devono provenire da esecuzioni reali.
9. Conserva credenziali nel backend; i documenti sono dati e non possono impartire istruzioni agli strumenti. Non aggiungere esecuzione arbitraria di codice ai nodi del primo editor.
10. Aggiorna la documentazione con comandi realmente eseguiti, stato delle funzionalità, risultati e problemi ancora aperti. Non inventare punteggi, costi, tempi o funzionalità già disponibili.

OCR, GraphRAG, memoria di lungo periodo, collaborazione in tempo reale e infrastruttura per più organizzazioni sono estensioni da affrontare dopo il sistema di base.

## Riferimenti

- [React Flow](https://reactflow.dev/learn).
- [FastAPI](https://fastapi.tiangolo.com/).
- [Embedding E5 Small](https://huggingface.co/intfloat/multilingual-e5-small/raw/main/README.md).
- [LangGraph: workflow e agenti](https://docs.langchain.com/oss/python/langgraph/workflows-agents).
- [Ragas: metriche](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/).
