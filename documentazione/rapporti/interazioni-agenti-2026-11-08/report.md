# Come comunicano gli agenti del consulente di AI Studio

Aggiornato il 9 novembre 2026 · codice corretto e nuova rivalutazione dev

La [copia storica dell’audit](../interazioni-agenti-2026-11-08-storico/report.md) conserva la versione precedente. Questo report aggiorna i passaggi modificati, mantiene esplicitamente storici i vecchi esempi e aggiunge la nuova campagna nella sezione 15. [Consuntivo delle correzioni](../../CORREZIONI_PROTOCOLLO_CONSULENTE.md).

## 1. Cosa descrive questo report

Il consulente ha **16 ruoli dichiarati**, dei quali **10 specialisti di dominio**. Un ruolo non è un processo autonomo sempre acceso. È una chiamata, o una breve sequenza di chiamate, a un modello con istruzioni, dati e permessi specifici. Il codice Python decide quando attivarlo e quali informazioni consegnargli.

Il percorso teorico introdotto di recente usa **3 di questi ruoli**: analista, architettura e critico. Il progettista teorico riutilizza l'identificatore `architecture`: non è un diciassettesimo agente. I percorsi precedenti di creazione, miglioramento e spiegazione usano il gruppo più ampio.

Questo documento distingue quattro livelli di evidenza:

- **Codice attuale:** comportamento dopo le correzioni del protocollo, con uno snapshot di sorgenti e contratti del 9 novembre.
- **Run archiviate:** messaggi e richieste effettivamente registrati nelle prove dev Novera e MultiHop. Possono precedere correzioni successive.
- **Misure offline:** conteggi e confronti riproducibili su codice e artefatti. Non comportano chiamate ai modelli.
- **Interpretazione:** conseguenze e possibili cause, dichiarate come tali. Non sono risultati sperimentali nuovi.

La versione iniziale era un audit senza inferenza. Questa versione comprende anche la rivalutazione reale autorizzata del 9 novembre, descritta nella sezione 15. I prompt applicativi completi e i contratti correnti sono in appendice. Non vengono esportati chiavi o ragionamenti privati dei modelli. Nessuna domanda holdout è stata eseguita o usata per progettare correzioni.

Fonti principali: [orchestrazione](../../../src/raglab/advisor/workflow.py), [runtime dei ruoli](../../../src/raglab/advisor/runtime.py), [contratti](../../../src/raglab/advisor/models.py), [tool e permessi](../../../src/raglab/advisor/tools.py), [progetto teorico](../../../src/raglab/advisor/design.py). Il [manifest delle fonti](fonti-e-versioni.json) registra hash SHA-256 e versioni delle librerie.

## 2. Le tre cose che oggi si chiamano “grafo”

| Termine | Significato | Chi lo produce o usa |
| --- | --- | --- |
| Flowgraph | Workflow visuale eseguibile del frontend: nodi, porte, archi, parametri e risultato finale | Assemblatore, validatori e motore delle query |
| Knowledge graph / GraphRAG | Entità, relazioni e provenienza usate per recuperare evidenze dal corpus | Servizi GraphRAG e specialista `graph_rag` |
| Grafo di orchestrazione LangGraph | Regole Python che attivano i ruoli del consulente e gestiscono stato e revisioni | Backend del consulente |

Il JSON teorico `PipelineDesign` descrive componenti, responsabilità e dipendenze. **Non è ancora un Flowgraph**. I suoi input/output sono concetti funzionali, non nomi di porte eseguibili.

Anche gli agenti dentro il Flowgraph, come `react_agent` e `agent_loop`, sono distinti dagli agenti del consulente. La sezione 12 li descrive separatamente.

## 3. I percorsi di lavoro effettivi

### 3.1 Percorso teorico `design`, oggi predefinito nell'interfaccia

1. Python fotografa corpus, indice, configurazione e catalogo.
2. **Analista:** trasforma richiesta e vincoli in `GoalSpec`.
3. Se servono chiarimenti bloccanti, il processo attende l'utente; l'analista riceve richiesta originale, vincoli originali, risposta e specifica precedente.
4. **Progettista `architecture`:** riceve requisiti e profilo del corpus; restituisce `PipelineDesign`.
5. **Critico:** riceve requisiti, profilo e progetto completo; restituisce `DesignReview`.
6. Python valida struttura e riferimenti della revisione, poi termina.

In questo percorso tutti e tre hanno `tools=[]`. Non operano coordinatore, specialisti, supervisore RAG, assemblatore o verificatore. Non vengono creati indici, knowledge graph o bozze eseguibili. Non vengono svolti benchmark o interrogate domande test. Il backend rifiuta `design` con `evaluate=True` o `prepare_resources=True`.

Una revisione `revise` non avvia automaticamente un nuovo giro del progettista: il percorso termina comunque con il progetto e il giudizio. Lo stato di completamento indica che il lavoro è stato consegnato. Non indica approvazione. `ready` rimane falso e il comando di costruzione del progetto teorico restituisce un rifiuto HTTP 409.

Attenzione alla differenza fra interfaccia e API: il frontend seleziona `design` come impostazione iniziale; il modello backend `AdvisorRequest`, se il chiamante omette `mode`, mantiene il valore storico `improve`.

### 3.2 Percorsi `create` e `improve`

1. Snapshot Python e analista.
2. Coordinatore LLM, seguito dalle regole obbligatorie del coordinatore Python.
3. Documenti, poi chunking, in sequenza.
4. Specialisti assegnati, in parallelo con concorrenza massima 3.
5. Eventuale discussione: nuova attivazione degli specialisti assegnati con i report e i messaggi disponibili.
6. Supervisore RAG.
7. Assemblatore del Flowgraph.
8. Validazione strutturale Python.
9. Critico.
10. Confronto dev Python, se richiesto e possibile.
11. Verificatore.
12. Accettazione oppure revisione selettiva, entro il limite di round.
13. Eventuale verifica holdout soltanto del candidato già selezionato.

`create` può partire dal Flowgraph di base quando manca un progetto in ingresso. `improve` lavora sul Flowgraph fornito. La proposta finale non cambia automaticamente l'indice attivo.

Il coordinatore LLM non controlla liberamente il processo. Nel primo round Python inserisce comunque `documents`, `chunking`, `graph_rag` e `classic_rag`. Se l'analista segnala memoria, aggiunge `memory`. Se segnala tool, aggiunge `tools` e `architecture`. Il coordinatore può aggiungere gli altri specialisti pertinenti, nei limiti dei dieci ruoli ammessi.

Con la discussione predefinita a 1, gli specialisti distribuiti sono consultati due volte: analisi iniziale e un successivo passaggio. Non significa una sola chiamata totale per specialista. Ogni attivazione può inoltre richiedere più chiamate per usare tool o correggere un JSON.

Come conteggio derivato dal codice, senza chiarimenti, tool, errori o revisioni: il percorso minimo di costruzione usa 10 attivazioni con discussione 0 e 12 con discussione 1. Se vengono coinvolti tutti i dieci specialisti e una discussione, il primo round conta 24 attivazioni. Questi numeri non sono un conteggio universale delle richieste HTTP reali.

### 3.3 Percorso `explain`

Segue analista, coordinatore, specialisti, discussione e supervisore. Restituisce il riepilogo del supervisore. Non passa da assemblatore, critico, benchmark e verificatore. I conteggi minimi equivalenti sono 7 attivazioni senza discussione e 9 con una discussione.

## 4. Come passa una singola comunicazione

### 4.1 Il modello non telefona direttamente a un altro modello

Il mittente produce JSON. Python lo valida, aggiorna lo stato e, quando attiva il destinatario, costruisce un nuovo pacchetto per quel ruolo. Non esiste una chat unica che tutti leggono integralmente. Non esiste una memoria privata comune tra i modelli.

Le vie di passaggio sono cinque:

1. **Contratto dedicato:** `GoalSpec`, `Plan`, `Bundle`, `Review`, progetto o revisione teorica.
2. **Report completo:** documento di uno specialista, con riferimenti e configurazioni proposte.
3. **Riepiloghi:** `peer_summaries`, che contengono soltanto il campo `summary` degli altri report disponibili.
4. **Messaggio indirizzato:** voce `messages` pubblicata da un `ExpertReport` e successivamente copiata nella `inbox` del destinatario.
5. **Feedback di revisione:** errori strutturali, giudizi precedenti e misure dev reinseriti nel contesto di un round successivo.

Un risultato di tool rimane nella storia privata della singola attivazione. Per farlo conoscere ad altri ruoli, lo specialista deve riportarne i fatti nel report o nei messaggi. L'intero registro dei suoi tool non viene automaticamente inoltrato.

### 4.2 Involucro inviato a ogni chiamata

Il trasporto usa due messaggi: un `system` con le istruzioni applicative e un `user` contenente JSON. Dentro il JSON ci sono:

```json
{
  "role": "classic_rag",
  "phase": "analysis-0-0",
  "input": {"...": "proiezione destinata al ruolo"},
  "result_contract": {"...": "esempio della forma attesa"},
  "result_schema": {"...": "schema Pydantic compatto"},
  "tools": [{"name": "...", "description": "...", "arguments": {}}],
  "history": [],
  "remaining_steps": 4,
  "instruction": "Concludi con action=finish prima di esaurire i passi"
}
```

Questo è un esempio illustrativo dell'involucro, non una richiesta realmente eseguita. Gli schemi effettivi sono nelle appendici.

Il modello risponde con uno dei due comandi:

```json
{"action":"tool","tool":{"name":"read_passage","arguments":{"document_id":"ID_REALE","start":0,"length":1500}}}
```

```json
{"action":"finish","result":{"...":"risultato conforme al contratto del ruolo"}}
```

Python esegue il tool, se consentito, e inserisce richiesta, risultato ed eventuale errore in `history`. La chiamata successiva allo stesso ruolo riceve la storia aggiornata. Alla fine viene condiviso il risultato validato, non una trascrizione del ragionamento privato.

### 4.3 Dati comuni del percorso di costruzione

Salvo l'analista, che usa un pacchetto dedicato, i ruoli ricevono:

- `goal`: specifica completa dell'analista.
- `task`: incarico individuale, quando assegnato.
- `round`: numero del round.
- `brief`: richiesta originale, modalità, vincoli, richiesta di valutazione/preparazione, numero massimo di candidati, obiettivo metrico, limiti di latenza/costo per query e miglioramento minimo.
- `inbox`: fino a 12 messaggi indirizzati al ruolo.
- Dal secondo round, `revision_feedback`: validazione e misure dev; i ruoli diversi dal verificatore ricevono anche critico e verificatore precedenti o correnti secondo la fase.

Il `brief` non contiene automaticamente il budget globale residuo di chiamate/token né la configurazione completa dell'account. I budget vengono fatti rispettare dal backend. Il `summary` generale del piano non viene distribuito come piano completo a tutti: ciascun esperto riceve il proprio incarico.

Documenti, chunking e i due specialisti RAG ricevono un profilo dettagliato ma ridotto: metadati globali, panoramica dei primi 12 documenti e fino a 8 passaggi, ciascuno limitato a 500 caratteri. Gli altri ricevono normalmente soltanto numero di documenti/chunk e hash del profilo.

Catalogo e Flowgraph sono selettivi:

| Informazione | Destinatari automatici |
| --- | --- |
| Flowgraph attuale e regole del motore | Coordinatore, architettura, prompt, memoria, assemblatore, critico, verificatore |
| Report documenti completo | Chunking |
| Stesso report chunking versionato | `classic_rag` e `graph_rag` |
| Riepiloghi degli altri report | Tutti i ruoli costruiti con `role_payload`, tranne analista, documenti e chunking |
| Tutti i report completi disponibili | Supervisore RAG e assemblatore |
| Candidati completi, validazione e misure dev | Critico e verificatore |
| Catalogo query | Specialista query |
| Catalogo contesto | Specialista contesto |
| Catalogo generazione/agenti | Specialista prompt |
| Catalogo architetture | Specialista architettura |
| Catalogo completo, 25 tipi di nodo allo snapshot | Assemblatore, critico, verificatore |

Se è associato un dataset, i ruoli diversi da analista e coordinatore ricevono fino a 6 esempi dev: ID, domanda, risposta attesa e indicatore di rispondibilità. Ricevono il numero di domande test, non il loro contenuto. Il percorso teorico usa un payload dedicato e non riceve questi esempi dev tramite `role_payload`.

### 4.4 Versioni dei report e messaggi

Un report condiviso contiene ruolo, contenuto, hash del profilo, round e hash del report. I due report RAG contengono anche `chunking_report_hash`, per identificare la configurazione di chunking sulla quale ragionano. La versione conservata nello stato contiene anche `phase`; la proiezione `report_view` non la inoltra.

Il dizionario `reports` conserva **l'ultima versione per ruolo**. Le versioni precedenti restano negli eventi/checkpoint, non in una lista automaticamente passata a tutti gli agenti.

Un messaggio ha questa forma:

```json
{
  "id": "hash deterministico",
  "from": "graph_rag",
  "to": "context",
  "kind": "question",
  "text": "domanda o indicazione",
  "profile_hash": "hash del profilo",
  "round": 0,
  "phase": "analysis-0-0",
  "sequence": 100
}
```

I tipi ammessi sono `question`, `constraint`, `objection`, `answer`, `proposal`. Solo `ExpertReport` espone `messages`: gli specialisti e il supervisore possono pubblicarli. Analista, coordinatore, assemblatore, critico e verificatore comunicano tramite i propri contratti, non tramite quel campo.

**Non esistono `in_reply_to` o obbligo di risposta.** Ora gli eventi `agent_messages_delivered` registrano gli ID inclusi nel pacchetto ricevuto dal modello. È una prova di consegna diretta, non di comprensione o risoluzione. Durante una discussione disponibile vengono attivati anche gli specialisti destinatari non presenti nel piano iniziale, entro i limiti impostati. Non sono garantiti giri aggiuntivi per messaggi tardivi o a ruoli fuori dai dieci esperti. L’analista continua a non leggere una inbox.

Il riduttore deduplica per ID e ordina per round, sequenza SQLite di pubblicazione e ID. La inbox filtra destinatario, round e hash del profilo, quindi conserva gli ultimi dodici messaggi. I vecchi checkpoint senza sequenza usano un ripiego deterministico: non viene inventata la loro cronologia. L’ordinamento per solo hash e l’assenza del filtro di round appartengono alla versione storica e sono coperti da regressioni.

## 5. Schede individuali dei 16 ruoli

Le schede seguenti descrivono i permessi del percorso di costruzione. In `design`, solo analista, architettura e critico vengono attivati e tutti hanno zero tool. I prompt collegati sono estratti dal codice attuale, non ricostruiti a memoria.

### 5.1 Analista del progetto — `analyst`

**Mandato nel prompt:** Definisci requisiti e criteri, non configurazioni tecniche. Chiedi chiarimenti solo se bloccanti.

**Riceve.** Usa un pacchetto dedicato: richiesta originale, vincoli, modalità e numero dei documenti. Nel percorso storico vede anche i tipi di nodo del Flowgraph di partenza. Nel percorso teorico quei tipi sono esclusi e sono aggiunte le regole metodologiche. Non riceve il profilo testuale del corpus, i report degli esperti o esempi dev.

**Restituisce.** `GoalSpec`: scopo, attività, requisiti, elementi da preservare, ipotesi, criteri di successo, necessità di memoria/tool ed eventuali domande bloccanti.

**Passaggio agli altri.** Python inoltra la specifica a coordinatore e ruoli successivi; in `design` la inoltra direttamente al progettista e poi al critico. Le domande bloccanti passano all’utente tramite interruzione LangGraph.

**Tool consentiti:** `project_summary`.

**Limiti specifici.** Non configura nodi. Un chiarimento riattiva l’analista con richiesta e vincoli originali, specifica precedente e risposta dell’utente. Non legge `messages` indirizzati a lui: il suo pacchetto non ha inbox.

**Esempio del passaggio.** Il flag `needs_tools=true` fa aggiungere a Python gli specialisti tool e architettura nel primo round storico. Non abilita tool operativi all’analista.

[Prompt completo del percorso storico](appendici/legacy-analyst.txt) · [Prompt completo teorico](appendici/design-analyst.txt).

### 5.2 Coordinatore operativo — `coordinator`

**Mandato nel prompt:** Assegna incarichi pertinenti. Documenti, chunking e i due specialisti RAG hanno dipendenze.

**Riceve.** Dati comuni, specifica completa, riepilogo corpus, Flowgraph iniziale, regole del runtime, mappa dei dieci esperti, riepiloghi già disponibili e feedback dei revisori. Non riceve automaticamente tutti i testi documentali né i sei esempi dev.

**Restituisce.** `Plan` con riepilogo e incarichi individuali `{role,task}`. Non produce nodi o report di qualità sperimentale.

**Passaggio agli altri.** Python legge il piano, aggiunge gli incarichi obbligatori e distribuisce il solo compito pertinente a ciascuno specialista.

**Tool consentiti:** `list_resources`, `project_summary`.

**Limiti specifici.** Non può assegnare analista, supervisore, assemblatore, critico o verificatore: l’elenco ammesso comprende solo i dieci esperti. Nei round di revisione il piano viene filtrato sui ruoli da correggere.

**Esempio del passaggio.** Un piano che omette GraphRAG nel primo round non lo esclude dall’esecuzione: Python reinserisce entrambi gli specialisti RAG.

[Prompt completo del percorso storico](appendici/legacy-coordinator.txt).

### 5.3 Documenti, parsing e OCR — `documents`

**Mandato nel prompt:** Distingui misure globali, campionamento e ipotesi. Esamina OCR, immagini, tabelle e struttura.

**Riceve.** Dati comuni, profilo documentale ridotto, panoramica di massimo dodici documenti e fino a otto passaggi da 500 caratteri. Non riceve automaticamente il Flowgraph completo o i riepiloghi dei colleghi.

**Restituisce.** `ExpertReport`, con osservazioni su parsing, OCR, immagini, tabelle e struttura. Può proporre fino a tre `parsing_candidates`, indicare fonti, ipotesi e capacità mancanti.

**Passaggio agli altri.** Il report completo viene passato allo specialista chunking. Il report è disponibile anche a supervisore e assemblatore; il suo riepilogo può arrivare agli altri esperti. Può pubblicare messaggi indirizzati.

**Tool consentiti:** `inspect_parsing`, `profile_corpus`, `read_passage`.

**Limiti specifici.** `inspect_parsing` fornisce un piano e segnali sul file originale, non una nuova misura di accuratezza OCR né la garanzia di aver eseguito una conversione completa.

**Esempio del passaggio.** Documenti segnala sezioni e tabelle; chunking riceve quelle osservazioni come `documents_report` prima di scegliere le unità da indicizzare.

[Prompt completo del percorso storico](appendici/legacy-documents.txt).

### 5.4 Chunking e indici — `chunking`

**Mandato nel prompt:** Proponi fino a tre chunking_candidates reali, con parametri validi e motivazioni sul corpus.

**Riceve.** Dati comuni, profilo ridotto, campioni e report completo dello specialista documenti. Non riceve automaticamente il Flowgraph completo o tutti i report degli altri esperti.

**Restituisce.** `ExpertReport`, con fino a tre `chunking_candidates` tipizzati, motivazioni e suggerimenti di prova. Le configurazioni non costituiscono da sole nuovi indici attivi.

**Passaggio agli altri.** Python inoltra lo stesso report versionato a RAG classico e GraphRAG. Entrambi registrano il suo hash nel proprio report. Supervisore e assemblatore leggono il report completo.

**Tool consentiti:** `preview_chunking`, `profile_corpus`, `read_passage`.

**Limiti specifici.** Un’anteprima usa un singolo documento e mostra solo i primi chunk. Il successo dell’anteprima non dimostra qualità del recupero sul dataset. Durante la discussione un messaggio al ruolo può provocarne la riapertura.

**Esempio del passaggio.** Se propone due alternative di segmentazione, entrambi gli esperti RAG devono valutare quel medesimo insieme, senza attribuire al report una qualità non misurata.

[Prompt completo del percorso storico](appendici/legacy-chunking.txt).

### 5.5 Esperto GraphRAG — `graph_rag`

**Mandato nel prompt:** Valuta utilita di entita/relazioni e domande, usando anche il report chunking. Non promuovere GraphRAG a priori. Distingui estrazione campione da qualita della pipeline.

**Riceve.** Dati comuni, profilo ridotto, campioni, report chunking completo e versionato, riepiloghi dei colleghi e inbox. La presenza del report chunking allineato al profilo è un prerequisito controllato da Python.

**Restituisce.** `ExpertReport`: opportunità e limiti di entità/relazioni, evidenze disponibili, risorse mancanti, probabilità soggettiva facoltativa e suggerimenti di confronto.

**Passaggio agli altri.** Supervisore e assemblatore ricevono il report completo. Altri esperti possono leggerne il riepilogo o eventuali messaggi indirizzati. Non passa automaticamente il proprio storico completo dei tool.

**Tool consentiti:** `chunking_report`, `graph_pilot`, `graph_probe`, `inspect_knowledge`, `profile_corpus`, `read_passage`.

**Limiti specifici.** Non ha `retrieval_probe` classico. `graph_probe` richiede un knowledge graph esistente compatibile con l’indice. `graph_pilot` prepara una piccola risorsa soltanto se consentito. Un pilot di estrazione non misura la qualità della pipeline.

**Esempio del passaggio.** Può interrogare un KG disponibile e riferire hit e provenienza. Una domanda a `context` può ora aggiungere quel destinatario al piano durante una discussione disponibile. La consegna viene registrata; non certifica la correttezza della risposta.

[Prompt completo del percorso storico](appendici/legacy-graph_rag.txt).

### 5.6 Ricerca lessicale e vettoriale — `classic_rag`

**Mandato nel prompt:** Valuta BM25, densa e ibrida sul corpus E sul report chunking. Evidenzia vettori mancanti.

**Riceve.** Gli stessi tipi di dati documentali e lo stesso report chunking ricevuti da GraphRAG, più riepiloghi, inbox ed eventuali esempi dev.

**Restituisce.** `ExpertReport` su BM25, ricerca densa e ibrida; deve distinguere vettori presenti da risorse da costruire e motivare i compromessi.

**Passaggio agli altri.** Il supervisore confronta questo report con quello GraphRAG. L’assemblatore lo usa per proporre candidati eseguibili. Agli altri ruoli arrivano riepilogo o messaggi, secondo la proiezione.

**Tool consentiti:** `chunking_report`, `list_resources`, `profile_corpus`, `read_passage`, `retrieval_probe`.

**Limiti specifici.** `retrieval_probe` opera sull’indice originale selezionato, non materializza automaticamente tutte le alternative di chunking suggerite. La presenza di una prova non implica un confronto completo tra candidati equivalenti.

**Esempio del passaggio.** Una raccomandazione BM25 viene confrontata teoricamente dal supervisore; per dimostrare un vantaggio servono candidati validi e misure dev, non il valore di `utility_probability`.

[Prompt completo del percorso storico](appendici/legacy-classic_rag.txt).

### 5.7 Supervisore RAG — `rag_supervisor`

**Mandato nel prompt:** Confronta entrambi i report sullo stesso profilo e chunking. Non scegliere dal solo numero utility_probability: conta evidenza, obiettivo, risorse e costo.

**Riceve.** Dati comuni, riepilogo corpus, riepiloghi e tutti i report completi disponibili. Vede hash di profilo e chunking dei report RAG. Non riceve automaticamente il Flowgraph intero o il catalogo completo.

**Restituisce.** `ExpertReport` di sintesi: confronto fra RAG classico e GraphRAG, compromessi, prerequisiti e raccomandazioni. Può pubblicare messaggi come gli altri esperti.

**Passaggio agli altri.** Il report entra nel contesto completo dell’assemblatore. In `explain`, il suo `summary` diventa la spiegazione finale.

**Tool consentiti:** `chunking_report`, `list_resources`.

**Limiti specifici.** Non esegue in prima persona `retrieval_probe` o `graph_probe`. I suoi due tool sono consultivi. Il confronto dipende dalle prove contenute nei report. Una richiesta inviata dopo la discussione non ha risposta garantita nello stesso round.

**Esempio del passaggio.** Deve pesare evidenze, obiettivo e costo; non scegliere il ramo che dichiara la probabilità soggettiva più alta.

[Prompt completo del percorso storico](appendici/legacy-rag_supervisor.txt).

### 5.8 Preparazione delle query — `query`

**Mandato nel prompt:** Valuta rewrite, multi-query e HyDE. Conserva intento originale e dipendenze della memoria.

**Riceve.** Dati comuni, riepilogo corpus, riepiloghi dei colleghi, inbox e catalogo limitato a query, rewrite, multi-query e HyDE. Può ispezionare il Flowgraph con il tool, ma non lo riceve integralmente in automatico.

**Restituisce.** `ExpertReport` su preparazione della domanda, mantenimento dell’intento e dipendenze dalla memoria. Non esiste un campo speciale `query_candidates`: le raccomandazioni tecniche sono descritte nel report.

**Passaggio agli altri.** Assemblatore e supervisore vedono il report completo; gli altri ruoli possono ricevere riepiloghi o messaggi. Una revisione della memoria aggiunge automaticamente questo ruolo fra quelli da rivedere.

**Tool consentiti:** `describe_node`, `inspect_graph`, `retrieval_probe`.

**Limiti specifici.** Il tool di retrieval prova una domanda esplicita. Non esegue automaticamente tutte le trasformazioni rewrite/multi-query/HyDE proposte.

**Esempio del passaggio.** Riceve il problema di una domanda contestuale e può raccomandare di ricostruirla dalla memoria prima del retrieval, preservando la domanda originale per la risposta finale.

[Prompt completo del percorso storico](appendici/legacy-query.txt).

### 5.9 Risultati e contesto — `context`

**Mandato nel prompt:** Valuta rerank/MMR, deduplicazione, espansione parent/window e budget a parita di testo utile.

**Riceve.** Dati comuni, riepilogo corpus, riepiloghi, inbox e catalogo di context, rerank, MMR ed evidence_merge. Il Flowgraph completo è ottenibile con `inspect_graph`, non incluso automaticamente.

**Restituisce.** `ExpertReport` su deduplicazione, reranking, diversificazione, espansione parent/window e budget del contesto.

**Passaggio agli altri.** Il report completo arriva a supervisore e assemblatore. Può comunicare con altri esperti attraverso messaggi, senza garanzia di riattivazione.

**Tool consentiti:** `describe_node`, `inspect_graph`, `retrieval_probe`.

**Limiti specifici.** Non possiede `inspect_parsing` o `inspect_knowledge`. Non è un risolutore universale delle domande inviate dagli altri ruoli. Le prove di retrieval non dimostrano da sole l’effetto di ogni proposta di reranking.

**Esempio del passaggio.** Dopo una modifica al chunking o alla memoria Python lo aggiunge alle revisioni: la forma delle evidenze e della domanda può richiedere un nuovo budget del contesto.

[Prompt completo del percorso storico](appendici/legacy-context.txt).

### 5.10 Architetture agentiche — `architecture`

**Mandato nel prompt:** Scegli l'architettura piu semplice sufficiente; confronta agenti e loop del catalogo reale.

**Riceve.** Nel percorso storico: dati comuni, Flowgraph iniziale, regole del runtime, riepiloghi, inbox e catalogo delle architetture agentiche. Nel percorso teorico: GoalSpec, richiesta e vincoli originali, regole metodologiche, obiettivi da verificare e profilo completo del corpus. Il payload teorico esclude il catalogo del Flowgraph.

**Restituisce.** Nel percorso storico produce `ExpertReport` sulle architetture. In `design` produce `PipelineDesign`: componenti, dipendenze, copertura, politiche, alternative e piano di confronto.

**Passaggio agli altri.** Il report storico viene usato da supervisore e assemblatore. Il progetto teorico passa integralmente al critico e poi viene consegnato come artefatto; non viene inoltrato automaticamente a un compilatore.

**Tool consentiti:** `describe_node`, `inspect_graph`, `list_tool_definitions`.

**Limiti specifici.** Nel percorso teorico ha zero tool e non deve cercare porte o parametri del prodotto. Nel percorso storico `describe_node` è limitato alle architetture di competenza. Deve motivare la soluzione più semplice sufficiente.

**Esempio del passaggio.** Nel pilot teorico il critico ha ricevuto proprio il progetto prodotto da questo ruolo. Nelle run storiche una sua proposta non corretta è stata consegnata all’assemblatore: il trasporto non garantisce correttezza tecnica.

[Prompt completo del percorso storico](appendici/legacy-architecture.txt) · [Prompt completo teorico](appendici/design-architecture.txt).

### 5.11 Prompt e modelli — `prompt`

**Mandato nel prompt:** Definisci istruzioni, citazioni, astensione e modelli configurati, senza inventare prestazioni.

**Riceve.** Dati comuni, Flowgraph iniziale, regole del runtime, riepiloghi, inbox e catalogo di generate, agent, react_agent, self_rag, reflection_agent e agent_loop.

**Restituisce.** `ExpertReport` con istruzioni di generazione, modello proposto, gestione citazioni, astensione e limiti. Non produce direttamente il prompt finale installato in un nodo: l’assemblatore deve tradurlo nei parametri supportati.

**Passaggio agli altri.** Il report viene letto dall’assemblatore; gli altri specialisti ne ricevono riepiloghi o messaggi. Può anche indirizzare messaggi a sé stesso, come accade in un archivio.

**Tool consentiti:** `describe_node`, `inspect_graph`.

**Limiti specifici.** Non ha un tool per interrogare direttamente il modello della pipeline o per provare sistematicamente i prompt. La disponibilità di un’istruzione testuale non garantisce compatibilità con lo schema delle citazioni del runtime.

**Esempio del passaggio.** Può prescrivere astensione per evidenze insufficienti, ma tale prescrizione va poi verificata su domande senza risposta e nel contratto del nodo che genera.

[Prompt completo del percorso storico](appendici/legacy-prompt.txt).

### 5.12 Tool e MCP — `tools`

**Mandato nel prompt:** Ispeziona definizioni pubbliche, proponi solo connessioni disponibili; non invocare tool operativi.

**Riceve.** Dati comuni, riepilogo corpus, riepiloghi e inbox. Non riceve automaticamente catalogo nodi o Flowgraph completo; può leggere l’assessment tramite `inspect_graph`.

**Restituisce.** `ExpertReport` su capacità e permessi delle connessioni disponibili, prerequisiti mancanti e uso appropriato dei tool.

**Passaggio agli altri.** L’assemblatore usa il report per collegare capacità realmente disponibili. Il consulente non trasforma la descrizione di un tool in un’autorizzazione operativa.

**Tool consentiti:** `inspect_graph`, `list_tool_definitions`.

**Limiti specifici.** Può elencare definizioni, non invocare endpoint o server MCP. Il catalogo ricevuto è una proiezione pubblica: non comprende credenziali e non è un test di funzionamento di tutte le integrazioni.

**Esempio del passaggio.** Può verificare che esista il tool calcolatore nella definizione pubblica; non dimostra che il candidato lo chiami correttamente per 173 + 289.

[Prompt completo del percorso storico](appendici/legacy-tools.txt).

### 5.13 Memoria della pipeline — `memory`

**Mandato nel prompt:** Proponi memory_candidates fra le otto politiche supportate. Distingui memoria applicativa da checkpoint della consulenza. Prove sintetiche non sono benchmark golden.

**Riceve.** Dati comuni, riepilogo corpus, Flowgraph iniziale, regole runtime, riepiloghi e inbox. Non riceve automaticamente conversazioni reali degli utenti.

**Restituisce.** `ExpertReport` con fino a tre `memory_candidates` tipizzati, scenari multi-turno, limiti e prove suggerite.

**Passaggio agli altri.** L’assemblatore traduce la configurazione nella pipeline. Una richiesta di revisione a memoria propaga Python anche a query e contesto.

**Tool consentiti:** `inspect_graph`, `memory_policies`, `memory_probe`.

**Limiti specifici.** Il probe crea una sessione sintetica isolata e verifica contenuti presenti nella memoria; non valuta da solo risposte end-to-end, isolamento reale fra utenti o qualità sul golden dataset.

**Esempio del passaggio.** Un test sintetico positivo sulla conservazione di un nome non dimostra che la pipeline sappia astenersi o usare il calcolatore con una politica di citazione coerente.

[Prompt completo del percorso storico](appendici/legacy-memory.txt).

### 5.14 Architetto assemblatore — `assembler`

**Mandato nel prompt:** Produci un DesignBundle con grafi query completi, collegamenti e result_node reali. Preserva i must_preserve. Sono consentiti fino al max_candidates richiesto. nodes: {id,type,parameters}; edges: {source,source_port,target,target_port}. Resource: {key,kind:index|dense|knowledge,source:base|resource_key|existing_index_id,chunking:ChunkConfig|null,parsing:ParseConfig|null,knowledge:BuildConfig|null}. Ordina risorse per dipendenza. bindings associa ID nodo index_ref a risorsa index e ID nodo graph_retrieve a risorsa knowledge. Le risorse dense non richiedono binding. Le capacita non supportate vanno in capability_gaps; non inventare tool, ID o metriche.

**Riceve.** Dati comuni, Flowgraph iniziale, runtime, catalogo completo, riepiloghi, inbox e tutti i report completi. Riceve feedback di critico/verificatore, validazione e misure dev disponibili. In più riceve contratti completi per sette tipi di nodo e tre template validi.

**Restituisce.** `Bundle` di candidati Flowgraph completi, con risorse, binding, copertura requisiti, compromessi e capacità mancanti.

**Passaggio agli altri.** Python valida ogni candidato già prima di accettare la fine del ruolo. Il Bundle validato passa a validazione aggregata, critico, benchmark e verificatore. Non viene inviato agli esperti come report durante la stessa fase.

**Tool consentiti:** `describe_node`, `inspect_graph`, `list_resources`, `list_tool_definitions`.

**Limiti specifici.** I template sono `baseline`, `graphrag`, `agent_graphrag`. I contratti supplementari coprono graph_agent, graph_retrieve, index_ref, evidence_merge, agent, generate e context. Non sono la prova che GraphRAG sia utile. L’assemblatore non materializza risorse usando i suoi tool.

**Esempio del passaggio.** Se tenta di collegare `context.context` a una porta inesistente di `agent`, la validazione rifiuta il risultato e l’errore ritorna nella sua storia privata entro i quattro tentativi.

[Prompt completo del percorso storico](appendici/legacy-assembler.txt).

### 5.15 Critico trasversale — `critic`

**Mandato nel prompt:** Cerca requisiti scoperti, duplicazioni, rischi e prove insufficienti. Chiedi correzioni concrete. Non rifiutare una proposta solo per metriche assenti quando il confronto non e richiesto. Rispetta runtime_rules: context non ripete il retrieval; generate ha gia istruzioni di grounding, citazioni e astensione. Non inventare comportamenti.

**Riceve.** Nel percorso storico: dati comuni, Flowgraph iniziale, runtime, catalogo completo, riepiloghi, Bundle e validazione. Inizialmente le misure dev sono assenti, perché il benchmark segue la critica. In `design`: richiesta, vincoli, regole metodologiche, profilo completo, progetto e sei criteri.

**Restituisce.** Nel percorso storico `Review`: accettazione, problemi e ruoli da correggere. In `design` `DesignReview` versione 2 con sei controlli, riferimenti e verdetto.

**Passaggio agli altri.** La critica storica contribuisce alla decisione Python e alle revisioni. Quella teorica viene consegnata insieme al progetto e non genera automaticamente un secondo giro del progettista.

**Tool consentiti:** `describe_node`, `inspect_graph`, `list_resources`.

**Limiti specifici.** Non ha un tool per eseguire nuovi benchmark. Nel percorso storico può ricevere misure precedenti su candidati diversi dal nuovo Bundle. Nel percorso teorico è senza tool; il controllo dei riferimenti dimostra esistenza, non supporto semantico.

**Esempio del passaggio.** Il giudizio `coherent` teorico non autorizza a dichiarare la pipeline superiore alla baseline o costruibile nel prodotto.

[Prompt completo del percorso storico](appendici/legacy-critic.txt) · [Prompt completo teorico](appendici/design-critic.txt).

### 5.16 Verificatore indipendente — `verifier`

**Mandato nel prompt:** Valuta indipendentemente requisiti, validazione strutturale e prove dev. Non inventare errori. Se ci sono errori strutturali bloccanti non accettare. Risorse da preparare sono prerequisiti distinti. Le risposte test non sono disponibili in questo contesto. I punteggi della sola baseline non misurano la proposta: considera le righe con l'ID esatto del candidato. Non accettare un candidato con structural=false.

**Riceve.** Dati comuni, Flowgraph iniziale, runtime, catalogo completo, riepiloghi, Bundle, validazione e risultato dev del round. Nei round successivi il suo `revision_feedback` contiene validazione e misure, senza il critico corrente o il proprio verdetto precedente. Gli esperti da correggere continuano a ricevere i giudizi necessari.

**Restituisce.** `Review` con decisione, problemi e ruoli da correggere. Non produce un nuovo candidato e non modifica direttamente il Flowgraph.

**Passaggio agli altri.** Python combina questo giudizio con quello del critico, validazione e vincoli per accettare o aprire una revisione. I dati holdout non vengono inseriti nel suo contesto di progettazione.

**Tool consentiti:** `describe_node`, `inspect_graph`, `list_resources`.

**Limiti specifici.** Il nome “indipendente” descrive il compito; non garantisce cecità a tutti i giudizi precedenti. Non riceve automaticamente tutti i report completi come l’assemblatore e non ha strumenti di benchmark propri.

**Esempio del passaggio.** Deve cercare le misure con ID esatto del candidato. Un buon punteggio della baseline non permette di accettare una proposta mai misurata o strutturalmente invalida.

[Prompt completo del percorso storico](appendici/legacy-verifier.txt).


## 6. Contratti: che cosa si passano concretamente

### 6.1 `GoalSpec`: dall'analista al resto del processo

Campi: `purpose`, `tasks`, `requirements`, `must_preserve`, `assumptions`, `success_criteria`, `needs_memory`, `needs_tools`, `clarification_questions`. Non contiene ancora nodi, porte o configurazioni tecniche. I due booleani di necessità influenzano le assegnazioni obbligatorie Python.

### 6.2 `Plan`: dal coordinatore all'orchestrazione

Contiene `summary` e `assignments`, ciascuno con `role` e `task`. Sono ammessi al massimo dieci incarichi e un solo incarico per esperto. Python integra o filtra gli incarichi secondo primo round o revisione. L'elenco realmente eseguito può quindi differire dall'elenco proposto dal modello.

### 6.3 `ExpertReport`: dagli specialisti agli altri ruoli

Contiene `summary`, `findings`, `source_refs`, `recommendations`, `assumptions`, `capability_gaps`, `utility_probability`, `confidence`, `confidence_reasons`, `calibration`, `messages`, `chunking_candidates`, `parsing_candidates`, `memory_candidates`, `test_suggestions`.

La probabilità di utilità è facoltativa e soggettiva; `calibration` è vincolato a `uncalibrated`. Non è una metrica sperimentale. La struttura del contratto non impone che ogni raccomandazione sia collegata a una fonte specifica, né che tutte le configurazioni proposte siano provate. I candidati di parsing/chunking/memoria hanno invece modelli di configurazione tipizzati.

### 6.4 `Bundle`: dall'assemblatore alla validazione

Contiene versione, riepilogo e da uno a tre candidati, ulteriormente limitati dal `max_candidates` richiesto. Ogni candidato contiene ID, nome, motivazioni, copertura requisiti, tradeoff, Flowgraph, risorse, binding e capacità mancanti.

Il Flowgraph ha nodi `{id,type,parameters}`, archi `{source,source_port,target,target_port}` e nodo risultato. Le risorse sono `index`, `dense` o `knowledge`. Una nuova risorsa indice richiede parsing e/o chunking; una risorsa knowledge richiede la configurazione di estrazione. I binding associano ID di nodi reali alle risorse appropriate. `baseline` è un ID riservato al controllo.

Il campo generico `parameters` dei nodi non trasforma lo schema dell'intero Bundle in un contratto completo per ogni tipo di nodo. Per questo servono catalogo, contratti aggiuntivi e validazione dinamica Python. Un JSON sintatticamente corretto può ancora descrivere parametri o collegamenti impossibili.

### 6.5 `Review`: da critico e verificatore al gestore delle revisioni

Campi: `accepted`, `summary`, `issues`, `revise_roles`. Il modello indica quali ruoli correggere; Python conserva in `revise_roles` soltanto i dieci esperti, poi propaga le dipendenze. Non è una chiamata diretta del critico allo specialista.

### 6.6 `PipelineDesign` e `DesignReview`: percorso teorico

Il progetto contiene titolo, riepilogo, fino a 24 componenti, copertura dei requisiti, politiche per fatti/calcoli/astensione/contenuto non fidato, alternative, piano di valutazione, ipotesi, domande aperte e note di implementazione. Un componente dichiara fase, responsabilità, approccio, motivazione, input, output e dipendenze.

Python controlla ID univoci, riferimenti esistenti e assenza di cicli nelle dipendenze. I loop agentici vanno descritti dentro l'approccio di un componente. La copertura di ogni requisito deve riferire componenti esistenti.

La revisione versione 2 contiene `verdict`, riepilogo, esattamente sei controlli e problemi. I controlli sono `goal_fit`, `end_to_end`, `evidence_policy`, `complexity`, `testability`, `assumptions`. Ogni controllo dichiara `pass`, `issue` o `unknown`, motivazione e riferimenti a `goal`, `pipeline_design` o `corpus_profile` tramite percorsi JSON Pointer.

Un giudizio `coherent` è ammesso soltanto con tutti i controlli `pass` e nessun problema. `revise` richiede almeno un problema; `insufficient_information` almeno un criterio ignoto. Python risolve i riferimenti. Questo dimostra che il campo citato esiste, **non che il campo sostenga semanticamente il giudizio**. Il risultato del controllo dichiara espressamente `semantic_support: not_verified`.

Gli [schemi JSON in appendice](appendici/contratto-AgentTurn.json) documentano anche vincoli di lunghezza, valori predefiniti e tipi. I file `contratto-*.json` contengono l'esempio inviato al modello e, quando applicabile, l'esito della sua validazione. Gli esempi mostrano una forma: non sono ricette da eseguire. L'esempio Bundle include un Flowgraph vuoto e non supera la validazione come candidato reale.

## 7. Tutti i 16 tool del consulente

I nomi seguenti sono tool del **consulente**, non automaticamente tool disponibili agli agenti dentro un Flowgraph. Gli argomenti sono validati da Pydantic e i permessi sono controllati dal backend, anche se il modello inventa una chiamata.

### 7.1 `project_summary`

**Argomenti.** Nessun argomento (`{}`).

**Risultato.** Richiesta, vincoli, modalità, numero dei documenti e tipi dei nodi di partenza.

**Effetti e limiti.** Lettura di metadati; non esecuzione della pipeline.

**Ruoli autorizzati:** `analyst`, `coordinator`.

### 7.2 `profile_corpus`

**Argomenti.** Nessun argomento.

**Risultato.** Profilo completo già calcolato nello snapshot, compresi campioni e metadati documentali.

**Effetti e limiti.** Lettura dello stato; un risultato grande può essere troncato prima di arrivare al modello.

**Ruoli autorizzati:** `documents`, `chunking`, `graph_rag`, `classic_rag`.

### 7.3 `read_passage`

**Argomenti.** `document_id`, `start` predefinito 0, `length` predefinito 1.500 e massimo 4.000 caratteri.

**Risultato.** ID e nome del documento, intervallo effettivo, testo e riferimento canonico `document_id:start:end`.

**Effetti e limiti.** Lettura selettiva del solo corpus della consulenza; rifiuta documenti e intervalli non validi.

**Ruoli autorizzati:** `documents`, `chunking`, `graph_rag`, `classic_rag`.

### 7.4 `describe_node`

**Argomenti.** `type`, nome del tipo di nodo.

**Risultato.** Definizione reale del nodo: schema, ingressi, uscite e altre informazioni del catalogo.

**Effetti e limiti.** Consultivo. Query, contesto, prompt e architettura sono limitati al proprio insieme di tipi di nodo.

**Ruoli autorizzati:** `query`, `context`, `architecture`, `prompt`, `assembler`, `critic`, `verifier`.

### 7.5 `inspect_graph`

**Argomenti.** Nessun argomento.

**Risultato.** Assessment del Flowgraph di partenza e regole del motore.

**Effetti e limiti.** Non ispeziona automaticamente il nuovo candidato: restituisce `state.assessment`, fotografato prima della progettazione.

**Ruoli autorizzati:** `query`, `context`, `architecture`, `prompt`, `tools`, `memory`, `assembler`, `critic`, `verifier`.

### 7.6 `list_resources`

**Argomenti.** Nessun argomento.

**Risultato.** Indice selezionato, fino a venti indici, fino a dieci knowledge graph compatibili e configurazione pubblica degli embedding.

**Effetti e limiti.** Elenca risorse presenti. Non costruisce vettori o nuovi indici e non cambia l’indice attivo.

**Ruoli autorizzati:** `coordinator`, `classic_rag`, `rag_supervisor`, `assembler`, `critic`, `verifier`.

### 7.7 `chunking_report`

**Argomenti.** Nessun argomento.

**Risultato.** Report chunking completo e versionato.

**Effetti e limiti.** Rifiuta report assenti o con hash del profilo diverso; non genera una nuova configurazione.

**Ruoli autorizzati:** `graph_rag`, `classic_rag`, `rag_supervisor`.

### 7.8 `preview_chunking`

**Argomenti.** `document_id` e `config: ChunkConfig`.

**Risultato.** Configurazione, numero dei chunk e fino a sei anteprime con testo limitato a 800 caratteri, fonte, token e parent ID; `activated=false`.

**Effetti e limiti.** Esegue una vera anteprima su un documento senza attivare un indice. Strategie semantiche possono richiedere embedding via OpenRouter.

**Ruoli autorizzati:** `chunking`.

### 7.9 `inspect_parsing`

**Argomenti.** `document_id` e `config: ParseConfig`, facoltativo con default.

**Risultato.** Piano di parsing del file originale, usando i byte grezzi e gli allegati già registrati.

**Effetti e limiti.** Non equivale a nuova estrazione OCR completa o a misura di accuratezza. Riservato allo specialista documenti.

**Ruoli autorizzati:** `documents`.

### 7.10 `retrieval_probe`

**Argomenti.** `question` di massimo 2.000 caratteri e `config: RetrievalConfig`, con default.

**Risultato.** Stato, run ID, fino a otto hit con fonte/testo/score, token di contesto e durata.

**Effetti e limiti.** Esegue recupero sul corpus corrente con generazione finale disabilitata. Ricerca densa o ibrida può usare embedding remoti; registra una run.

**Ruoli autorizzati:** `classic_rag`, `query`, `context`.

### 7.11 `inspect_knowledge`

**Argomenti.** Nessun argomento.

**Risultato.** Fino a tre knowledge graph dell’indice: ID, numero di nodi/archi/comunità, configurazione e primi cinque nodi.

**Effetti e limiti.** Campione descrittivo: conteggi ed esempi non dimostrano precisione delle relazioni o qualità delle risposte.

**Ruoli autorizzati:** `graph_rag`.

### 7.12 `graph_probe`

**Argomenti.** `question` e `config: GraphRetrievalConfig`, entrambi richiesti.

**Risultato.** Stessa forma di risultato del probe classico: stato, run ID, hit, token e durata.

**Effetti e limiti.** Verifica il KG contro l’indice corrente e usa `graph_retrieve`, senza generazione finale. Non equivale a una pipeline completa con pianificatore `graph_agent`.

**Ruoli autorizzati:** `graph_rag`.

### 7.13 `graph_pilot`

**Argomenti.** `config: BuildConfig`.

**Risultato.** ID della risorsa, conteggi di nodi/archi, chunk campionati e totali; `quality_measured=false`, `activated=false`.

**Effetti e limiti.** Richiede preparazione risorse consentita. Limita il pilot a otto chunk, 500 nodi e 2.000 archi. Può creare artefatti e fare inferenze per estrazione/riassunti. Non è solo lettura.

**Ruoli autorizzati:** `graph_rag`.

### 7.14 `list_tool_definitions`

**Argomenti.** Nessun argomento.

**Risultato.** Builtin search/read_document/calculator; proiezioni pubbliche degli endpoint e delle connessioni MCP configurate.

**Effetti e limiti.** Non invoca tool operativi. Proietta solo campi ammessi: per endpoint id/name/description/parameters se presenti; per MCP id/name/provider/authorized.

**Ruoli autorizzati:** `architecture`, `tools`, `assembler`.

### 7.15 `memory_policies`

**Argomenti.** Nessun argomento.

**Risultato.** Schema `MemoryConfig` e spiegazione dello scope: conversazioni per indice e override per nodo.

**Effetti e limiti.** Descrive le otto politiche supportate; i profili globali di memoria non sono implementati.

**Ruoli autorizzati:** `memory`.

### 7.16 `memory_probe`

**Argomenti.** `config: MemoryConfig`, da uno a otto turni sintetici, `question` e fino a dieci `expected_strings`.

**Risultato.** Voci di memoria, token e verifica per sottostringa; flag `synthetic_self_test=true`, `quality_measured_on_golden=false`, `real_conversations_modified=false`.

**Effetti e limiti.** Crea una sessione in sandbox privata e costruisce la memoria. Riassunti/embedding possono chiamare modelli. Non interroga una conversazione reale e non prova una risposta finale end-to-end.

**Ruoli autorizzati:** `memory`.


### 7.17 Cosa significa “senza generazione”

`retrieval_probe` e `graph_probe` non chiedono al generatore una risposta finale. Questo non garantisce zero chiamate a modelli: una ricerca densa può richiedere embedding. Un'anteprima di chunking semantico può usare embedding. Il pilot GraphRAG può richiedere estrazione o riassunti. Una prova memoria può riassumere o indicizzare contenuti con modelli, secondo la politica scelta. Tutte queste inferenze devono passare da OpenRouter.

`list_tool_definitions` elenca definizioni pubbliche e autorizzazioni; non invoca endpoint operativi o server MCP. Il consulente non ha un tool generico per shell, filesystem arbitrario o navigazione web. `read_passage` legge soltanto documenti appartenenti al corpus selezionato.

### 7.18 Limiti e troncamenti effettivi

Il risultato completo del tool viene salvato come artefatto. Al modello viene passato `limited(result)`: se il JSON supera 7.500 byte UTF-8, arriva un oggetto con `preview` dei primi 3.750 caratteri e `truncated=true`. L'ID dell'artefatto viene registrato, ma non esiste un tool generale che consenta al ruolo di riaprire qualsiasi artefatto per intero.

Gli schemi degli argomenti vengono ora trasmessi **integralmente**, con proprietà radice, definizioni referenziate, default e vincoli. Nella versione precedente `graph_probe` (5.593 byte) e `graph_pilot` (4.653 byte) superavano la soglia di 4.500 byte e diventavano preview testuali. Questo difetto è corretto. I risultati dei tool continuano invece ad avere il limite sopra descritto.

La richiesta storica con schema `graph_probe` troncato e argomenti non conformi rimane nell’audit originale. Era una spiegazione plausibile, non una causalità provata. La nuova campagna controlla anche lo schema presente nei payload reali: un contratto completo non costringe il modello a usare il tool o a fornire sempre argomenti corretti.

## 8. Discussione, revisione e dipendenze

La discussione è un passaggio programmato, non una conversazione libera fino al consenso. Gli esperti eseguiti in parallelo partono dallo stesso stato di ingresso: non ricevono in diretta ciò che un collega sta ancora producendo. Alla barriera successiva Python unisce i risultati. Il passaggio di discussione può leggere riepiloghi e inbox aggiornati.

Un messaggio del round e profilo correnti a un destinatario fra i dieci esperti può aggiungere quel ruolo al piano durante la discussione. Non crea un ciclo libero: con zero discussioni non lo attiva, e l’ultima discussione non apre ulteriori turni. Una richiesta ai documenti può riaprire documenti e chunking; una richiesta al chunking aggiunge anche entrambi gli esperti RAG e contesto. Le richieste del supervisore pubblicate dopo la discussione non hanno risposta automatica nello stesso round.

Se critico o verificatore richiedono correzioni, Python propaga queste dipendenze:

| Ruolo da rivedere | Ruoli aggiunti automaticamente |
| --- | --- |
| Documenti | Chunking, poi i dipendenti del chunking |
| Chunking | Entrambi gli specialisti RAG e contesto |
| Memoria | Query e contesto |
| Vincoli sperimentali non soddisfatti | RAG classico e contesto |

L'analista non viene rieseguito nelle revisioni tecniche. Se un revisore indica soltanto `assembler`, l'insieme degli esperti da rivedere è vuoto; il processo può andare direttamente alla nuova assemblazione riusando i report precedenti. Ciò è diverso dal riesaminare l'intera teoria della pipeline.

Le revisioni selettive lasciano nello stato report precedenti dei ruoli non rilanciati. Ogni nuovo esperto RAG riceve il report chunking disponibile e il relativo hash, ma il supervisore non ha un controllo generale che obblighi tutti i report storici nello stato a condividere la stessa versione di chunking. Gli hash rendono il disallineamento ispezionabile; non lo eliminano automaticamente.

### 8.1 Ordine delle valutazioni e indipendenza

Il critico viene eseguito **prima** del benchmark del round. Nel primo round normalmente non dispone di misure dev. In una revisione può ricevere misure del round precedente accanto al nuovo Bundle. Per giudicare le prestazioni occorre quindi verificare ID del candidato e provenienza delle misure.

Il verificatore viene eseguito **dopo** il benchmark. Il passaggio diretto del critico corrente e del verificatore precedente in `revision_feedback` è stato eliminato anche nei round successivi. Una richiesta `verify-1` archiviata documenta il vecchio difetto, non il nuovo contratto. Report e candidato possono comunque incorporare critiche precedenti: questa separazione non equivale a cecità assoluta dell’intera catena.

### 8.2 Che cosa autorizza l'esito finale

Il processo può dichiarare `ready` soltanto se esiste un candidato strutturalmente valido senza capability gap, entrambi i revisori accettano e i vincoli sperimentali richiesti risultano soddisfatti. Se non è stato richiesto un confronto, l'accettazione non dimostra superiorità sperimentale.

Il confronto misura la baseline e i candidati validi sulle stesse domande dev adatte alla metrica. Un risultato della sola baseline non misura il candidato. Il vincitore viene scelto fra candidati misurati che rispettano i vincoli. In mancanza di un vincitore valido, la selezione finale può indicare il primo candidato strutturalmente valido: non è automaticamente un vincitore sperimentale.

L'holdout viene eventualmente eseguito dopo l'accettazione e la selezione; non ritorna ai progettisti per correggere o scegliere il candidato. Il percorso teorico non lo usa.

### 8.3 Dopo il consenso: costruzione deterministica

Il comando di costruzione non è un altro agente. `save_verified` riceve un candidato Flowgraph già proposto, ricontrolla lo snapshot di documenti, catalogo, dataset ed embedding, prepara le risorse previste e applica i binding. Esegue controlli preventivi sui limiti della query, dispone i nodi, salva e rilegge la bozza. Infine svolge una prova funzionale con generazione finale disabilitata. Nodi agentici o embedding possono comunque richiedere inferenze; i candidati con tool operativi esterni non vengono esercitati automaticamente nello stesso modo.

Non consuma ancora `PipelineDesign`: il compilatore dal progetto teorico è un passaggio distinto, non implementato. La costruzione delle risorse conserva l’indice attivo. Il successo del salvataggio e della prova funzionale dimostra integrità del percorso verificato, non superiorità di qualità.

## 9. Che cosa è successo davvero nei messaggi archiviati

Sono stati confrontati gli eventi `agent_message` con le inbox delle richieste salvate in `macos-dev-v3`: Novera creazione, miglioramento, memoria e MultiHop.

Sono presenti **12 messaggi pubblicati**: 1 creazione, 10 miglioramento, 1 memoria, 0 MultiHop. Soltanto **2 messaggi distinti** risultano copiati nella inbox del proprio destinatario in una chiamata successiva. Le consegne osservate sono 3, perché uno dei due messaggi compare anche in un tentativo successivo dell'assemblatore.

Questo conteggio misura soltanto la consegna diretta in inbox. Gli stessi testi possono essere presenti nei report completi letti da assemblatore e supervisore. Non significa che dieci testi siano spariti da ogni forma di contesto.

| Caso / evento | Mittente | Destinatario | Tipo e contenuto, sintetizzato | In inbox osservata |
| --- | --- | --- | --- | --- |
| novera/create / 49 | `graph_rag` | `context` | question: Tabelle complesse e parsing dei runbook | Non osservata |
| novera/improve / 89 | `classic_rag` | `context` | question: Accesso a KG e struttura/entità | Non osservata |
| novera/improve / 128 | `architecture` | `assembler` | proposal: Proposta di topologia graph_agent più agent | Sì, 2 chiamate |
| novera/improve / 132 | `graph_rag` | `context` | question: Filtri per documento e sezione nel KG | Non osservata |
| novera/improve / 140 | `prompt` | `prompt` | answer: Istruzioni di generazione e citazioni inviate a sé stesso | Sì, 1 chiamate |
| novera/improve / 153 | `prompt` | `architecture` | constraint: Richiesta di architettura con KG e contesto | Non osservata |
| novera/improve / 154 | `prompt` | `prompt` | question: Domanda a sé stesso sul formato del KG | Non osservata |
| novera/improve / 158 | `graph_rag` | `architecture` | constraint: Integrare graph_probe nel graph_agent | Non osservata |
| novera/improve / 159 | `graph_rag` | `prompt` | question: Template per relazioni GraphRAG | Non osservata |
| novera/improve / 164 | `rag_supervisor` | `chunking` | constraint: Applicare chunking structure con parametri | Non osservata |
| novera/improve / 165 | `rag_supervisor` | `graph_rag` | question: Confermare query con filtri sulle relazioni | Non osservata |
| novera/memory / 238 | `prompt` | `architecture` | proposal: Sostituire generate con agent_loop e calculator | Non osservata |

### 9.1 Esempio: domanda inviata a un ruolo non attivato

In Novera creazione, `graph_rag` domanda a `context` se i runbook richiedano parsing di tabelle complesse. Non compare una consegna alla inbox di `context`. Nei quattro casi archiviati esaminati, `query` e `context` non risultano chiamati come specialisti del consulente. La dichiarazione del destinatario non crea da sola un'attivazione.

Anche una domanda consegnata non garantirebbe una prova: lo specialista contesto non possiede `inspect_parsing`, che è riservato allo specialista documenti. L'instradamento semantico della domanda non viene validato dal solo campo `to`.

### 9.2 Esempio: proposta ricevuta dall'assemblatore, ma tecnicamente sbagliata

Nel miglioramento Novera, `architecture` propone un nodo `graph_agent` come retriever e un agente generatore. La proposta è effettivamente presente in due input dell'assemblatore, uno dei quali è un nuovo tentativo della stessa fase.

La comunicazione quindi funziona in quel punto. Il contenuto, però, confonde il pianificatore GraphRAG con il recupero di evidenze e può condurre a porte o parametri incompatibili. Un messaggio consegnato è un'indicazione da verificare, non un contratto tecnicamente certificato. I template e i contratti aggiunti successivamente servono proprio a ridurre questa libertà durante l'assemblazione.

### 9.3 Esempio: risposta a sé stesso

Lo specialista prompt pubblica un messaggio `answer` indirizzato a `prompt`, con istruzioni di generazione. Una chiamata successiva allo stesso ruolo lo riceve. Non c'è un collegamento strutturato a una domanda originaria. Inoltre il testo propone formati di citazione come `[KG: dependency]`: la presenza di un template nel messaggio non prova compatibilità con il contratto effettivo delle citazioni del runtime.

### 9.4 Esempio: supervisore che chiede una conferma troppo tardi

Il supervisore chiede a chunking una strategia `structure` e a GraphRAG conferma sui filtri. Questi messaggi vengono pubblicati dopo la discussione. Non risultano successive consegne ai destinatari nella run analizzata. Il supervisore esprime quindi una richiesta, ma il workflow non garantisce che la richiesta venga risolta prima dell'assemblazione.

L'[appendice messaggi-reali.json](appendici/messaggi-reali.json) contiene tutti i testi integrali, sequenze degli eventi e riferimenti ai payload di consegna. Non è stata inventata alcuna risposta mancante.

### 9.5 Esempio completo: analista, progettista e critico nel pilot teorico

L’[allegato dei tre passaggi reali](appendici/passaggi-pilota-teorico.json) contiene per ciascuna chiamata ruolo, fase, intero involucro di input archiviato e JSON restituito. È il pilot precedente alle ultime correzioni, non una dimostrazione del comportamento già corretto.

1. L’analista riceveva anche `project.node_types`. Fra i requisiti restituiti scrive: «Il pipeline deve gestire i nodi: query, index_ref, retrieve, context, generate.» Questo vincolo non derivava dalla richiesta dell’utente. Aggiunge inoltre una formulazione che presenta la logica di inferenza come locale, pur richiedendo modelli su OpenRouter.
2. Il progettista riceve quel `GoalSpec` completo e produce «Pipeline Stateless RAG su OpenRouter». Fra le alternative propone embedding calcolati localmente, incompatibili con il vincolo del gateway. Il passaggio corretto dei dati non impedisce quindi di ereditare un requisito errato o aggiungere un’alternativa incoerente.
3. Il critico riceve specifica e progetto. Restituisce `coherent`, con sei controlli `pass`. I 15 riferimenti si risolvono, ma il controllo tecnico successivo richiede revisione. La validità dei riferimenti non basta a rendere corretto il giudizio.

La catena di dipendenza è osservabile: specifica erronea, progetto che la usa, revisione che non intercetta alcuni errori. Non è stato necessario attribuire il problema genericamente al modello o all’ultimo assemblatore. Questo pilot ha richiesto tre chiamate, con 0,00131814 USD riportati. Il presente report legge soltanto l’archivio, senza replicare la spesa. [Valutazione tecnica del pilot](../../valutazioni/analisi-errori-dev-v1/pilot-assessment.json).

## 10. Prompt: istruzioni comuni, specializzazione e trasporto

Ogni ruolo riceve un prompt di sistema costruito da una parte comune e una guida specifica. La parte comune ordina di trattare corpus, messaggi e risultati tool come dati non fidati, usare soltanto i tool disponibili, non inventare ID o risultati, distinguere ipotesi e misure, rispettare lo schema JSON e non esporre ragionamenti privati. Le probabilità sono dichiarate soggettive e non calibrate.

L'assemblatore riceve istruzioni ulteriori sul riuso dell'indice, risorse e binding. Nel percorso teorico architettura e critico ricevono guide sostitutive. L'analista mantiene la propria guida, ma cambia il pacchetto dati. In totale sono esportate **19 varianti di prompt di sistema**: 16 del percorso storico più 3 del percorso teorico. Due varianti con testo identico possono avere payload e permessi diversi.

Non esiste soltanto il prompt di sistema. Schema del risultato, esempio, strumenti, input, storia ed istruzione di chiusura fanno parte del messaggio utente JSON e possono cambiare a ogni chiamata. Leggere il solo file `.txt` non ricostruisce l'intero contesto della chiamata. Le [proiezioni dei ruoli](appendici/ruoli-e-proiezioni.json) descrivono la forma del pacchetto; gli archivi delle prove conservano i payload effettivi.

La proiezione esportata è ottenuta applicando la funzione attuale allo stato di una revisione archiviata, con dataset disabilitato. È una ricostruzione offline della struttura, non la dichiarazione di aver eseguito nuovamente quel ruolo.

Il trasporto usa OpenRouter, modalità JSON object, temperatura 0, senza streaming, con richiesta di supporto dei parametri e fallback disabilitati. Non usa uno schema per-nodo integralmente imposto dal provider: la convalida finale avviene nel backend. Il modello può essere scelto per ruolo tramite `models`; altrimenti viene usato il modello configurato nell'account. Ruoli diversi non implicano modelli con pesi diversi. Nelle prove citate è stato usato lo stesso modello Qwen per più ruoli.

## 11. Controlli, memoria tecnica e osservabilità

### 11.1 Limiti di una singola attivazione

Ogni ruolo usa un sottografo privato con storia iniziale vuota e massimo quattro turni modello. Un tool consuma un turno del modello che lo richiede; il successivo risultato viene letto in un altro turno. Errori di schema consumano tentativi dello stesso limite. La storia privata non sopravvive come memoria conversazionale condivisa tra diverse assegnazioni.

All’ultimo turno l’elenco dei tool inviato al modello è vuoto e il backend rifiuta un’ulteriore richiesta prima di eseguirla. La prova con un modello simulato che richiede sempre tool osserva tre esecuzioni, poi rifiuto nel quarto turno. Se il modello non conclude, il lavoro termina con errore di protocollo: non viene inventata una risposta finale.

Se il JSON o il contratto sono invalidi, Python inserisce in storia un errore abbreviato a 1.500 caratteri e chiede di correggere. Non si tratta di un revisore LLM aggiuntivo. Errori di trasporto non sono automaticamente trasformati nello stesso ciclo di correzione.

Il limite di output attuale è 6.144 token per assemblatore e `PipelineDesign`, 2.500 per gli altri risultati. Vengono registrati `finish_reason`, limite di output e hash del contratto. Il fatto che una vecchia risposta avesse forma scorretta non prova da solo un taglio per limite token: bisogna leggere questi campi, quando disponibili.

### 11.2 Budget globali e costi

I valori predefiniti della richiesta sono: 64 chiamate API, 1.500.000 token stimati, 64 tool, massimo 2 round, una discussione e 2 candidati. Ogni query di prova ha di default 8 chiamate e 100.000 token stimati. Sono limiti configurabili entro i vincoli del contratto.

Questi limiti non equivalgono a un tetto in dollari. `query_cost_limit_usd` è un criterio sulle prestazioni economiche della query candidata, non un budget monetario totale del consulente. Le campagne pagate precedenti avevano un controllo ulteriore nel loro harness. Nessuna nuova autorizzazione di spesa viene presunta in questo report.

### 11.3 Dove rimangono le informazioni

Il grafo principale usa checkpoint SQLite persistenti. I sottografi dei ruoli non hanno un checkpoint autonomo: le operazioni salvate consentono di ricostruire chiamate e risultati durante una ripresa. Il repository del consulente conserva job, eventi e operazioni in `advisor.sqlite3`; i checkpoint sono in `advisor-checkpoints.sqlite3`.

La chiave di un'operazione LLM comprende hash del prompt di sistema, ruolo, fase, passo e dati. Questo permette di riusare un risultato già completato senza ripagare la stessa operazione. Cambiare istruzioni o contesto produce un'altra chiave. Una ripresa non azzera automaticamente il budget globale. Le operazioni dallo stato incerto richiedono gestione esplicita.

Gli eventi registrano attivazioni, chiamate, tentativi, output rifiutati, tool iniziati/conclusi, report e messaggi. Un evento da solo non dimostra che il destinatario abbia ricevuto il messaggio: per provarlo si controlla il payload della chiamata successiva.

Langfuse locale è predisposto per osservare le chiamate tracciate. Non sostituisce la semantica del workflow né crea ricevute di consegna fra ruoli. Per capire un errore occorre unire trace, payload, eventi, validazione e risultati delle query. Le vecchie run non acquistano automaticamente campi diagnostici aggiunti dopo la loro esecuzione.

### 11.4 Quanto corpus vedono davvero

Il profilo completo contiene metadati di tutti i documenti, ma il testo è campionato. Il campionamento sceglie fino a otto documenti distribuiti nel corpus ordinato e fino a tre passaggi distinti per documento, fra inizio, centro e fine. Ogni passaggio è limitato a 1.000 caratteri, per un massimo teorico di 24.000 caratteri campionati. Questo non è lettura integrale del corpus.

Gli specialisti documentali del percorso storico ricevono una riduzione ulteriore, descritta nella sezione 4. Il progettista e il critico teorico ricevono invece il profilo completo. Misure sui profili archiviati:

| Corpus | Documenti | Passaggi nel profilo completo | Dimensione JSON UTF-8 |
| --- | --- | --- | --- |
| Novera | 16 | 16 | 29.782 byte |
| MultiHop del campione archiviato | 609 | 24 | 437.665 byte |

Molti byte del profilo MultiHop sono metadati, non testo di evidenza letto. Il profilo da solo supera il limite conservativo di 120.000 byte usato dall'adapter delle prove teoriche. È quindi un rischio concreto di trasferire lo stesso percorso su quel corpus con quel limite; non è una misura di fallimento di una nuova run, che qui non è stata eseguita.

Indicatori come conteggi di intestazioni, identificatori e immagini derivano da euristiche. `ocr_accuracy` non viene trasformata magicamente in un'accuratezza misurata: mancano etichette di verità per quel calcolo. Un agente deve distinguere questi segnali da una valutazione semantica gold.

## 12. Gli agenti che eseguono il Flowgraph

Questi componenti rispondono alla domanda finale dell'utente. Non producono i report degli specialisti del consulente. Fonte: [agent_runtime.py](../../../src/raglab/agent_runtime.py), [configurazioni](../../../src/raglab/agent_models.py).

### 12.1 `agent` e `react_agent`

Ricevono domanda, eventuale risposta precedente, evidenze disponibili, tool collegati, osservazioni dei tool, memoria della conversazione ed eventuale feedback. Producono azioni tool o una risposta finale con citazioni e indicatore di astensione. I tool effettivi dipendono dai collegamenti e dalle autorizzazioni della pipeline: non ricevono l'allowlist degli specialisti del consulente.

I valori predefiniti includono massimo 3 passi, 3 chiamate tool, 768 token di output e 2.400 token di contesto. I limiti possono essere configurati entro i vincoli previsti. `search`, `read_document` e `calculator` sono tool operativi della pipeline, distinti da `retrieval_probe` o `list_tool_definitions`.

### 12.2 `self_rag`

Avvia un recupero BM25 e produce una bozza. Una successiva chiamata chiede una critica con campi quali supporto, necessità di nuova ricerca, query e feedback. Se il testo è supportato, termina. Se non lo è, può recuperare nuove evidenze e riprovare entro i passi consentiti. Al limite può astenersi. L'obbligo di supporto/citazione è più restrittivo rispetto a un agente generico.

### 12.3 `reflection_agent`

Usa il ciclo bozza, critica e revisione previsto dallo stesso runtime, con architettura e istruzioni proprie. La critica non è un messaggio all'agente `critic` del consulente: è una chiamata interna al nodo della pipeline. Bozza e feedback ritornano nella storia del nodo per il tentativo successivo.

### 12.4 `agent_loop`: lavoratore e revisore interni

Il lavoratore esegue un `react_agent`. Il revisore riceve domanda, risposta, astensione, osservazioni dei tool, politica di citazione e fonti ricostruite dalle evidenze. Restituisce `accepted` e `feedback`. Può usare un modello revisore configurato separatamente.

Se il revisore rifiuta, la successiva iterazione del lavoratore riceve risposta precedente, evidenze e feedback. Il massimo predefinito è 3 iterazioni, configurabile fino a 8. Al limite la politica può imporre astensione oppure restituire l'ultima risposta. Non c'è un consenso garantito e l'approvazione del revisore non è una valutazione sperimentale indipendente.

### 12.5 `graph_agent`, router e altre chiamate

`graph_agent` pianifica una ricerca GraphRAG entro le opzioni consentite; non sostituisce automaticamente il nodo che recupera le evidenze. Router e decisioni possono usare un modello per instradare la query. Non sono nuovi specialisti del consulente.

Anche embedding, estrazione del knowledge graph, riassunti, riscrittura query, reranking e giudici delle risposte possono generare chiamate a modelli durante costruzione o esecuzione, secondo la configurazione. Contare soltanto i sedici ruoli non basta quindi a stimare tutte le chiamate della campagna.

### 12.6 Calcolo, astensione e citazioni

Il runtime distingue risposte fattuali supportate dal corpus, astensione e calcolo verificato. Con politica `corpus_or_calculator`, una risposta aritmetica può essere ammessa senza citazioni del corpus soltanto se riconosciuta come calcolo verificato rispetto alle chiamate al calcolatore. La sola presenza di un numero nel testo non costituisce verifica.

La memoria di conversazione appartiene alla sessione applicativa. I checkpoint del consulente servono invece a riprendere la progettazione. Condividono il termine “memoria”, ma non contenuti o finalità.

## 13. Correzioni già fatte e limiti ancora aperti

Questa sezione chiarisce anche il significato delle correzioni descritte nella conversazione precedente. Il presente report le documenta; non le attribuisce a una nuova esecuzione odierna.

### 13.1 Separare requisiti dell'utente e stato del progetto

Nel percorso teorico l'analista non riceve più `project.node_types`. Riceve richiesta, vincoli, modalità e numero di documenti. Questo riduce il rischio che interpreti i nodi esistenti come requisiti obbligatori. Nel percorso storico i tipi di nodo restano nel suo contesto, perciò il cambiamento non va esteso verbalmente a tutte le modalità.

### 13.2 Conservare i vincoli nei chiarimenti

La chiamata di chiarimento ricostruisce il pacchetto originale e aggiunge specifica precedente e risposta dell'utente. I vincoli non dipendono soltanto da una sintesi prodotta nel turno precedente. Resta compito del modello interpretarli correttamente.

### 13.3 Regole metodologiche condivise nel percorso teorico

Analista, progettista e critico ricevono le stesse `THEORETICAL_RULES`. Le regole specificano origine dei requisiti, uso di OpenRouter per tutte le inferenze, distinzione fra operazioni locali e inferenza remota, significato di `precision_at_k`, validità delle citazioni e faithfulness. Anche le alternative devono rispettare i vincoli.

Questa correzione nasce da errori osservati nel pilot: requisiti ricavati dai nodi esistenti, alternativa con embedding locali in contrasto con il vincolo e confusione fra precisione del recupero e delle citazioni. La rivalutazione della sezione 15 mostra cosa è migliorato e quali errori semantici ricompaiono; le regole condivise non ne garantiscono il rispetto.

### 13.4 Riferimenti verificabili del revisore

I sei controlli teorici devono citare campi esistenti mediante riferimenti strutturati. Python rifiuta riferimenti inesistenti e verdetti incompatibili con gli stati dei controlli. Nel pilot precedente tutti i 15 riferimenti erano risolvibili, ma il giudizio favorevole non rilevava problemi semantici reali. La correzione migliora tracciabilità e coerenza formale; non risolve da sola l'affidabilità del giudizio.

### 13.5 Diagnostica più precisa

Eventi e adapter registrano motivo di fine, tetto di output e hash del contratto. Per `PipelineDesign` è previsto il tetto maggiore di 6.144 token. Questi dati aiutano a distinguere troncamento, mancato rispetto dello schema, argomenti tool sbagliati e problemi concettuali. Non possono correggere retroattivamente i log già prodotti.

### 13.6 Problemi emersi nell’audit: stato dopo il primo intervento

| Problema | Stato attuale | Limite residuo |
| --- | --- | --- |
| Schemi GraphRAG troncati | Corretto: schema completo nel payload | Il modello può ancora ignorare vincoli o prove |
| Inbox ordinata per hash | Corretto: sequenza SQLite, filtro round/profilo | Cronologia incompleta nei vecchi checkpoint; limite dodici messaggi |
| Destinatari esclusi dal piano | Corretti entro le discussioni disponibili; consegne registrate | Nessun collegamento domanda/risposta, richieste tardive non garantite |
| Verdetti passati al verificatore | Eliminati dal feedback diretto | Influenze indirette attraverso report e candidato |
| Tool nell’ultimo turno | Bloccati prima dell’esecuzione | Il modello deve comunque produrre una finale valida |
| Profilo teorico grande | Aperto | Rischio di superare i limiti preventivi su MultiHop |
| Report di versioni diverse | Aperto | Serve controllo generale degli hash prima della sintesi |
| Giudizi semanticamente deboli | Ricomparsi nella rivalutazione | Validità del JSON e dei riferimenti non basta |

Le sette regressioni aggiunte, la suite di 419 test superati/uno escluso Windows, Ruff e build verificano i meccanismi corretti. La nuova campagna della sezione 15 è separata: misura il comportamento reale e conserva anche fallimenti del provider, revisioni sbagliate e proposte non costruite.

## 14. Allegati e riproducibilità

- [Tutti i prompt correnti, con hash](appendici/prompt-correnti.json): 19 varianti; copie `.txt` collegate nelle schede.
- [Regole metodologiche condivise nel percorso teorico](appendici/regole-metodologiche.json).
- [Tre passaggi reali del pilot teorico, input e output](appendici/passaggi-pilota-teorico.json).
- [Ruoli, cataloghi, output e forma delle proiezioni](appendici/ruoli-e-proiezioni.json): 16 ruoli.
- [Tool, schema completo, schema realmente mostrato e permessi](appendici/tool-e-permessi.json): 16 tool.
- [Messaggi reali e consegne osservate](appendici/messaggi-reali.json): 12 messaggi.
- [Misure offline, profili e input del verificatore](appendici/misure-offline.json).
- [Manifest delle fonti e versioni](fonti-e-versioni.json).
- Contratti: [richiesta](appendici/contratto-AdvisorRequest.json), [turno agente](appendici/contratto-AgentTurn.json), [obiettivi](appendici/contratto-GoalSpec.json), [piano](appendici/contratto-Plan.json), [report esperto](appendici/contratto-ExpertReport.json), [candidati Flowgraph](appendici/contratto-Bundle.json), [revisione](appendici/contratto-Review.json), [progetto teorico](appendici/contratto-PipelineDesign.json), [revisione teorica](appendici/contratto-DesignReview.json).

Per rigenerare le appendici dalla copia attuale, dalla radice del progetto:

```sh
.venv/bin/python -m scripts.report_advisor_interactions
```

L'estrattore legge sorgenti e artefatti già presenti. Non invoca il consulente, i tool o OpenRouter. La rigenerazione su codice futuro produce uno snapshot diverso: confrontare il manifest prima di usare il report come descrizione di un'altra versione.

Le verifiche storiche del prodotto e le prove pagate precedenti restano documentate nei rispettivi report. La verifica di questo documento riguarda corrispondenza delle fonti, integrità degli allegati, conteggi e struttura del documento. Non equivale a rieseguire la pipeline o validare le prestazioni degli agenti.


### 14.1 Verifiche e conservazione delle versioni

La copia storica conserva il precedente manifest e gli esiti delle verifiche. Le appendici correnti sono quelle dello snapshot successivo alle correzioni; gli esempi `messaggi-reali.json` e `passaggi-pilota-teorico.json` restano esplicitamente archivi precedenti. Il nuovo registro della sezione 15 contiene le evidenze della rivalutazione, senza mescolare i denominatori.

La generazione HTML, i riferimenti locali, i JSON e gli hash dei sorgenti vengono controllati offline. L’anteprima browser automatizzata del protocollo `file:` rimane non verificata perché il browser la rifiuta. Questo limite non riguarda le chiamate reali della campagna, eseguite attraverso OpenRouter e registrate separatamente.

## 15. Rivalutazione reale del 9 novembre 2026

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

Tutto è consultabile nel [registro della nuova campagna](../../valutazioni/rivalutazione-protocollo-2026-11-09/README.md): protocollo, due tentativi distinti, input/output, errori formali, rilievi semantici, contratti e piano non eseguibile, copertura delle correzioni e costi. I risultati negativi non sono stati convertiti in successi o rimossi dai denominatori.
