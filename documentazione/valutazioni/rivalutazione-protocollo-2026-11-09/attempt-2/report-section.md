### 15.1 Protocollo e risultato complessivo

Budget esplicito: massimo **0,30 USD**, 160 richieste e 2.000.000 token stimati condivisi. Modello Qwen3.7 Flash tramite OpenRouter. Quattro scenari su Novera: progetto teorico semplice, creazione semplice, miglioramento con GraphRAG e memoria con tool. Corpus originale di 16 documenti sintetici e soli 32 quesiti dev. Nessun holdout, MultiHop o cambiamento al prodotto durante la raccolta.

Sono stati eseguiti **58 tentativi API: 57 completati e uno HTTP 429**. Subtotale noto **0,020839782 USD**. Il tentativo 429 non riporta costo: il totale rimane `null`, non viene presentato come zero. Il primo avvio del programma di prova era fallito per un parametro `parser` non accettato, prima di qualsiasi chiamata; è conservato separatamente e ha costo zero.

| Scenario | Esito osservato | Che cosa significa |
| --- | --- | --- |
| Progetto teorico semplice | Completato, revisore `coherent` | Il controllo tecnico rileva un’alternativa che viola il vincolo OpenRouter: approvazione non affidabile |
| Creazione semplice | Fallita al ruolo documenti, HTTP 429 | Arresto del provider; non dimostra un errore di ragionamento del ruolo |
| Miglioramento GraphRAG | Incompleto dopo due round, `ready=false` | Candidato strutturalmente valido ma non eseguibile per selezione del KG; critico favorevole, verificatore contrario |
| Memoria e tool | Porta incompatibile rifiutata; poi limite della campagna | Non sono state misurate risposte multi-turno, aritmetica o astensione |

Nessuna proposta è stata costruita e confrontata per qualità delle risposte. Il fallimento rimane nel resoconto: non si calcolano medie delle risposte soltanto sui casi riusciti. L’indice attivo è conservato.

### 15.2 Risultati dei controlli di retrieval

Tre Flowgraph di controllo realmente eseguibili sono stati misurati sullo stesso corpus e sulle stesse domande. Non richiedono modelli. Il GraphRAG di controllo usa co-occorrenze e sintesi estrattive: non è un knowledge graph semantico gold.

| Controllo | Recall@5 | Copertura evidenze nel contesto | MRR | Tempo medio retrieval |
| --- | --- | --- | --- | --- |
| BM25, top-k 5, contesto 1.800 | 1,0000 | 1,0000 | 0,9333 | 10,46 ms |
| BM25, top-k 10, contesto 2.400 | 1,0000 | 1,0000 | 0,9333 | 17,05 ms |
| GraphRAG valido, top-k 10, contesto 2.400 | 1,0000 | 1,0000 | 0,9500 | 29,01 ms |

Sono 32 esecuzioni per controllo; le metriche di retrieval sono definite per **30 domande con evidenze annotate**, non per le due domande senza risposta. Non c’è stata generazione: non si misura qui la correttezza dell’astensione. Tempi di una sola esecuzione locale, senza intervalli statistici; piccole differenze di MRR non dimostrano superiorità generale.

La baseline iniziale dello scenario `improve` è intenzionalmente debole, con top-k 1 e contesto 128. Nei suoi otto casi dev il context recall è 0,125. Questo dato non descrive BM25 ben configurato. Gli agenti non possono usarlo per concludere che il retrieval lessicale sia incapace di collegare le evidenze o che GraphRAG sia l’unica soluzione.

### 15.3 Nuove istanze di errore e responsabilità

Sono documentate **otto constatazioni su proposta, costruzione e revisione**, più due problemi distinti di provider/valutazione. Alcune riproducono famiglie di errore già note: non sono dieci nuove classi indipendenti di bug.

| ID | Responsabile immediato | Evidenza osservata | Implicazione |
| --- | --- | --- | --- |
| N01 | Progettista teorico `architecture` | Alternativa «Reranking Semantico Locale» con embedding locali | Le alternative non rispettano il vincolo di tutte le inferenze via OpenRouter, pur con regole esplicite nel payload |
| N02 | Critico teorico | `coherent`, sei `pass`, nessun problema su N01 | Riferimenti risolvibili e JSON valido non garantiscono revisione semantica corretta |
| N03 | RAG classico, GraphRAG, supervisore | Affermazioni di necessità/esclusività del grafo senza probe | I controlli BM25 mostrano copertura completa delle evidenze dev: la generalizzazione non è supportata |
| N04 | Critico del Flowgraph | Contesta `mode/top_k/rrf_k` su `context` e ipotizza embedding nascosti per seed lessicale | Confusione fra comportamento del nodo e campi accettati; lo schema reale ammette quei campi |
| N05 | Assemblatore e controllo delle risorse | `structural=true`, `resources_ready=true`, ma KG non selezionato e `can_run=false` | La disponibilità dichiarata dal controllo non coincide con l’eseguibilità |
| N06 | Assemblatore | Prima proposta: due candidati GraphRAG, nessun candidato BM25 ben configurato | Il confronto non rispetta la regola di costruzione e rischia di confrontare solo con un controllo debole |
| N07 | Assemblatore, revisione GraphRAG | Nodo risultato privo di uscita risposta | Il validatore rifiuta; il tentativo successivo ripara la struttura: errore recuperato |
| N08 | Assemblatore, memoria | `context.context` di tipo Context collegato a `agent.evidence` di tipo Evidence[] | Errore di porta già noto; rifiutato, senza riparazione osservata prima del limite di campagna |
| I01 | Provider | HTTP 429 nel percorso semplice | Fallimento infrastrutturale separato dagli errori degli agenti; costo sconosciuto |
| I02 | Programma di valutazione | Tetto prudenziale esaurito prima delle prove finali della memoria | Una campagna incompleta non permette di giudicare memoria, calcolo e astensione |

N01 ripete il problema dell’alternativa con inferenza locale già osservato nel pilot precedente. La pipeline principale ora separa correttamente parsing/BM25 locali e generazione remota: miglioramento parziale, senza chiusura del problema delle alternative.

N05 è riproducibile senza modelli: il candidato lascia `knowledge_graph_id=null`, non dichiara risorsa/binding knowledge e il piano segnala «Grafo GraphRAG non pronto». Una risorsa esistente ma non attivata era disponibile nel workspace. Il controllo preliminare aveva dichiarato risorse pronte perché non c’erano nuove risorse da preparare. Questa proprietà non basta a descrivere la risoluzione effettiva di quelle già esistenti.

Il verificatore finale respinge correttamente quel candidato non misurato, mentre il critico lo approva. Il risultato è una divergenza osservata, non la dimostrazione che la separazione dei giudizi abbia reso il verificatore generalmente affidabile.

I due output strutturalmente errati N07/N08 sono conservati come fixture e rifiutati di nuovo dai validatori in replay offline, senza esecuzioni di pipeline o modelli. Gli altri rilievi richiedono confronto con vincoli e prove; non sono conteggiati come errori di schema.

### 15.4 Quali correzioni sono state osservate nella run reale

- In **sei payload GraphRAG**, i contratti dei tool risultano completi. Non sono stati chiamati `graph_probe` o `graph_pilot`: l’effetto sulle loro invocazioni non è stato misurato.
- Nel payload del verificatore del secondo round non compaiono i verdetti diretti del critico o del verificatore precedente.
- Le inbox osservate contengono messaggi del round corrente. Sono pubblicati **sette messaggi**, dei quali **tre distinti risultano consegnati**: tre su sei nel miglioramento, zero su uno nella memoria. Questi conteggi non sono confrontabili come tasso di miglioramento con i vecchi due su dodici, perché le run e i messaggi differiscono.
- Le richieste tardive restano senza risposta garantita. La consegna registrata non dimostra risoluzione.
- Nessun modello ha richiesto un tool nell’ultimo turno: quel blocco ha prova offline, non un nuovo episodio reale in questa campagna.

### 15.5 Il limite dei token e il costo

Il limite condiviso di 2.000.000 era un limite di **token stimati preventivamente**. L’harness usa byte UTF-8 del prompt più overhead e output massimo, contando nuovamente il contesto di ogni chiamata. Ha riservato **1.997.101** unità; la chiamata successiva avrebbe superato il tetto ed è stata bloccata prima dell’invio.

Il provider riporta **548.714 token input + 42.045 output = 590.759 token** per le 57 risposte completate. La richiesta 429 non ha usage. La stima preventiva è quindi molto più prudente del consuntivo disponibile. Il tetto si esaurisce quando la spesa riportata è ancora bassa: questo è un limite del protocollo di valutazione, distinto dalla capacità del modello e dalla qualità della memoria.

Non sono stati alzati i limiti o azzerato il ledger. Per una futura campagna va progettata una prenotazione economica che distingua limiti preventivi, consumo consuntivo e costi sconosciuti, oltre a ridurre contesti ripetuti preservando i contratti. Questo richiede un protocollo esplicito prima di nuove chiamate; non si modifica retroattivamente questa campagna.

### 15.6 Log, trace e ordine delle prossime correzioni

La trace radice è `d95bc755ccfe7020e8396d24335a4942`. La lettura API v2 di Langfuse locale risponde HTTP 200 e restituisce cinque osservazioni per quella radice. La copertura completa delle 58 chiamate nella gerarchia Langfuse non è stata verificata; i payload, le risposte e gli eventi locali sono conservati per l’intera campagna. [Langfuse locale](http://localhost:3000/project/ai-studio/traces).

Ordine proposto, senza nuove modifiche al prodotto durante questa raccolta:

1. **Binding e prontezza delle risorse:** rendere impossibile dichiarare pronto un candidato con KG irrisolto e restituire il nodo esatto da correggere.
2. **Assemblazione tramite topologie valide:** collegare l’evidence direttamente all’agente e derivare il nodo risultato dal contratto. Preservare il progetto teorico durante la compilazione.
3. **Confronto valido BM25/GraphRAG:** inserire un controllo BM25 forte deterministicamente, invece di affidarne la presenza al solo prompt.
4. **Revisioni ancorate a contratti e vincoli:** controllare anche le alternative e richiedere prove per obiezioni strutturali e affermazioni di prestazione.
5. **Protocollo di valutazione:** separare prenotazione e consuntivo economico, poi completare memoria/calcolo/astensione con limiti concordati. Verificare separatamente la copertura delle trace.

Tutto è consultabile nel [registro della nuova campagna](../README.md): protocollo, due tentativi distinti, input/output, errori formali, rilievi semantici, contratti e piano non eseguibile, copertura delle correzioni e costi. I risultati negativi non sono stati convertiti in successi o rimossi dai denominatori.
