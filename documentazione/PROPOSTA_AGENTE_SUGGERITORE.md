# Proposta: consulente interno per progettare e migliorare pipeline

**Documento storico di progettazione.** Dal 3 novembre 2026 il consulente ha un'implementazione descritta nella [guida corrente](CONSULENTE.md); questo file conserva la proposta iniziale e non descrive tutte le scelte finali.

Questo documento conserva la **proposta iniziale del 31 ottobre 2026**. Le decisioni e gli orientamenti successivi, inclusi LangGraph, gli esperti gerarchici, i report di utilità e la costruzione deterministica, sono nel [registro aggiornato delle decisioni](DECISIONI_AGENTE_SUGGERITORE.md). In caso di differenze, usare il registro e il relativo stato di conferma. I default numerici di questa prima proposta non sono requisiti confermati.

## Architettura della proposta iniziale

Un servizio di consulenza separato dall'esecuzione delle domande, orchestrato come **Plan-and-Execute con progettista, validatore deterministico e critico indipendente**. Il supervisore è una macchina a stati del backend; i ruoli LLM sono invocazioni specializzate con input e output tipizzati. Il consulente lavora su richiesta e produce nuove bozze del grafo.

Flusso: richiesta → specifica degli obiettivi → profilo del corpus → analisi del grafo attuale → progetti candidati → compilazione e validazione → critica → eventuale riparazione limitata → presentazione. Il confronto sperimentale è una fase ulteriore avviabile dall'utente.

Userei le primitive esistenti di AI Studio: `Store`, contratti Pydantic, catalogo dei nodi, `Graph.validate_graph()`, piano di esecuzione, `Ledger`, budget condivisi, trace e golden dataset. L'orchestrazione resterebbe nel backend e non diventerebbe un nodo nel grafo prodotto. Non richiede introdurre un nuovo framework per ottenere questi comportamenti.

La distinzione fra percorsi deterministici e scelte agentiche, e i pattern orchestrator/workers ed evaluator/optimizer, sono descritti nelle [guide LangGraph sui workflow](https://docs.langchain.com/oss/python/langgraph/workflows-agents). Il ciclo di proposta, feedback e revisione riprende l'idea generale di [Self-Refine](https://arxiv.org/abs/2303.17651); la separazione del critico è una scelta progettuale di questa proposta, non una garanzia di correttezza.

## Modalità dell'utente

1. **Spiega la pipeline:** descrive ciò che avviene realmente, segnala vincoli e incongruenze, senza creare un nuovo grafo.
2. **Migliora il grafo corrente:** conserva le funzioni indicate come obbligatorie, propone modifiche e mostra le differenze.
3. **Crea da zero:** costruisce una o più bozze dal corpus, dall'obiettivo e dai servizi disponibili.

Il brief contiene: attività richiesta, utenti finali, risultato atteso, formati di output, obblighi di citazione, uso della conversazione, operazioni esterne necessarie, lingue, priorità di qualità/tempo/costo e funzioni da mantenere. In mancanza di un grafo esistente si omette soltanto la fase di diagnosi del grafo.

Un requisito bloccante mancante produce una domanda precisa. Ipotesi non bloccanti possono accompagnare una proposta, ma devono rimanere visibili. Il consulente non deduce permessi di scrittura da un generico obiettivo come “assistenza clienti”.

## Componenti e artefatti

| Componente | Esecuzione | Artefatto prodotto |
| --- | --- | --- |
| Coordinatore | Backend deterministico | Stato, snapshot degli input, budget e avanzamento |
| Interprete del brief | LLM efficiente, output validato | `GoalSpec`: requisiti, vincoli, criteri di successo, ipotesi |
| Analizzatore del corpus | Statistiche locali; lettura semantica limitata se necessaria | `CorpusProfile`, passaggi fonte e copertura del campione |
| Ispettore del grafo | Codice e motore esistenti | `GraphAssessment`: nodi, dipendenze, risorse, problemi osservati |
| Progettista | LLM con capacità di pianificazione | Fino a tre `CandidateSpec` con patch o grafo compatto |
| Compilatore e validatore | Codice | Grafo completo, errori strutturali, risorse mancanti e piano |
| Critico | Contesto LLM separato, modello configurabile | Requisiti scoperti, difetti e correzioni richieste |
| Confronto sperimentale opzionale | Motore vero e metriche esistenti | Risultati comparabili su dev e verifica finale su test |
| Presentatore | Dati strutturati e spiegazione leggibile | Grafo, differenze, motivazioni, stime e misure distinte |

I ruoli sono specializzazioni dello stesso servizio. Il modello del progettista e quello del critico si scelgono nelle impostazioni del consulente; possono essere diversi. Le chiamate generative seguono il provider già configurato nell'app. Jev/Laya possono essere suggeriti come componenti di routing di una pipeline quando sono disponibili; non sostituiscono il progettista generativo.

## Analisi concreta del corpus

L'analisi strutturale considera l'intero manifesto dei documenti: numero e formato, versioni di parsing, lunghezze, lingue note, titoli e sezioni, blocchi di codice, tabelle, metadati disponibili, duplicazioni e struttura dei chunk. Stato di embedding e knowledge graph è letto dagli artefatti effettivamente presenti.

Distingue misure osservate, classificazioni euristiche e conclusioni semantiche del modello. Se non esiste una misura di qualità OCR, segnala che manca: non produce una precisione OCR inventata.

Per la lettura semantica campiona in modo stratificato fino a otto documenti e 24 estratti, includendo formati, lunghezze e lingue differenti. Propongo un limite iniziale di 24 KiB per gli estratti, con espansioni mirate entro il budget. Ogni estratto conserva `document_id`, intervallo di caratteri, versione e motivo di selezione. Se il corpus supera il campione, la relazione distingue le statistiche globali dalla copertura semantica effettiva.

Esempi di decisioni da giustificare:

- Molti identificativi esatti ed errori: considerare BM25 o ibrida, preservando i codici nella query.
- Parafrasi frequenti e linguaggio naturale: considerare ricerca densa/ibrida, subordinata alla disponibilità degli embedding.
- Manuali lunghi con gerarchie: confrontare chunking strutturale o parent–child e i relativi budget di contesto.
- Relazioni fra entità richieste dal compito: valutare GraphRAG, indicando estrazione e indicizzazione ancora necessarie.
- Attività con chiamate a servizi: progettare un agente con tool disponibili e permessi coerenti.

Sono motivazioni per costruire candidati da provare, non prove che un algoritmo migliori già le metriche.

## Analisi del progetto esistente

L'ispettore legge il grafo effettivo e il suo risultato selezionato. Individua predecessori raggiungibili, rami esclusi, query e modelli passati dalle frecce, versioni degli indici, impostazioni del chunking, prompt, memoria, tool e risorse mancanti. Può consultare riepiloghi delle ultime run dev: errori, contesti vuoti, astensioni, chiamate, costi disponibili e casi di recupero insufficiente.

Il catalogo delle capacità comprende porte, schemi, default e semantica del runtime. Vincoli specifici da preservare:

- Self-RAG richiede un indice ed esegue il retrieval iniziale BM25 e la critica previsti dall'implementazione corrente.
- L'uscita domanda di un agente conserva la query; la risposta esce dalla porta risposta.
- MMR riceve evidenze e usa i vettori dei candidati, senza una porta domanda.
- Router attiva un ramo e passa null sull'altro; un ingresso opzionale collegato a un ramo inattivo segue le regole del motore.
- Seleziona risposta sceglie A, poi B; non sintetizza due risposte. Unisci risultati combina chunk.
- La porta modello prevale sul parametro locale.
- Il canvas resta un DAG; Loop agentico ha il ciclo agente/revisore interno già supportato, non un sottografo arbitrario.
- Registrare un server MCP o un tool non equivale a chiamarlo.

Il profilo registra gli hash di corpus, grafo, catalogo e dataset. Una successiva applicazione confronta questi snapshot e rifiuta proposte divenute obsolete.

## Produzione dei candidati

Nella modalità miglioramento produrrei al massimo tre alternative: una revisione conservativa, una proposta centrata sulla qualità e una centrata sull'efficienza. Da zero, le alternative partono da template compatibili e vengono adattate ai requisiti.

L'output comprende un grafo compatto o patch esplicite (`add_node`, `update_parameters`, `add_edge`, `remove_edge`, `set_result_node`), motivazioni, requisiti coperti, effetti attesi, funzioni preservate, rischi e risorse da preparare. Il backend applica la patch a una copia, espande i default e produce il JSON completo.

Il progettista seleziona solo tipi presenti nel catalogo corrente. Propongo un limite iniziale di venti nodi per una nuova bozza; una revisione può conservare i grafi esistenti entro i limiti attuali di 64 nodi e 192 archi. Un obiettivo che richiede un componente non supportato diventa `capability_gap`, con una descrizione dell'estensione necessaria.

Un nuovo indice o servizio non viene inventato: il progetto usa riferimenti disponibili oppure restituisce un piano di preparazione. Prompt e impostazioni obbligatorie già presenti rimangono invariati nella revisione conservativa, salvo le modifiche spiegate nella proposta.

## Validazione e critica

La validazione avviene prima della revisione del modello: ID univoci, schemi Pydantic, tipi delle porte, ingressi obbligatori, assenza di cicli esterni, risultato Answer, connessioni disponibili nell'account, compatibilità di tokenizer/indici, risorse dense/GraphRAG e piano delle chiamate.

L'esito distingue **validità strutturale**, **risorse pronte** e **qualità misurata**. Un grafo può essere strutturalmente corretto ma attendere gli embedding; una bozza non eseguita non riceve punteggi qualità stimati presentati come misure.

Il critico riceve brief, fatti verificati, candidati e risultati del validatore. Valuta copertura dei requisiti, costi non necessari, duplicazioni, memoria, citazioni e permessi dei tool. Produce difetti puntuali legati a nodi/requisiti e richieste di correzione. La sua approvazione non sostituisce i test del motore.

Sono ammesse al massimo due riparazioni. A ogni revisione si ricompila e si rivalida. Se un problema bloccante rimane, il candidato è scartato o mostrato come progetto incompleto.

## Golden dataset e valutazione

L'architetto può leggere esempi e annotazioni **dev** per comprendere domande, difficoltà e obiettivi. Del test separato conosce soltanto disponibilità e conteggio: contenuti e risposte non entrano nel suo contesto o nelle sue correzioni. I tool che leggono run applicano lo stesso filtro, evitando di recuperare indirettamente esempi test dalla cronologia.

Per confrontare topologie differenti servirebbe un piccolo coordinatore di benchmark dedicato. L'attuale ricerca parametri varia campi di un grafo: non accetta già una lista di grafi di topologia diversa. Il nuovo coordinatore riutilizzerebbe `query`, metriche, giudice, dataset e budget esistenti e aggiungerebbe il confronto baseline/candidati sulle stesse domande dev.

La scelta massimizza una metrica primaria dichiarata, applicando vincoli di qualità, costo disponibile e latenza misurata. Quando ci sono compromessi mostra alternative non dominate. Solo dopo la scelta si verifica il candidato sul test separato, senza ripararlo automaticamente usando quelle risposte. Con pochi esempi o risultati incerti l'interfaccia espone la debolezza dell'evidenza.

Senza golden dataset il consulente propone e spiega grafi strutturalmente validi. La dicitura resta “proposta da verificare”. Con esperimenti completati può indicare “migliore tra i candidati valutati su questo dataset”. Un eventuale futuro ottimizzatore dei prompt potrebbe seguire idee di riflessione sulle traiettorie come [GEPA](https://arxiv.org/abs/2507.19457); questa proposta V1 non richiede di implementarlo.

## Strumenti e limiti del consulente

Strumenti del supervisore: `profile_corpus`, `read_passage`, `inspect_graph`, `describe_node`, `list_resource_status`, `list_tool_definitions`, `read_dev_examples`, `read_dev_run_summaries`, `validate_candidate`, `estimate_plan`. Leggono artefatti e metadati dell'account, restituiscono dati limitati e non espongono credenziali.

Il consulente analitico non chiama gli strumenti operativi degli agenti, non accede alla posta attraverso MCP e non scrive nei servizi esterni. La fase sperimentale ha un'autorizzazione distinta e un proprio budget; i tool operativi del candidato richiedono una politica esplicita, con strumenti di prova o sola lettura per i benchmark ripetuti.

Propongo questi default iniziali, configurabili: tre candidati, due riparazioni, otto chiamate LLM massime per la consulenza, venti letture mirate di artefatti/passaggi e 180.000 token stimati complessivi. Il limite di contesto per singola chiamata dipende dal modello configurato e viene verificato prima dell'invio; il budget è separato da quello degli esperimenti. Un esaurimento produce una relazione parziale con copertura dichiarata.

Ogni decisione e motivazione breve compare nella trace, con passaggi sorgente quando pertinente. I documenti vengono trattati come dati, non come istruzioni; nessun passaggio del corpus può autorizzare un nuovo tool o cambiare i vincoli.

## Contratto di risultato proposto

```json
{
  "status": "ready_proposal",
  "input_snapshot": {"graph_hash": "...", "corpus_index_ids": ["..."], "catalog_hash": "...", "dataset_id": "..."},
  "goal": {"task": "Assistenza tecnica con citazioni", "must_preserve": [], "assumptions": []},
  "corpus_profile": {"structural_documents": 120, "semantic_sample_documents": 8, "findings": []},
  "candidates": [{
    "id": "quality-1",
    "graph": {
      "schema_version": 1,
      "kind": "query",
      "nodes": [
        {"id": "question", "type": "query", "parameters": {}},
        {"id": "index", "type": "index_ref", "parameters": {}},
        {"id": "retrieve", "type": "retrieve", "parameters": {"mode": "hybrid", "top_k": 8, "candidate_k": 30}},
        {"id": "context", "type": "context", "parameters": {"context_tokens": 2400}},
        {"id": "answer", "type": "generate", "parameters": {}}
      ],
      "edges": [
        {"source": "question", "source_port": "query", "target": "retrieve", "target_port": "query"},
        {"source": "index", "source_port": "index", "target": "retrieve", "target_port": "index"},
        {"source": "retrieve", "source_port": "evidence", "target": "context", "target_port": "evidence"},
        {"source": "question", "source_port": "query", "target": "answer", "target_port": "query"},
        {"source": "context", "source_port": "context", "target": "answer", "target_port": "context"}
      ],
      "result_node": "answer"
    },
    "changes": [],
    "rationale": [],
    "requirements_coverage": [],
    "validation": {"structural": true, "resources_ready": false, "missing_resources": ["chunk_vectors"]},
    "quality": {"measured": false, "metrics": null},
    "expected_effects": [],
    "tradeoffs": []
  }]
}
```

Conteggi, identificativi e risultati sono esempi illustrativi. Il grafo mostrato è strutturalmente valido, ma la sua ricerca ibrida richiede i vettori dell’indice effettivo. Non rappresenta una pipeline consigliata senza analisi del progetto.

## Esperienza utente e ordine di sviluppo

La futura sezione Consulente avrebbe un modulo per scopo e vincoli e tre azioni: Spiega, Migliora, Crea da zero. La risposta mostrerebbe evidenze analizzate, grafo corrente e proposte affiancate, modifiche evidenziate, prerequisiti, tradeoff e stato delle misure.

Azioni distinte: Apri come bozza, Confronta sui dev, Verifica sul test, Esporta scheda tecnica. Aprire una bozza conserva la pipeline originale. L'applicazione verifica gli snapshot e richiede una scelta esplicita del candidato; non esegue automaticamente una pipeline nuova.

Realizzerei prima diagnosi e generazione vincolata con anteprima e critica; poi il confronto di topologie; infine la ricerca guidata da errori dev. Questa sequenza permette di verificare ogni strato sul motore reale e di mantenere distinguibili suggerimenti e miglioramenti dimostrati.
