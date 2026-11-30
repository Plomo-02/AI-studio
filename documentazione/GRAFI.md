# Editor dei grafi query

30 ottobre 2026. Il canvas React Flow usa lo stesso contratto Graph e motore Python della CLI. Supporta più nodi dello stesso tipo, più indici, agenti e router. La guida [Agenti e pipeline componibili](AGENTI_COMPOSIZIONE.md) descrive duplicazione, collegamenti liberi, chunking per nodo, strumenti locali e MCP. L'editor visuale ingestion e il worker persistente restano da implementare.

Il canvas distingue il percorso previsto dal **flusso reale della run**: nodi saltati/esclusi, frecce effettivamente attraversate e input ricevuti. Query e indici seguono le porte collegate. Semantica dei rami, migrazione dei vecchi grafi e verifiche in [Dal canvas all'esecuzione reale](FLUSSO_GRAFO.md).

## Utilizzo

Aprire **Grafi** e scegliere un template: **RAG di base**, **Ibrida + MMR**, oppure **Multi-query + HyDE + rerank + MMR**. Selezionare un nodo per modificarne i parametri. La palette inserisce e collega i nodi; le porte si possono collegare anche manualmente. Spostare un nodo cambia il layout; cambiare gli archi cambia l'esecuzione. **Scambia MMR e reranking** inverte questi due passaggi.

Inserire la domanda, controllare validazione e budget, quindi premere **Esegui grafo**. Dopo la run, selezionare un nodo per leggerne input, output e chiamate API. **Apri risposta, chunk e metriche** porta al risultato nel Playground. Per ripetere il percorso personalizzato usare Grafi: una nuova domanda classica usa i parametri del Playground.

La bozza, la domanda e i limiti di esecuzione sono salvati nel browser, inclusa la scelta di generare o meno la risposta finale. **Salva versione** conserva uno snapshot immutabile in SQLite, riapribile dal selettore. Import/export JSON usa il contratto della CLI. Il layout è escluso dall'hash semantico. Si può salvare una bozza incompleta, ma deve essere validata prima dell'esecuzione. Ogni nodo Indice sceglie uno snapshot indipendente; **Modifica chunking** prepara una versione per quel nodo.

## Nodi e decisioni AI

| Nodo | Funzione |
| --- | --- |
| Domanda | Mantiene l'originale e inizializza un QueryBundle |
| Query Rewrite | Risolve riferimenti della domanda dalla memoria della chat, oppure normalizza senza storico |
| Multi-query | Genera da 1 a 4 varianti in una chiamata, con lingua e inclusione dell'originale configurabili |
| HyDE | Genera in una chiamata un passaggio ipotetico per ciascuna query |
| Retrieval | Cerca ciascuna query con BM25, densa o ibrida; più classifiche sono fuse con RRF |
| Agent Graph | Sceglie un piano GraphRAG per domanda e lo invia mediante una porta tipizzata |
| GraphRAG | Alternativa al Retrieval: seed, comunità e traversata di un grafo di conoscenza versionato |
| Reranking | Riordina i candidati tramite il modello dedicato OpenRouter |
| MMR | Bilancia rilevanza in ingresso e diversità, senza inferenza |
| Contesto | Deduplica, espande parent/window e applica il budget E5 |
| Risposta | Risponde all'originale usando esclusivamente i documenti selezionati |

Multi-query e HyDE usano il generatore configurato nel backend, con override facoltativo per nodo. HyDE incorpora i passaggi come documenti, senza l'istruzione prevista per le query Qwen. Nella ricerca ibrida BM25 usa la query testuale e la parte densa usa il passaggio ipotetico. I testi sintetici non diventano fonti. Gli output JSON sono validati senza rigenerazioni automatiche.

Il reranker iniziale è `qwen/qwen3-reranker-8b`, attraverso OpenRouter `/api/v1/rerank`. Modello, top-k, massimo documenti e budget input sono configurabili. Si validano indici, unicità e score finiti; il testo restituito dal servizio non sostituisce i chunk originali. Si conserva anche il modello upstream, che può usare un alias Fireworks. Nessun retry o fallback automatico.

MMR usa gli score in ingresso normalizzati min–max sui candidati e il coseno dei vettori salvati per penalizzare la ridondanza. Default λ=0,7 e top-k=5; λ alto privilegia la rilevanza, basso la diversità. Richiede i vettori dei chunk anche con retrieval iniziale BM25. L'ordine finale è quello di selezione, non necessariamente lo score decrescente. Gli score precedenti restano nei componenti e negli artefatti.

## Parametri e ordine

Il nodo Retrieval espone metodo, top-k, pool di candidati, costante RRF, soglia dello score grezzo, massimo chunk per documento, file, formato, lingua e filtro sulla sezione. I controlli principali sono anche nei Parametri del Playground. Metadati e sezione filtrano prima della ricerca; soglia e limite per documento si applicano alla selezione dei candidati. Con più query la soglia precede la fusione tra query. BM25, coseno e RRF mantengono scale differenti.

Il backend rifiuta cicli, input obbligatori mancanti nei nodi attivi e porte incompatibili. Con **Risultato della pipeline** si possono lasciare nodi inattivi sul canvas. Nei template Multi-query precede HyDE, che va usato con ricerca densa/ibrida; generazione e reranking ricevono la domanda collegata alla propria porta, originale oppure riscritta. Reranking e MMR sono eseguibili in entrambi gli ordini; per diversificare dopo il reranker conviene dare a MMR più candidati del suo top-k. Lo scambio automatico preserva gli altri rami e richiede una coppia consecutiva senza ambiguità.

## Costi e verifiche

Modifiche e validazione non chiamano modelli. Il piano mostra ordine, necessità dell'indice denso e massimo conservativo di richieste. Gli embedding mancanti si preparano esplicitamente nel Playground.

Budget iniziali modificabili: 12 richieste API e 100.000 token stimati cumulativi. Il piano massimo di chiamate è verificato prima della run; i token prima di ogni richiesta. Le chiamate precedenti a un errore restano contabilizzate. La stima usa byte UTF-8 e limiti di output, non è un tetto monetario garantito. Cache e operazioni locali non contano come richieste remote; consumi e costi mancanti restano null.

**Esegui nodi Risposta** controlla i nodi Risposta classici: disattivarlo mantiene attivi agenti, multi-query, HyDE e reranking se presenti nel percorso selezionato. Il costo query comprende tutti i nodi. I token della risposta finale rimangono distinti da quelli API complessivi. Le metriche usano il k finale dopo MMR/reranking; la copertura del contesto è misurata dopo espansione e budget.

Le chiamate sono registrate in `workspace/pipeline-calls/`; grafo e input/output negli artefatti della run. Le richieste rimangono sincrone e serializzate, senza coda persistente.

`python scripts/check_graph_studio.py` verifica editor, MMR locale, filtri, salvataggio, import/export, fonti e mobile senza inferenza. `--remote` abilita una pipeline completa OpenRouter. La prima run completa `ef8ff637cc124040a97945b0b5a4ef80` ha eseguito 7 richieste per **0,00171255 USD** riportati: multi-query → HyDE → ibrida → reranking → MMR → contesto → risposta. È una verifica funzionale, non un confronto aggregato di qualità. Collegamenti manuali, inversione dell'ordine e drag sono stati verificati senza altre chiamate AI.

Fonti: [React Flow](https://reactflow.dev/learn), [porte dei nodi](https://reactflow.dev/learn/customization/handles), [OpenRouter RAG e reranking](https://openrouter.ai/docs/cookbook/evaluate-and-optimize/rag), [Qwen3 Reranker 8B](https://openrouter.ai/qwen/qwen3-reranker-8b).

## Nodo GraphRAG

La palette **GraphRAG** sostituisce il nodo Retrieval mantenendone le porte e i collegamenti. **Ripristina retrieval classico** esegue l’operazione inversa. Il template GraphRAG usa lo stesso percorso verso contesto e risposta. Il nodo permette di scegliere versione, modalità locale/comunità/combinata/percorsi, ricerca dei seed, traversata, filtri e fusione con i chunk. Il piano verifica sia il grafo compatibile sia gli eventuali vettori di nodi e chunk.

La scheda GraphRAG costruisce ed esplora la conoscenza; il canvas ne configura l’interrogazione. **Usa nel canvas** trasferisce le impostazioni e la domanda. La preparazione degli embedding dei nodi/comunità avviene nella scheda GraphRAG; MMR e ricerca densa sui chunk richiedono invece il loro indice nel Playground. HyDE richiede seed densi o ibridi. Documentazione completa: [GraphRAG](GRAPHRAG.md).

## Pianificazione dinamica

Il template **Agent Graph** inserisce il pianificatore prima di GraphRAG. Il nodo riceve Query e IndexRef e restituisce Query invariata e GraphSearchPlan. La porta `plan` di GraphRAG è facoltativa nelle pipeline manuali e obbligatoriamente collegata all’agente quando presente. Il validatore richiede che query e piano dell’agente arrivino direttamente allo stesso nodo GraphRAG: multi-query e HyDE precedono questo passaggio. Il piano di esecuzione include una richiesta agente e il massimo di embedding tra le alternative disponibili. Per HyDE, politica e indici devono permettere seed densi o ibridi. Dettagli in [AGENT_GRAPH.md](AGENT_GRAPH.md).

## Rewrite e memoria

**Query Rewrite** si inserisce tra Domanda e il primo trasformatore/ricercatore. Riceve sempre la domanda originale; multi-query, HyDE e Agent Graph seguono il rewrite. La domanda originale rimane nella run, mentre ricerca, pianificazione, reranking e generazione usano quella risolta. Il nodo eredita la memoria della chat selezionata, con override facoltativo; la validazione include il piano di chiamate della memoria attuale. **Conversazionale · rewrite + memoria** è il template dedicato. Dettagli in [MEMORIA_REWRITE.md](MEMORIA_REWRITE.md).
