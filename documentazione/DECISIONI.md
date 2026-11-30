# Decisioni del primo incremento

29 ottobre 2026. Le scelte qui descritte sono implementate; le estensioni sono indicate esplicitamente.

## Metodo di collaborazione

L'utente delega l'implementazione del codice e desidera aggiornamenti sulle decisioni, soprattutto RAG e agenti. Ha scelto OpenRouter come unico accesso ai modelli. Il generatore predefinito è `qwen/qwen3.7-flash`; chiave e prima risposta reale sono verificate. Anche embedding e valutazione passano da OpenRouter; gli agenti seguiranno lo stesso vincolo.

## Prima chiudere il percorso CLI

Il motore è un pacchetto Python 3.12 con contratti Pydantic e funzioni applicative condivisibili dalle future API. Il canvas arriverà dopo la verifica della generazione reale. Il Python preesistente era Anaconda 3.11: è stato lasciato intatto, creando un runtime 3.12 e un ambiente isolati nel progetto con uv e lockfile.

## BM25 come controllo sperimentale

La prima ricerca usa BM25 Okapi con `k1=1.5` e `b=0.75`, IDF positiva, tokenizzazione Unicode NFKC/casefold e parole/cifre/underscore. Nessuno stemming o rimozione di stopword. Le ripetizioni dei termini della query non moltiplicano il peso. I filtri selezionano i chunk eleggibili prima del calcolo delle statistiche; gli spareggi sono ordinati per ID del chunk.

Questa baseline è semplice da ispezionare e non dipende dalle API. Non misura ancora la ricerca semantica fra lingue diverse. La domanda italiana dev-17 non recupera l'evidenza inglese attesa; dev-16 beneficia di nomi condivisi come Celery e BackgroundTasks. I confronti futuri dovranno mantenere gli stessi documenti e le stesse domande.

## Chunk a token, fonte a caratteri

Il chunker usa soltanto il tokenizer di `intfloat/multilingual-e5-small`, revisione `614241f622f53c4eeff9890bdc4f31cfecc418b3`. Non carica il modello. Default: 384 token, overlap 48. Riconta ogni estratto e verifica anche `passage: ` e token speciali entro 512; nessun troncamento silenzioso. I PDF non vengono spezzati attraverso più pagine. I chunk Markdown possono attraversare sezioni; la gerarchia della sezione iniziale viene conservata come metadato.

Il tokenizer E5 rimane il riferimento congelato del chunking per confrontare gli stessi chunk nei tre metodi. Gli embedding vengono invece prodotti da Qwen3 Embedding 8B attraverso OpenRouter, con limiti di input separati e vettori da 4096 dimensioni. Non viene eseguito un modello di embedding locale.

Il testo canonico normalizza newline e rimuove NUL; gli intervalli sono semiaperti, in caratteri Unicode. Parser, testo e documento sono versionati. Le annotazioni puntano a documento/versione e intervalli, così un cambiamento di chunking non cambia la ground truth. Il parser Markdown ignora le intestazioni nei blocchi di codice. Markdown complesso e PDF con layout articolati richiederanno miglioramenti separati.

## Chunking configurabile e contesto espanso

La baseline a token mantiene gli identificativi e l'indice denso già preparato. Sono disponibili altre nove strategie: caratteri, frasi, paragrafi, ricorsivo, structure-aware, code-aware, semantico, parent–child e sentence window. Sono implementazioni locali esplicite, senza dipendenza dal framework LangChain/LlamaIndex. La divisione delle frasi è euristica; non si promette parsing completo della sintassi Markdown, OCR o recupero del layout PDF. Code-aware riconosce funzioni/classi Python con AST statico; per altri linguaggi mantiene i blocchi con fallback ricorsivo. I limiti possono dividere anche un blocco strutturale troppo lungo.

Il semantico confronta embedding reali OpenRouter di gruppi di frasi, normalizzati L2. Soglia assoluta di distanza adiacente `1-coseno` (default 0,25), minimo del gruppo (64 token), buffer (0) e massimo chunk (384) sono parametri sperimentali, senza pretesa di ottimalità. Non si usano euristiche lessicali sotto l'etichetta semantica. Il preflight verifica l'intero lavoro prima di spendere; cache e vettori sono conservati con hash, insieme alle distanze e ai confini. Limiti iniziali: 50 richieste, 500.000 token stimati; aumenti espliciti fino a 100 richieste e 2 milioni nell'interfaccia. Il limite temporale è 300 secondi tra i batch.

Parent–child salva `source` per il child e `context_source`/`parent_id` per il parent. Dimensioni massime iniziali 384/1.536 token; i parent seguono le sezioni Markdown e non attraversano pagine PDF. Sentence window indicizza una frase e conserva il contesto delle vicine (default ±1, massimo 1.536 token). Il contesto viene ampliato dopo il ranking, deduplicato e limitato al budget della query; in caso di spazio insufficiente si torna al child. La trace registra gli intervalli cercati e inviati, e la citazione usa l'intervallo effettivamente fornito al generatore. Le metriche separano copertura dei passaggi cercati e copertura del contesto effettivo.

Anteprima e ricostruzione riusano i documenti canonici senza alterare ID o annotazioni. Le versioni degli indici sono immutabili e il selettore attivo è persistito in SQLite. La preparazione dei vettori per il retrieval resta un'azione distinta. Gli embedding usati per decidere i confini non sostituiscono automaticamente quelli dei chunk finali.

## Corpus ufficiale e annotazioni

Le 30 pagine FastAPI provengono dal commit `79cab5bed28b24d92c185d236feb33f5783dfeb3`. Il downloader risolve i riferimenti a `docs_src` dalla radice del medesimo commit e registra URL e hash di ogni inclusione. Direttive non riconosciute causano esclusione esplicita. Il manifesto della prima acquisizione ha zero esclusioni. Link e immagini esterne non vengono scaricati: il pilota riguarda testo e snippet.

Le 20 domande sono curate come dati di sviluppo; uno script converte citazioni testuali univoche in intervalli e rifiuta citazioni assenti o ambigue. La revisione umana rimane da fare. Alcune domande condividono fonti o evidenze: prima del test finale occorrerà raggruppare queste famiglie nello stesso split.

## Grafo effettivamente eseguito

Il motore valida tipi delle porte, parametri, input obbligatori, riferimenti, nodi scollegati e aciclicità. Un registro ristretto di handler esegue il grafo in ordine topologico. I grafi vengono importati/esportati come JSON. Spostare un nodo non cambia l'hash semantico; modificare top-k nel nodo retrieval cambia i risultati eseguiti. La configurazione del generatore è ancora fornita dall'ambiente, con uno snapshot privo di credenziali nel report.

## Fonti verificabili e trace

SQLite conserva riferimenti a indici e run; file identificati da SHA-256 conservano input/output dei nodi e snapshot. I report HTML mostrano l'intero documento canonico con il passaggio evidenziato e un collegamento al file della versione usata. Testo e risposte vengono sottoposti a escape HTML. Nessuna risorsa contenuta nei documenti viene eseguita.

La CLI è sincrona e non ha ancora un worker persistente. La preparazione GraphRAG salva avanzamento e supporta interruzione cooperativa; un processo arrestato richiede una nuova preparazione con riuso della cache. Non viene promessa una ripresa di richieste LLM interrotte.

## Generatore sostituibile e costi osservabili

`OpenRouterGenerator` usa esclusivamente l'endpoint Chat Completions di OpenRouter. La chiave canonica è `OPENROUTER_API_KEY`, con `RAG_LLM_API_KEY` mantenuta come alias. Il base URL non può essere sostituito da quello di un altro servizio. La richiesta usa JSON mode e richiede astensione e riferimenti alle etichette fornite. La validazione rifiuta risposte incomplete, etichette inventate, duplicati e risposte non astenute senza citazioni. La correttezza semantica richiede una valutazione distinta.

La modalità iniziale richiede `reasoning.enabled=false`; l'utente può attivarla oppure usare il default del modello. Non viene inviato `enable_thinking`, che appartiene alle API dirette di altri servizi. I provider upstream sono selezionati all'interno di OpenRouter: `require_parameters=true` evita parametri ignorati, `allow_fallbacks=false` evita fallback richiesti implicitamente dall'applicazione. L'elenco facoltativo `RAG_LLM_PROVIDERS` limita i provider ammessi per un esperimento. Si registrano modello restituito, identificativo della richiesta e upstream se riportato.

Una domanda RAG comporta al massimo una richiesta generativa e, in modalità densa/ibrida, una richiesta di embedding della domanda se non presente in cache. Il valutatore è una chiamata aggiuntiva esplicita. Non ci sono retry impliciti o cache delle risposte generative. I token e il costo `usage.cost` riportati da OpenRouter restano disponibili anche se l'output viene rifiutato. Il costo è registrato in USD con provenienza `openrouter_usage`; valori assenti rimangono assenti e uno zero esplicito rimane zero. Il budget prima della richiesta usa una stima conservativa dei token del prompt, dichiarata come tale; non garantisce un limite monetario del servizio.

## Ricerca densa e fusione RRF

Il modello `qwen/qwen3-embedding-8b` è stato verificato nel catalogo OpenRouter. L'upstream iniziale è fissato a `deepinfra/us`, senza fallback. I documenti non hanno un prefisso; la query usa `Instruct: Given a web search query, retrieve relevant passages that answer the query` seguito da `Query:`. Il controllo conservativo usa byte UTF-8 più overhead, con limite per batch di 24.000 e per input di 32.000; non dipende dal tokenizer E5 e impedisce il troncamento silenzioso. La matrice float32 viene normalizzata L2 e conservata come artefatto con hash; il coseno si calcola con NumPy dopo i filtri di metadati.

L'indice registra ID dei chunk, modello richiesto, provider, configurazione, dimensioni e hash dei vettori. La cache dipende anche dalla revisione della politica (`RAG_EMBEDDING_CACHE_REVISION`), da cambiare quando occorre forzare un nuovo esperimento. L'API remota non garantisce una revisione immutabile dei pesi; le matrici salvate e i riferimenti alle run restano immutabili. Cambiare chunking o provider non riusa un indice incompatibile. Se l'indice denso manca, il sistema lo dichiara e non sostituisce la modalità richiesta con BM25.

RRF combina le posizioni, con `score = 1/(60 + rank_bm25) + 1/(60 + rank_dense)` per i ranking in cui il chunk compare. Default: primi 20 candidati per metodo, poi top-k 5. Costante e numero di candidati sono configurabili e salvati nel grafo. I componenti e le posizioni sono esposti per ogni chunk; score BM25 e coseno non sono sommati direttamente. La modalità lessicale rimane disponibile per confronti controllati.

## Frontend e metriche

React/TypeScript/Vite compila asset serviti da FastAPI sullo stesso indirizzo locale, con chiave esclusivamente nel backend. Le richieste costose sono serializzate; non è ancora una coda persistente. Il frontend permette domande libere o annotate, top-k, budget del contesto, filtro per documento, metodo, candidati e costante RRF. Ogni risultato mostra chunk, passaggi nel documento, riferimenti, trace, token e costi.

Sulle domande annotate rispondibili, Recall@5 usa la regola dell'80% già definita. Precision@k conta i chunk che intersecano un'evidenza annotata, divisi per il k richiesto; risultati mancanti contano come non rilevanti. MRR@k usa il reciproco del rango del primo chunk rilevante. nDCG@k usa guadagni binari, sconto log2(rank+1) e ranking ideale derivato da tutti i chunk che intersecano le evidenze della versione corrente. Per insiemi alternativi sufficienti si riporta il miglior valore per metrica. Le domande senza annotazioni o non rispondibili hanno queste metriche assenti.

Faithfulness e pertinenza della risposta sono giudizi LLM su una rubrica esplicita 0/0,5/1, non implementazioni delle metriche Ragas. La correttezza è valutata solo con riferimento disponibile. Il pulsante richiede una singola chiamata, salva il giudizio e mantiene il costo separato. Il valutatore usa lo stesso modello iniziale e può sbagliare; la verifica umana resta necessaria. Le metriche di costo della query separano generazione ed embedding; l'indicizzazione è un costo una tantum e il giudice è un costo distinto.

I test del contratto HTTP usano `httpx.MockTransport`, esplicitamente soltanto nei test. Non vengono usati per demo o metriche di qualità.

## Editor visuale dei grafi query

React Flow fornisce il canvas; il motore Python esegue il contratto Graph condiviso con la CLI. Le porte sono tipizzate, il layout è escluso dall'hash semantico. Multi-query/HyDE preservano la domanda originale; MMR/reranking trasformano i candidati mantenendo gli intervalli. Ogni run registra tutti i nodi, modelli, input/output e costi, anche in caso di output rifiutati. La prima versione ha un nodo per tipo e rimane sincrona, senza retry o fallback impliciti. Decisioni, parametri e fonti nella [guida ai grafi](GRAFI.md).

## Fonti tecniche verificate

- [OpenRouter: Chat Completions](https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion).
- [OpenRouter: reasoning](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens).
- [OpenRouter: routing dei provider](https://openrouter.ai/docs/guides/routing/provider-selection).
- [OpenRouter: API embedding](https://openrouter.ai/docs/api/api-reference/embeddings/submit-an-embedding-request).
- [Qwen3 Embedding 8B: istruzioni e dimensioni](https://huggingface.co/Qwen/Qwen3-Embedding-8B).
- [RRF: articolo originale](https://research.google/pubs/reciprocal-rank-fusion-outperforms-condorcet-and-individual-rank-learning-methods/).
- [E5: model card ufficiale, prefissi e limite di sequenza](https://huggingface.co/intfloat/multilingual-e5-small).
- [Pydantic: modelli e validazione](https://docs.pydantic.dev/latest/concepts/models/).
- [HTTPX: timeout delle richieste](https://www.python-httpx.org/advanced/timeouts/).

## Grafo di conoscenza

GraphRAG usa snapshot distinti dal DAG della pipeline, collegati all’indice e al chunking. Quattro metodi di costruzione, tre algoritmi di comunità, quattro strategie di ricerca, quattro traversate e percorsi hanno parametri espliciti. Le estrazioni LLM passano da OpenRouter e richiedono citazioni letterali; le co-occorrenze restano relazioni osservate senza interpretazione semantica. Il contesto finale mantiene i chunk originali. Le sintesi guidano la ricerca e non diventano fonti autonome.

NetworkX calcola comunità e layout; visita limitata e Personalized PageRank sono locali. Vettori dei nodi/comunità e vettori dei chunk sono indici distinti. Budget, cache, stato e interruzione sono osservabili senza introdurre un worker persistente. La ricerca per comunità non viene presentata come il Global Search map-reduce o DRIFT Microsoft. Contratti, formule e motivazioni nella [guida GraphRAG](GRAPHRAG.md).

## Agent Graph

Il pianificatore è un nodo esplicito a singola chiamata OpenRouter: legge l’originale e un catalogo strutturale limitato, propone un piano JSON e passa il piano validato a GraphRAG. Scelte disponibili dipendono dagli indici realmente pronti e dalla politica; il modello non modifica filtri delle fonti, versione, perimetro o pipeline. Nessuna preparazione vettoriale, retry o ripianificazione implicita. Il default interrompe decisioni non valide; il fallback manuale è una preferenza esplicita e visibile.

Le run conservano politica, catalogo/hash, proposta, motivazione breve, piano applicato e costi. La configurazione manuale resta immutata. Questa separazione rende confrontabili scelte diverse sulla stessa pipeline; la qualità del routing richiede ancora esperimenti sulle domande annotate. Dettagli in [AGENT_GRAPH.md](AGENT_GRAPH.md).

## Memoria conversazionale e rewrite

Le conversazioni sono scope espliciti legati all’indice, persistiti e revisionati in SQLite. La cronologia non viene promossa a fonte documentale: il rewrite la legge per risolvere riferimenti; risposta e citazioni usano i chunk recuperati. La query originale rimane distinta da quella risolta. Il nodo è prima di multi-query/HyDE/Agent Graph, con parametri di lingua, budget e comportamento esplicito su errori/ambiguità.

La selezione della memoria è configurabile: buffer, finestre, sintesi, recupero e combinazioni. Sintesi progressive conservano checkpoint e provenienza; embedding dei ricordi sono in cache separatamente dalla matrice dei chunk. Limiti E5 e UTF-8 coprono il contesto selezionato effettivo. Nessuna scrittura automatica a profili utente condivisi o istruzioni dell’agente; le memorie semantiche, episodiche, procedurali e a grafo tra sessioni richiedono politiche ulteriori. Guida e fonti in [MEMORIA_REWRITE.md](MEMORIA_REWRITE.md).


## Parità tra formati e modifica del parsing

Chunker, retrieval e relativi limiti operano sullo stesso contratto canonico per PDF e Markdown. Le opzioni geometriche e di OCR della pagina restano specifiche dei PDF e vengono nascoste per importazioni solo Markdown. Le tabelle Markdown usano un interruttore separato dal rilevamento geometrico PDF. Immagini Markdown allegate o incorporate riusano il parser multimodale OpenRouter e conservano confini/provenienza; nessun download implicito di URL esterni. Corpus → Modifica parsing riusa gli originali creando una nuova importazione. L’anteprima parent–child espone gruppi parent unici, child e intervalli Unicode per evidenziare il child dentro il parent. Guida: FRONTEND_UTENTI_PDF.md.


## Predefiniti del parsing

Configurazione di parsing e limiti sono persistiti per account, separati dalle credenziali e modificabili senza scegliere file. I nuovi upload ne salvano uno snapshot. Il cambio dei default non altera importazioni preesistenti; applicarli a un caricamento esistente è un’azione esplicita nel frontend. Default e override condividono i controlli. Il salvataggio dedicato conserva modello, embedding e chiave; payload precedenti delle impostazioni modello non resettano il preset.
