# RAG & Agent Lab

Specifica iniziale — 28 ottobre 2026.

Stato: definizione del progetto. Applicazione, esecuzioni e benchmark non ancora implementati.

Documenti operativi: [README.md](README.md) è il brief autonomo da usare come prompt; [ANALISI.md](ANALISI.md) approfondisce e aggiorna le decisioni di questa specifica iniziale, compresa la numerazione di fasi ed esperimenti.

## Obiettivo

Costruire un laboratorio visuale per progettare, eseguire e confrontare architetture RAG e architetture agentiche. Il risultato principale è una relazione verificabile fra configurazione, dati recuperati, risposta, qualità, costo e tempo.

Il progetto nasce come lavoro di portfolio e di apprendimento. Deve permettere di comprendere le scelte tecniche, ispezionare i passaggi intermedi e riprodurre un esperimento completo.

## Tre livelli collegati

1. **Architettura RAG:** preparazione dei documenti e pipeline di risposta.
2. **Architettura agentica:** agenti che decidono quali strumenti usare, collaborano e richiedono ricerche aggiuntive.
3. **Esperimenti:** benchmark, confronti controllati e ottimizzazione automatica delle configurazioni.

La logica di esecuzione resta nel backend. Il canvas modifica una specifica validata, versionata e realmente eseguibile.

## Architettura RAG

Il RAG comprende due grafi con dipendenze esplicite.

```mermaid
flowchart LR
    D[Documenti] --> P[Parsing]
    P --> C[Chunking]
    C --> E[Embedding]
    E --> I[Indice]
    C --> B[Indice BM25]
    Q[Domanda] --> R[Retrieval]
    I --> R
    B --> R
    R --> K[Reranking opzionale]
    K --> A[Composizione del contesto]
    A --> G[Generazione con citazioni]
```

Componenti configurabili, introdotti gradualmente:

- parsing con struttura del documento, titoli e riferimenti alla fonte;
- chunking a dimensione fissa e per sezioni;
- modello di embedding;
- ricerca lessicale, vettoriale e ibrida;
- numero di risultati e filtri dei metadati;
- reranking;
- limite del contesto, prompt e modello generativo;
- gestione delle domande senza evidenze sufficienti.

Il primo corpus comprende una piccola collezione coerente di documentazione tecnica in Markdown e PDF testuale, con fonti e versioni registrate. La collezione effettiva sarà fissata durante la preparazione del benchmark. Scansioni, tabelle complesse e altri formati saranno estensioni successive.

Ogni frammento conserva documento, versione, pagina o sezione e intervallo del testo originale. La valutazione usa queste evidenze stabili, così rimane confrontabile quando cambia il chunking.

## Architettura agentica

Il grafo agentico richiama una versione specifica di una pipeline RAG come strumento. Può decidere di riformulare una ricerca, raccogliere ulteriori evidenze o terminare.

```mermaid
flowchart TD
    Q[Domanda] --> P[Pianificatore]
    P --> R[Ricercatore]
    R --> T[Strumento RAG versionato]
    T --> S[Redazione della risposta]
    S --> V[Verificatore]
    V -->|Evidenze sufficienti| O[Risposta con citazioni]
    V -->|Informazione mancante e budget disponibile| R
    V -->|Budget esaurito| U[Risposta parziale o astensione]
```

I ruoli del diagramma sono una configurazione candidata. Si parte da un singolo agente; la separazione in più agenti è un esperimento.

Il builder agentico permette progressivamente di configurare:

- nodi agente, modello e istruzioni;
- strumenti disponibili e schema dei loro argomenti;
- stato condiviso e messaggi passati fra nodi;
- routing condizionale, sequenze e rami paralleli;
- numero massimo di passaggi, chiamate, token e tempo;
- condizioni di terminazione e comportamento in caso di errore.

Lo stato di una singola esecuzione è distinto dalla memoria persistente fra conversazioni; quest'ultima è fuori dal primo MVP.

Ogni agente accede agli strumenti dichiarati nel grafo. Il backend registra chiamate, risultati, evidenze, token e tempi. La verifica delle citazioni conserva i riferimenti alle fonti originali.

## Editor visuale e osservabilità

Tre viste principali:

1. **RAG:** elaborazione dei documenti e pipeline di risposta.
2. **Agenti:** ruoli, strumenti, stato e collegamenti decisionali.
3. **Esperimenti:** dataset, esecuzioni e confronto fra versioni.

Funzioni utili del canvas:

- aggiungere, spostare, collegare e configurare nodi;
- validare compatibilità degli input e output;
- visualizzare avanzamento, durata ed eventuali errori;
- ispezionare testo estratto, chunk, risultati recuperati e citazioni;
- confrontare due configurazioni sulle stesse domande;
- esportare e importare la specifica del workflow.

Posizioni e aspetto dei nodi sono metadati dell'interfaccia. I collegamenti e i parametri determinano l'esecuzione. Spostare un nodo non deve invalidare gli indici.

I grafi RAG iniziali sono aciclici. I grafi agentici possono contenere cicli soltanto con budget e condizioni di terminazione applicati dal backend.

## Motore e riproducibilità

Ogni esecuzione registra:

- identificativo e versione dei grafi RAG e agentico;
- manifesto dei documenti con hash;
- configurazione di parsing, chunking, embedding e retrieval;
- modello generativo, parametri e versione del prompt;
- dataset e split di valutazione;
- predizioni, fonti, trace, errori, token e tempi;
- costo misurato o stimato, distinguendo i due casi.

La cache dipende da contenuto, configurazione, versioni dei componenti e risultati a monte. Cambiare il chunking invalida gli artefatti dipendenti; cambiare soltanto il prompt finale non richiede una nuova indicizzazione.

Le esecuzioni su API esterne possono mantenere variabilità anche con configurazione fissa: si registrano gli identificativi disponibili e si ripetono i confronti quando necessario.

Stack candidato: React e React Flow per il canvas; Python e FastAPI per il backend; contratti tipizzati per grafi e artefatti; SQLite per metadati locali. Retrieval, generazione e orchestrazione restano componenti sostituibili. La scelta dell'indice e dell'adattatore generativo sarà fissata nel primo esperimento eseguibile.

Un eventuale frontend ospitato deve raggiungere un backend appropriato per parsing, indicizzazione e job lunghi. La pubblicazione di una UI statica da sola non costituisce il sistema completo.

## Benchmark

Preparare inizialmente circa 100 domande revisionate con risposta attesa e riferimenti alle evidenze. Includere ricerca diretta, domande che richiedono più passaggi e domande non rispondibili dal corpus.

Separare domande di sviluppo e di test prima della selezione delle configurazioni. L'ottimizzatore usa soltanto la parte di sviluppo. Per verificare la generalizzazione, aggiungere successivamente una collezione documentale distinta, indicizzata con la configurazione selezionata.

| Livello | Misure |
| --- | --- |
| Recupero | Recall@k e posizione delle evidenze rilevanti |
| Risposta | Correttezza rispetto al riferimento, supporto delle affermazioni e correttezza delle citazioni |
| Astensione | Prestazioni su domande rispondibili e non rispondibili |
| Agenti | Successo del compito, errori degli strumenti, rispetto dei budget e frequenza di terminazione |
| Sistema | Latenza mediana e p95, token, chiamate, costo e tempo di indicizzazione |

La Recall@k sarà calcolata rispetto a evidenze del documento originale, con una regola documentata per la corrispondenza con i chunk recuperati. Eventuali giudizi automatici saranno affiancati a una verifica umana su un sottoinsieme fissato.

## Esperimenti progressivi

| Fase | Consegna | Confronto |
| --- | --- | --- |
| E0 | Corpus, domande, evidenze e split | Verifica manuale della qualità dei dati |
| E1 | RAG fisso eseguibile con trace e citazioni | Baseline misurata su sviluppo |
| E2 | Varianti di chunking e retrieval | Un cambiamento alla volta, generatore e prompt fissi |
| E3 | Editor visuale dei grafi RAG | Stesse predizioni della configurazione esportata eseguita dal backend |
| E4 | Singolo agente che usa lo strumento RAG | Confronto con la pipeline fissa, stesso RAG sottostante |
| E5 | Editor agentico e configurazione con più ruoli | Confronto con il singolo agente a budget esplicito |
| E6 | Ottimizzatore automatico dei workflow | Confronto con ricerca semplice entro lo stesso budget di configurazioni e costo |
| E7 | Valutazione finale e demo | Configurazioni selezionate su test rimasto escluso dalle scelte |

Per gli esperimenti agentici si misurano sia il risultato sia il costo. Se più agenti consumano più chiamate, il report lo rende esplicito e include un confronto con budget comparabile.

## Ottimizzazione automatica

L'ottimizzatore è distinto dagli agenti che rispondono alle domande. Analizza documenti e risultati di sviluppo, propone modifiche al grafo, esegue esperimenti e restituisce configurazioni candidate con relative misure.

La prima versione esplora un insieme limitato di scelte validate. Ogni tentativo conserva il grafo iniziale, la modifica, la motivazione e il risultato. Il numero massimo di candidati e il budget vengono fissati prima dell'esecuzione.

Non si presume che una proposta dell'agente migliori il sistema: il miglioramento deve comparire nelle misure. I risultati sul test finale non vengono usati per correggere la proposta.

## Primo risultato completo

Il primo traguardo è un RAG eseguibile su un corpus fissato, con citazioni ispezionabili, benchmark e report riproducibile. L'editor permette poi di modificarne i parametri e confrontare due versioni reali.

Il progetto completo aggiunge il grafo agentico, la valutazione del singolo agente contro più agenti e l'ottimizzatore dei workflow. Il portfolio comprende sorgenti, configurazioni, dati di valutazione ridistribuibili, report degli esperimenti e demo con esecuzioni effettive.

## Riferimenti iniziali

- [React Flow: editor di grafi in React](https://reactflow.dev/).
- [LangGraph: workflow e agenti](https://docs.langchain.com/oss/python/langgraph/workflows-agents).
- [Dify Knowledge Pipeline: riferimento per funzionalità esistenti](https://www.dify.ai/blog/introducing-knowledge-pipeline).
- [Ragas: metriche di valutazione](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/).
