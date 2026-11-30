# Query Rewrite e memoria conversazionale

Query Rewrite rende autonoma una domanda prima della ricerca. Una riscrittura di chiarezza o lingua può funzionare sulla sola domanda; la memoria serve per risolvere riferimenti come «e quali parametri accetta?» rispetto ai turni precedenti.

Esempio: dopo «Come uso HTTPException?», il seguito può diventare «Quali parametri accetta HTTPException in FastAPI?». La domanda originale rimane nella cronologia e nella run; la query risolta guida retrieval, multi-query, Agent Graph, reranking e risposta. La memoria della chat orienta l'interpretazione, mentre il contesto citabile della risposta continua a provenire dai documenti recuperati.

## Architetture di memoria negli agenti

Persistenza, contenuto e selezione sono dimensioni distinte. Una memoria di singola chat può essere persistita su disco; una memoria a lungo termine condivide invece informazioni tra conversazioni attraverso uno scope esplicito. Semantica, episodica e procedurale descrivono rispettivamente fatti, esperienze e regole, e si possono combinare con più meccanismi di archiviazione e recupero. Riferimento: [panoramica LangGraph](https://docs.langchain.com/oss/python/concepts/memory).

| Architettura | Cosa conserva e come viene letta | Limite principale |
| --- | --- | --- |
| Buffer cronologico | Tutti i turni candidati nel contesto | Input crescente; occorre una politica di overflow |
| Finestra di turni o token | Ultimi scambi entro una finestra | Perde accesso immediato ai dettagli più vecchi |
| Riassunto progressivo | Sintesi aggiornata del passato | Compressione con possibile perdita o alterazione dei dettagli |
| Riassunto + finestra | Passato compresso e scambi recenti completi | Richiede budget separati e controllo della qualità della sintesi |
| Retrieval dei ricordi | Recupera episodi pertinenti da uno storico esterno | Una ricerca poco precisa può mancare il riferimento utile |
| Ibrida con recenza | Combina turni recenti e recupero del passato | Richiede deduplica e gestione del budget comune |
| Profilo/fatti strutturati | Preferenze, vincoli, entità e stato in JSON o blocchi | Le correzioni devono sostituire o versionare i fatti precedenti |
| Episodica | Esperienze, azioni, risultati ed errori passati | La pertinenza dell'esperienza deve essere verificata |
| Procedurale | Regole operative, procedure e skill | Le modifiche alle regole richiedono una politica esplicita |
| Grafo temporale | Entità, relazioni e loro validità nel tempo | Estrazione, riconciliazione e aggiornamento sono più complessi |
| Gerarchica gestita dall'agente | Memoria centrale, cronologia e archivio richiamabile | Le decisioni di lettura e scrittura aggiungono complessità e chiamate |

Le strategie di riduzione dello storico sono descritte nella [memoria breve di LangChain](https://docs.langchain.com/oss/python/langchain/short-term-memory); gli scope tra sessioni nella [memoria lunga](https://docs.langchain.com/oss/python/langchain/long-term-memory). Letta documenta [blocchi centrali persistenti](https://docs.letta.com/v1-sdk/memory/memory-blocks); [MemGPT](https://arxiv.org/abs/2310.08560) studia la gestione di livelli di memoria. [A-MEM](https://arxiv.org/abs/2502.12110) organizza note e collegamenti dinamici; [Graphiti](https://github.com/getzep/graphiti) implementa un grafo temporale per dati che evolvono.

Il progetto implementa ora la memoria della singola conversazione, con otto opzioni elencate sotto. Profili utente condivisi, apprendimento procedurale, memoria a grafo delle conversazioni e gestori autonomi multilivello rimangono estensioni. Il grafo documentale GraphRAG non viene usato implicitamente come archivio di fatti sull'utente.

## Uso dal frontend

1. Nel pannello **Conversazione** premere **Nuova chat** oppure riaprire una chat dell'indice attivo.
2. Premere **Memoria**, scegliere strategia e limiti, quindi **Salva memoria**.
3. Nel Playground lasciare attivo **Rewrite con memoria**. La prima domanda, con modalità contestuale e memoria vuota, non richiede rewrite.
4. Fare una domanda di seguito: il risultato mostra originale, query risolta, riferimenti alla memoria e contesto selezionato.

Nel canvas scegliere il template **Conversazionale · rewrite + memoria** o aggiungere **Query Rewrite**. La riscrittura precede multi-query, HyDE e Agent Graph. Nella scheda GraphRAG è presente il controllo equivalente e **Usa nel canvas** trasferisce anche il rewrite. Con **Nessuna · domanda indipendente** non vengono letti o aggiunti turni a una chat.

Le chat sono legate all'indice testuale. Il backend rifiuta una chat appartenente a un altro indice prima delle chiamate. **Nuova chat** crea un contesto separato; non cancella quelle precedenti. La selezione viene conservata nel browser per indice; dati e impostazioni sono persistiti in SQLite. La cronologia visibile mostra gli ultimi turni, l'esportazione contiene tutti quelli salvati.

## Strategie implementate

| Strategia | Comportamento |
| --- | --- |
| Nessuna | Nessun contesto storico fornito al rewrite; la cronologia della chat continua a essere salvata |
| Buffer | Cerca di includere tutti i candidati; default interrompe se non rientrano integralmente nei limiti, con taglio dei più vecchi opzionale |
| Finestra di turni | Privilegia gli ultimi N turni, rispettando anche i budget |
| Finestra a token | Seleziona dal più recente finché token e byte lo consentono |
| Riassunto progressivo | Aggiorna una sintesi dei turni elaborati e mantiene i turni non ancora sintetizzati entro budget |
| Riassunto + ultimi turni | Sintetizza il passato, mantenendo i turni recenti fuori dalla sintesi |
| Recupero ricordi | Sceglie turni pertinenti con BM25, coseno o fusione RRF |
| Ultimi turni + recupero | Dà priorità ai recenti e aggiunge quelli recuperati, deduplicando gli ID |

La cronologia salvata è distinta dalla selezione del contesto. Il limite dei candidati si applica alle strategie che leggono lo storico recente; le sintesi progressive possono conservare il passato attraverso checkpoint collegati. I checkpoint aggiornano un batch limitato per run: non promettono una sintesi istantanea di un archivio arbitrariamente lungo.

## Parametri della memoria

| Parametro | Default | Funzione |
| --- | --- | --- |
| Architettura | Finestra | Strategia di selezione |
| Overflow buffer | Interrompi | Decide se rifiutare un buffer troppo grande o tagliare i più vecchi dal contesto |
| Ultimi turni completi | 6 | Finestra recente; un turno comprende domanda e risposta |
| Turni candidati | 40 | Massimo delle righe recenti considerate; fino a 200 |
| Budget memoria E5 | 1.600 | Massimo token della memoria selezionata, inclusi ID e struttura JSON |
| Budget byte UTF-8 | 5.000 | Limite complementare per l'input al provider |
| Token per turno | 600 | Cap del singolo turno nel contesto |
| Includi risposte | Sì | Usa anche le risposte precedenti per risolvere riferimenti |
| Escludi astensioni | Sì | Rimuove i turni con risposta astenuta dai candidati |
| Età massima | Nessuna | Filtra i ricordi vecchi; non cancella dati dal database |
| Ricerca memoria | BM25 | Lessicale, embedding oppure ibrida RRF |
| Ricordi recuperati | 4 | Top-k dei turni pertinenti |
| Recenti prioritari | 2 | Numero di turni privilegiati nella strategia ibrida |
| Costante RRF | 60 | Fusione delle classifiche dei ricordi |
| Caratteri embedding turno | 1.000 | Testo massimo del turno usato per preparare il vettore |
| Chiamate embedding massime | 8 | Cap di preparazione e query semantica della memoria |
| Modello sintesi | Backend | Override OpenRouter per la sintesi |
| Nuovi turni prima della sintesi | 6 | Soglia dei turni non ancora elaborati che avvia un aggiornamento |
| Turni per aggiornamento | 12 | Massimo del batch di sintesi; il budget byte può ridurlo |
| Token output sintesi | 512 | Limite dell'output del modello di sintesi |
| Token sintesi nel contesto | 600 | Cap E5 della sintesi selezionata, contenuto anche entro metà del budget totale |
| Byte input sintesi | 6.500 | Budget della sintesi precedente più i nuovi turni forniti |
| Revisione cache | v1 | Cambia la politica di riuso dei checkpoint della sintesi |

La selezione usa token E5 e byte del JSON effettivo; il conteggio fatturato dal provider rimane separato. I dettagli della run indicano tagli e turni grezzi non inclusi. Una sintesi può coprire turni non presenti come messaggi completi: gli ID dei checkpoint permettono di ricostruirne la provenienza.

## Parametri del nodo Rewrite

| Parametro | Default | Funzione |
| --- | --- | --- |
| Modello | Backend | Override OpenRouter per la riscrittura |
| Quando riscrivere | Con memoria | Salta il modello quando non ci sono ricordi; Sempre permette normalizzazione senza chat |
| Lingua | Come la domanda | Richiede lingua della domanda, inglese o italiano |
| Parole massime | 120 | Limite della domanda risolta |
| Token output | 768 | Budget della risposta JSON del rewriter |
| Errore | Interrompi | In alternativa usa esplicitamente l'originale e segnala |
| Ambiguità | Chiedi chiarimento | In alternativa conserva la domanda originale |
| Memoria propria del nodo | Disattivata | Override delle impostazioni della chat, senza alterare quelle salvate |

Il modello restituisce query autonoma, motivazione operativa, ID della memoria usati ed eventuale chiarimento. Il backend valida formato, lunghezza, tipi e appartenenza degli ID al contesto realmente fornito. Questa validazione controlla riferimenti e forma; non dimostra che ogni riformulazione preservi perfettamente il significato.

Una richiesta di chiarimento interrompe il retrieval e viene salvata come scambio della chat, senza inventare una risposta documentale. Gli altri fallimenti non aggiungono turni validi. Errori di configurazione e budget non innescano un retry o un fallback nascosto.

## Pipeline e costi

```mermaid
flowchart LR
    H[Memoria della chat] --> R[Query Rewrite]
    Q[Domanda originale] --> R
    R --> M[Multi-query opzionale]
    M --> A[Agent Graph opzionale]
    A --> S[Retrieval classico o GraphRAG]
    S --> C[Contesto dai documenti]
    C --> G[Risposta alla domanda risolta]
```

La run conserva l'originale. La query risolta alimenta le varianti, la selezione della strategia, il reranking e la generazione. HyDE conserva la query risolta e usa testi ipotetici solo per la ricerca. Le risposte passate e le sintesi della chat non vengono aggiunte al contesto citabile dei documenti.

Finestra, selezione a token e BM25 non richiedono inferenza. Un rewrite attivo usa una chiamata; la sintesi può aggiungerne una. La ricerca semantica prepara esplicitamente durante l'esecuzione i vettori mancanti dei turni e quello della domanda, con piano, batch, cache e cap. Non richiede né sostituisce l'indice vettoriale dei documenti. Tutti i modelli passano da OpenRouter.

Il piano del canvas include il massimo di chiamate previsto dalla memoria attuale, compresi gli embedding mancanti. Ogni richiesta verifica il budget cumulativo; consumi e costi sono nel ledger della run, anche quando un output viene rifiutato. Disattivare la risposta finale mantiene attivi memoria e rewrite richiesti dalla pipeline.

## Persistenza e coerenza

SQLite conserva conversazioni, revisioni, turni e riferimenti alle sintesi. I contenuti sono artefatti immutabili. Ogni turno riferisce la run che lo ha prodotto; le sintesi indicano turni fonte, sequenza elaborata e checkpoint precedente. La cache della sintesi dipende da modello/routing, politica, revisione, inclusione delle risposte e filtro di età; un checkpoint scaduto non viene riusato per aggirare il filtro.

Il modello non aggiorna profili globali o istruzioni dell'agente. La cronologia non cambia la fonte di verità documentale del RAG. Le revisioni impediscono di eseguire o salvare impostazioni su uno stato della chat non più corrente. In un raro conflitto durante il salvataggio finale, la risposta e i costi restano nella run e `conversation_save_error` segnala che lo scambio non è stato aggiunto alla chat.

## Verifiche ripetibili

```cmd
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe scripts\check_memory.py
.venv\Scripts\python.exe scripts\check_memory.py --remote
```

I test verificano strategie, limiti del contesto anche con tokenizer E5 reale e Unicode, isolamento chat/indice, checkpoint, cache vettoriale, riferimenti inventati, errori, chiarimenti, ordine con multi-query e separazione fra memoria e fonti della generazione. La QA browser verifica chat, impostazioni, canvas, salvataggio, persistenza e mobile; `--remote` abilita modelli OpenRouter reali.

Prima prova reale nella chat `16d84160ff3f4fe2a656952c51cc22dc`: primo turno senza rewrite; risoluzione di «E quali parametri accetta?» verso HTTPException; risposta con citazioni sulla proprietà detail; recupero denso e sintesi progressiva. Cinque esecuzioni, otto richieste remote, 0,00023431 USD riportati. La run generativa `6f0b57638f3d46e0bc86aadb2201446b` conserva le fonti documentali. È una verifica funzionale, non una misura aggregata di qualità della memoria o del rewrite.

Dal 31 ottobre 2026, il workspace mostra il pannello Memoria e conversazione già aperto. Memoria crea una chat se necessario e apre le otto politiche esistenti. Anche gli agenti applicano la politica della chat, con override per nodo nell’ispettore; la loro memoria effettiva è registrata nella run. Vedi [DECISIONI_LOOP_MCP_TRACE.md](DECISIONI_LOOP_MCP_TRACE.md).
