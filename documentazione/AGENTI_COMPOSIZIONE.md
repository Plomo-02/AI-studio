# Agenti e pipeline componibili

30 ottobre 2026. Il canvas permette più nodi dello stesso tipo, più versioni di indice e agenti eseguibili. Ogni run conserva il grafo, le versioni usate, gli input/output dei nodi e le chiamate remote.

## Indice e chunking per nodo

Il grafo iniziale contiene Domanda, Indice, Retrieval, Contesto e Risposta. Il chunking si modifica dall'ispettore **Indice → Modifica chunking**. L'anteprima lavora sul documento selezionato; **Crea versione per questo nodo** prepara il corpus di quell'indice e collega la nuova versione soltanto al nodo aperto. Non cambia l'indice attivo globale o gli altri nodi.

Il selettore **Versione indice del nodo** sceglie uno snapshot già preparato. **Indice attivo** segue il valore globale all'inizio della run; una versione fissata rimane stabile. Duplicando un Indice, originale e copia vengono fissati alla versione corrente. Da quel momento si possono cambiare separatamente. I parametri di ricerca (BM25/densa/ibrida, top-k, filtri) appartengono invece ai singoli nodi Retrieval.

Per cercare due volte: duplicare Indice e Retrieval, configurare ciascuna coppia, collegare la stessa Domanda o l'uscita domanda di un agente. I risultati si possono riunire con **Unisci risultati**, oppure passare come evidenze a un agente successivo. Il report conserva uno snapshot combinato per risolvere le citazioni dei due indici, senza attivarlo o mostrarlo tra le versioni di chunking selezionabili.

## Collegamenti e duplicati

- Trascinare tra porte dello stesso colore/tipo oppure aprire **Aggiungi collegamento** sotto il canvas.
- Un ingresso ammette una freccia; collegarlo di nuovo sostituisce quella precedente. Un'uscita può alimentare più nodi.
- Selezionare qualunque freccia e premere **Canc**, oppure usare **Rimuovi collegamento** nell'ispettore. Anche le frecce iniziali sono modificabili.
- **Duplica nodo** copia parametri e collegamenti in ingresso; le uscite restano da collegare. La copia riceve un ID distinto ed è selezionata subito.
- **Rimuovi nodo** elimina anche le frecce collegate. **Annulla modifica** ripristina struttura, parametri e risultato precedente.
- **Risultato della pipeline** identifica il nodo risposta finale. Si eseguono solo i suoi predecessori collegati. I nodi parcheggiati sul canvas non richiedono connessioni complete.

I grafi sono DAG: massimo 64 nodi e 192 archi, senza cicli. I cicli decisionali degli agenti avvengono all'interno del singolo nodo e hanno limiti espliciti.

Le frecce sono gli ingressi reali del motore, con artefatti verificabili per ciascun trasferimento. Il canvas evidenzia il flusso della run, i rami inattivi e i nodi esclusi/non raggiunti. La query riscritta non si propaga implicitamente tra rami: bisogna collegarla ai nodi che devono usarla. Dettagli e verifiche in [FLUSSO_GRAFO.md](FLUSSO_GRAFO.md).

## Architetture

| Nodo | Esecuzione |
| --- | --- |
| Agente prompt | Prompt personalizzato, eventuali evidenze, risposta precedente e strumenti; produce una risposta |
| ReAct | Alterna decisione strutturata, strumento e osservazione fino a risposta o limite |
| Self-RAG | Cerca nell'indice collegato, genera, verifica il supporto, recupera altre evidenze se richiesto e corregge; si astiene quando il limite è raggiunto senza supporto |
| Agente revisore | Genera e verifica con feedback; può usare evidenze, strumenti e indice collegati |
| Router | Sceglie A/B con il modello e il prompt, oppure localmente con parole chiave; il ramo non scelto non esegue ricerche o modelli |
| Strumenti locali | Ricerca BM25, lettura documenti, calcolatrice e tool personalizzati tramite endpoint POST JSON, selezionabili separatamente |
| Server MCP | Riferimento a un server HTTP privato dell'account e agli strumenti consentiti |
| Unisci risultati | Deduplica i chunk di A/B e applica top-k, mantenendo l'ordine A poi B |
| Unisci strumenti | Combina due gruppi di strumenti, anche MCP |
| Seleziona risposta | Sceglie la prima risposta disponibile, A poi B; utile per riunire i rami esclusivi del Router |

Gli agenti ricevono una **domanda** obbligatoria. **Indice**, **chunk**, **precedente**, **strumenti** e **MCP** sono facoltativi, salvo l'indice obbligatorio di Self-RAG. Ricerca e lettura sono disponibili solo con un indice effettivamente collegato all'agente. L'uscita domanda conserva la query in ingresso; la risposta si passa alla porta precedente dell'agente successivo.

Nell'ispettore si impostano prompt, modello, passi (1–8), chiamate strumenti (0–16), token, top-k e obbligo di citazioni del corpus. Self-RAG richiede sempre citazioni o astensione. Le citazioni vengono verificate contro le fonti realmente disponibili. I risultati MCP restano osservazioni dello strumento; non diventano automaticamente citazioni del corpus.

La scelta **Citazioni per i calcoli** aggiunge una politica opt-in
`citation_policy=corpus_or_calculator`: una finale composta soltanto da un
numero può essere priva di fonti se coincide esattamente con l'ultimo risultato
della calcolatrice realmente eseguita. Prosa fattuale o valori diversi
conservano l'obbligo di citazioni. Il default `corpus` resta rigoroso;
Self-RAG non applica questa eccezione. L'astensione esplicita è ammessa senza
citazioni. L'audit conserva tool e risposte pubbliche anche se il worker fallisce.
Regressioni locali e limiti della prova reale nel [rapporto Mac](VALUTAZIONE_MACOS_DEV.md).

Queste sono implementazioni applicative ispirate a [ReAct](https://arxiv.org/abs/2210.03629) e [Self-RAG](https://arxiv.org/abs/2310.11511). Self-RAG usa retrieval e revisione con un modello generico configurabile; non usa un modello addestrato con i reflection token dell'articolo. La trace registra azioni e osservazioni senza chiedere o salvare ragionamenti privati.

## Connessioni MCP

Per funzioni Python o altri servizi POST JSON usare **Strumenti locali → Nuovo tool**: nome, descrizione, endpoint e schema dei parametri. Esempio pronto in `examples/custom_tools.py`, prova manuale e gestione dei tool nella [guida Tool personalizzati](TOOL_PERSONALIZZATI.md). I tool selezionati entrano nella lista offerta al modello e le chiamate sono registrate nella run.

Nel nodo Server MCP scegliere **Aggiungi connessione MCP**, inserire nome, endpoint HTTP/HTTPS e token Bearer facoltativo, quindi **Salva connessione** e **Verifica strumenti MCP**. Sono supportati Streamable HTTP con protocollo 2025-11-25 (inizializzazione/sessione) o 2026-07-28 (discovery senza sessione), risposte JSON e SSE. Processi stdio, OAuth interattivo e richieste server verso il client non sono implementati.

Il token è cifrato nel workspace dell'account e non compare nel grafo o nell'export. La pipeline contiene solo l'ID della connessione. Il nodo permette una lista di strumenti consentiti e, inizialmente, solo strumenti dichiarati `readOnlyHint: true`. Gli altri richiedono l'opzione esplicita **Consenti anche strumenti che modificano dati**. Le annotazioni del server sono dichiarazioni del server, non una verifica del suo comportamento.

Timeout 30 secondi per richiesta, risposta limitata a 1 MiB, massimo 10 pagine di catalogo, nessun redirect o retry automatico. Discovery e chiamate MCP partecipano al limite globale di richieste, anche in caso di errore. Un catalogo paginato può consumare più richieste della previsione iniziale; il budget viene ricontrollato prima di ciascuna. Il costo riportato comprende OpenRouter; l'eventuale fatturazione del servizio MCP non viene misurata.

Specifiche: [Streamable HTTP 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports), [Streamable HTTP 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http).

## Esecuzione e verifiche

Modificare o validare il grafo non avvia inferenza. **Verifica strumenti MCP** contatta esplicitamente il server. **Esegui nodi Risposta** controlla il nodo Risposta classico; gli agenti intermedi o scelti come risultato rimangono attivi. Le chiamate ai modelli degli agenti passano da OpenRouter, con budget globale di richieste/token e limiti aggiuntivi per nodo.

Sono verificati 341 test nella suite completa. Coprono indici distinti, fonti delle run, preparazione locale al nodo, ReAct con strumenti, esclusione degli strumenti non collegati, router, revisione Self-RAG, limiti e trasporti MCP, compatibilità con GraphRAG e rewrite conversazionale. I tool personalizzati verificano schema, errori/timeout, budget, token e isolamento degli account. Le nuove verifiche confrontano ogni freccia con gli input/output del motore e controllano i rami inattivi, la selezione del risultato e MMR su indici indipendenti. La verifica browser copre anche l'evidenziazione del flusso reale e l'ispezione dei dati trasferiti, oltre a duplicazione, chunking, tool, ricerca delle categorie, export, rimozione/annullamento e mobile. Usa un account e servizi locali di prova, senza chiamate a modelli remoti.

## Decisioni, loop e osservabilità

Jev/Laya, Router facile/difficile con scelta del modello, Loop agentico con revisore, catalogo MCP/OAuth, trace in diretta e memoria per agente sono descritti in [DECISIONI_LOOP_MCP_TRACE.md](DECISIONI_LOOP_MCP_TRACE.md). I cicli agente/revisore avvengono nel nodo Loop agentico, con iterazioni e budget espliciti; il canvas esterno conserva il vincolo DAG.

Ricerca esaustiva dei parametri su dataset, proposta della configurazione e scheda tecnica portabile: [ESPERIMENTI_DATASET_EXPORT.md](ESPERIMENTI_DATASET_EXPORT.md).
