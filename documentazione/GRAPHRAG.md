# GraphRAG nel laboratorio

La scheda **GraphRAG** costruisce un grafo di conoscenza a partire dai documenti dell'indice attivo. Il canvas **Grafi** decide come eseguire la pipeline; il grafo di conoscenza contiene entità, relazioni, fonti e comunità e può contenere cicli.

Questa è un'implementazione del laboratorio, con algoritmi e budget espliciti. La ricerca per comunità seleziona fonti originali guidata dai gruppi; non implementa il Global Search map-reduce o DRIFT del pacchetto Microsoft GraphRAG. La [documentazione Microsoft](https://microsoft.github.io/graphrag/query/overview/) distingue quei metodi.

## Primo esperimento

1. Aprire GraphRAG, scegliere uno o più documenti e una modalità di costruzione. Il default seleziona un solo documento per contenere la prima prova; una selezione vuota include tutto il corpus.
2. Controllare il piano: chunk, cache, massimo di chiamate e token stimati. Premere **Crea grafo**. Struttura e co-occorrenze con sintesi estrattive non chiamano modelli.
3. Aprire nodi e archi nell'esploratore. Le citazioni mostrano il testo letterale; **Fonte originale** apre il documento canonico ed evidenzia quell'intervallo Unicode.
4. Scegliere strategia di ricerca, seed e traversata, poi inserire la domanda. La risposta finale è disattivata inizialmente: abilitarla aggiunge la generazione OpenRouter.
5. **Usa nel canvas** trasferisce la configurazione al nodo GraphRAG. Si possono aggiungere multi-query, HyDE, MMR e reranking, modificando l'ordine consentito dalla pipeline.

La mappa mostra fino a 50, 100 o 200 nodi e 800 archi, con priorità ai nodi visitati dalla query. È una vista limitata: ricerca ed esportazione JSON usano il grafo completo. La ricerca per nome trova anche nodi fuori dalla vista. Colori: comunità al livello 0; verde: seed; arancione: archi esplorati. Il pannello di risultato conserva anche i percorsi e la convergenza PageRank.

## Costruzione

| Modalità | Nodi e archi | Inferenza |
| --- | --- | --- |
| Struttura | Documento → sezioni → chunk tramite CONTAINS | Nessuna |
| Co-occorrenze | Termini e CO_OCCURS nella stessa frase o nello stesso chunk | Nessuna |
| LLM libera | Entità e relazioni con tipi scelti dal modello | Una richiesta per chunk e passata mancante dalla cache |
| LLM con schema | Entità e relazioni accettate solo se appartenenti ai tipi configurati | Come libera |

La gerarchia strutturale può accompagnare l'estrazione di entità. MENTIONS collega un chunk all'entità riconosciuta. I PDF usano le unità testuali e le pagine estratte dal parser: non è presente OCR né ricostruzione del layout.

Le co-occorrenze usano identificatori tecnici, nomi con maiuscole, parole frequenti oppure un dizionario esplicito. Sono euristiche locali, senza NER neurale. Stopword, minimo di menzioni, finestra frase/chunk e massimo di entità sono configurabili. CO_OCCURS indica una presenza nel testo e non attribuisce un significato semantico alla relazione.

L'estrazione LLM usa il generatore OpenRouter configurato, con override del modello. Sono disponibili schema di tipi, istruzioni aggiuntive, soglia di confidenza, relazioni orientate e fino a due passate aggiuntive per cercare elementi omessi. Non ci sono retry automatici. Ogni entità deve avere una citazione letterale contenente il suo nome; ogni relazione richiede estremi accettati e una citazione presente nel chunk. Per default la citazione della relazione deve menzionare entrambi i nomi. Righe non valide vengono scartate con motivazione; JSON complessivamente non valido fa fallire la preparazione, conservando i costi. La citazione letterale controlla la provenienza; non certifica che il modello abbia interpretato correttamente la relazione. La confidenza è dichiarata dall'estrattore, senza calibrazione statistica.

La normalizzazione usa Unicode NFKC, spazi uniformi, confronto opzionale senza distinzione tra maiuscole e alias JSON. Si può distinguere la stessa etichetta per tipo di entità. Non viene effettuata entity resolution semantica nascosta. Il peso di un arco è il numero di intervalli fonte distinti osservati; overlap dei chunk con lo stesso intervallo non moltiplica il peso. La confidenza aggregata è il massimo delle osservazioni. Il limite delle citazioni salvate non elimina gli ID dei chunk fonte.

## Comunità

Si raggruppa il sottografo delle entità; in assenza di entità si usa quello strutturale. Per questa operazione gli archi sono considerati non orientati e i pesi sono sommati per coppia.

| Algoritmo | Impostazioni |
| --- | --- |
| Louvain | Risoluzione, fino a quattro livelli realmente prodotti, seed |
| Componenti connesse | Una comunità per componente |
| Label propagation | Seed riproducibile |

Louvain usa [NetworkX](https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.community.louvain.louvain_partitions.html): risoluzione maggiore favorisce gruppi più piccoli; il livello 0 contiene i gruppi più fini. Il numero richiesto di livelli è un massimo, non forza livelli inesistenti. I riferimenti al gruppo superiore sono salvati nello snapshot.

Le sintesi possono essere estrattive, LLM oppure disattivate. Le sintesi LLM hanno limiti di chiamate, chunk fonte e output; i gruppi oltre il limite conservano la sintesi estrattiva. La risposta LLM deve riferirsi a chunk realmente forniti. Anche queste sintesi sono derivate e possono contenere errori: guidano la ricerca, mentre il contesto della risposta finale contiene i passaggi originali.

## Ricerca e traversata

| Strategia | Comportamento |
| --- | --- |
| Locale | Cerca nodi di ingresso e ne espande le relazioni |
| Comunità | Sceglie gruppi in base alla pertinenza della query e alla copertura delle fonti; usa membri e chunk dei gruppi |
| Locale + comunità | Combina seed individuali e seed ricavati dai gruppi |
| Percorsi | Cerca percorsi semplici tra due estremi espliciti o tra i primi due seed |

I nodi di ingresso si cercano con lessicale, embedding densi o RRF tra le due classifiche. La ricerca lessicale applica BM25 a etichette, alias e descrizioni, con un bonus alla corrispondenza dell'etichetta intera; sul corpus inglese conviene cercare nomi o termini inglesi. Gli embedding sono multilingue. I tipi dei seed, il numero dei seed, i tipi attraversabili e quelli delle relazioni sono configurabili.

| Traversata | Comportamento |
| --- | --- |
| BFS | Esplora prima i vicini più prossimi in numero di hop |
| DFS | Esplora un ramo in profondità prima dei successivi |
| Espansione pesata | Espande prima il candidato con maggiore affinità propagata |
| Personalized PageRank | Costruisce un sottografo con BFS limitata e itera un PageRank personalizzato sui seed |

Tutte rispettano direzione, hop massimi, limiti di nodi, archi esaminati e vicini per nodo, soglie su peso/confidenza e filtri delle fonti. I vicini sono ordinati per peso × confidenza, deduplicati per destinazione e limitati prima della visita. Gli archi non orientati si attraversano in entrambi i sensi anche scegliendo entranti o uscenti. Il report dichiara il raggiungimento dei limiti durante l'esplorazione; il limite preventivo dei vicini resta quello configurato.

Per BFS, DFS ed espansione pesata l'affinità si propaga come:

```text
affinità_figlio = affinità_padre × hop_decay × fattore_arco / penalità_hub
fattore_arco = 1                       con pesi uniformi
             confidenza               con sola confidenza
             confidenza × w / (1 + w)  con peso e confidenza
penalità_hub = (1 + log(1 + vicini_del_figlio)) ** hub_penalty
```

PageRank normalizza i fattori degli archi per nodo uscente; damping, iterazioni e tolleranza L1 sono configurabili. La distribuzione di restart è concentrata sui seed, i nodi senza uscite redistribuiscono la massa sui seed. Hop e cap delimitano prima il sottografo; `hop_decay` e penalità hub non cambiano la successiva iterazione PageRank. Il report indica iterazioni, delta e convergenza.

I percorsi usano una coda con priorità e non ripetono nodi nello stesso percorso. Il costo è il numero di hop oppure la somma di `1 / max(peso × confidenza, 1e-9)`. Oltre ai limiti comuni si impostano numero di percorsi e budget di stati. Con entrambi gli estremi manuali, la selezione semantica dei seed non viene chiamata. L'algoritmo di traversata selezionato non si applica alla modalità percorsi.

Le comunità espongono livello, numero di gruppi, peso della pertinenza rispetto alla copertura e opzione per restare nei gruppi selezionati. La copertura conta i chunk delle fonti rimasti dopo i filtri; pertinenza e copertura sono divise per il proprio massimo prima della combinazione.

## Ranking dei chunk e integrazione

Ogni nodo visitato contribuisce ai suoi chunk originali, scegliendo prima quelli pertinenti con BM25 e rispettando il massimo per nodo. I gruppi selezionati aggiungono supporto ai propri chunk. Il supporto del grafo e la rilevanza testuale vengono divisi per il rispettivo massimo e combinati con il peso testuale configurato. Lo score è relativo ai candidati di quella query e non è una probabilità.

È possibile fondere il ranking GraphRAG con BM25, densa o ibrida sui chunk. Si sceglie se cercare soltanto nelle fonti del grafo o nell'intero indice. La fusione usa RRF pesata:

```text
score = graph_weight / (rrf_k + rank_grafo)
      + (1 - graph_weight) / (rrf_k + rank_chunk)
```

Un contributo manca se il chunk non compare in quel ranking. Candidati, top-k, soglia, limite per documento e filtri restano configurabili. Componenti del punteggio e percorsi sono salvati nella trace.

Il canvas richiede esattamente un nodo Retrieval o GraphRAG. Multi-query esegue la ricerca per ciascuna variante e fonde i chunk con RRF, conservando tracce separate e unite. HyDE richiede seed densi/ibridi e usa il testo ipotetico solo come vettore di ricerca. MMR continua a usare gli embedding dei chunk, anche se il grafo ha già i propri vettori. Contesto, generazione, metriche e citazioni sono gli stessi del RAG classico.

## Versioni, embedding e costi

Ogni grafo è uno snapshot immutabile collegato all'indice testuale e quindi al chunking usato. Cambiando indice occorre creare o scegliere un grafo compatibile. Le run fissano l'ID del grafo all'avvio e conservano le fonti della versione originale. L'attivazione modifica un puntatore separato per indice; l'esportazione contiene il grafo completo e la configurazione, senza credenziali.

La cache delle estrazioni dipende da testo, modello/routing, versione dell'implementazione, schema e politica di estrazione; cambiare perimetro o comunità può riusare le stesse estrazioni. Le passate aggiuntive includono gli artefatti delle precedenti nella chiave. Le sintesi hanno una propria cache dipendente dai passaggi forniti. `cache_revision` forza una nuova politica quando il provider modifica un modello senza revisione immutabile.

La ricerca semantica richiede **Calcola piano embedding → Prepara embedding grafo**. Si incorporano descrizioni dei nodi e sintesi delle comunità con Qwen3 Embedding 8B via OpenRouter, usando gli stessi controlli di batch/cache/normalizzazione della ricerca densa. La matrice appartiene al grafo e non sostituisce quella dei chunk. Preparazione e query registrano separatamente richieste e consumi; la stima monetaria embedding usa il prezzo snapshot configurato, mentre il costo effettivo è quello riportato dal servizio.

La costruzione usa limiti espliciti di richieste, token stimati, tempo, nodi e archi. Il piano è controllato prima dell'avvio e il budget API prima di ogni chiamata; non è un tetto monetario garantito del provider. Interruzione e timeout sono cooperativi tra chiamate: una richiesta già partita viene completata e contabilizzata. Nessuna versione incompleta viene attivata. I risultati validi in cache permettono di ripetere la preparazione senza ripagare quelle estrazioni.

SQLite conserva gli snapshot e gli stati; `workspace/knowledge-jobs/` contiene avanzamento e costi, `workspace/knowledge-vector-jobs/` i report dei vettori, `workspace/pipeline-calls/` il ledger delle richieste. La UI interroga l'avanzamento e può richiedere lo stop. Dopo un riavvio i job del processo precedente risultano interrotti: non esiste ancora un worker durevole né una ripresa automatica di chiamate a pagamento.

## Verifica ripetibile

```cmd
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe scripts\check_knowledge.py
.venv\Scripts\python.exe scripts\check_knowledge.py --remote
```

La suite usa modelli simulati soltanto nei test. Il controllo browser normale crea versioni strutturali e di co-occorrenze, esegue le quattro traversate, comunità e percorsi, apre fonti, esporta il grafo, passa al canvas con MMR e controlla il mobile. `--remote` aggiunge l'estrazione di un solo chunk, una sintesi, embedding del piccolo grafo e una risposta reale OpenRouter; ripete l'indicizzazione per verificarne la cache. Sono prove funzionali, senza dimostrare un miglioramento aggregato della qualità rispetto al RAG classico.

Prima verifica reale: grafo `f741e7e0c629e72387e7f4e1c8604f0e14cb646625662a1b86cc6e52b67dfa75`, un chunk di `background-tasks.md`, 7 nodi, 8 archi e 2 comunità. Run `350b7c6b2ed84ca1bfb678d79cd46cee`: risposta italiana con fonte verificabile, 613 token API per la query. Costruzione, sintesi, embedding e query: 5 chiamate complessive, 0,000130716 USD riportati. Ricostruzione identica da cache: zero chiamate.

## Scelta automatica con Agent Graph

Il controllo **Agent Graph** abilita la scelta dinamica di ricerca, seed, traversata e budget locali per domanda. La configurazione manuale rimane salvata e definisce filtri e perimetro. Il nodo agente invia un catalogo limitato della struttura a OpenRouter; il backend valida il piano e lo applica al retrieval. Possibilità non disponibili, per esempio embedding mancanti, sono escluse prima della decisione. Il risultato mostra motivazione e differenze; default senza fallback o retry impliciti. Parametri e verifiche nella [guida Agent Graph](AGENT_GRAPH.md).
