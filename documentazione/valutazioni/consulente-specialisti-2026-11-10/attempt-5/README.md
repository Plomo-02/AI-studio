# Verifica reale dopo le correzioni — tentativo 5

Aggiornamento: dopo l'estensione autorizzata di 30 richieste, il checkpoint è stato ripreso. [Esiti delle riprese, errori del critico e nuovo blocco GraphRAG](RIPRESE.md). Totale aggiornato del tentativo: 38 chiamate e 0,016011278 USD riportati; totale campagna 67 richieste/tentativi e 0,027811928 USD riportati più una riserva stimata di 0,0005435 USD. Le sezioni seguenti descrivono lo stop iniziale a 21 chiamate.

10 novembre 2026. Stesso brief Novera `simple-positive`, modello `qwen/qwen3.7-flash`, modalità `design`. Run reale OpenRouter, non una simulazione. Dati test esclusi dagli agenti; zero contaminazioni rilevate dal provider. Nessun benchmark di risposte o preparazione di risorse.

## Protocollo e arresto

La nuova run usa il residuo delle 50 richieste e di 0,12 USD già autorizzati: massimo 21 nuove richieste e 0,10765 USD. Rispetto al tentativo 4 abilita due giri di discussione e al massimo due proposte (iniziale più una revisione). Il [protocollo congelato](pilot-protocol.json) registra parametri e hash dei sorgenti.

Esito: **budget_limited**, 21 chiamate completate, **0,006930118 USD riportati**. Il limite raggiunto è quello delle richieste, non quello economico né quello tecnico dei token. La run ha completato il consolidamento dell'analista e si è fermata prima della prima chiamata al progettista. Nessuna chiamata al critico: questa prova non misura il nuovo ciclo di revisione negativa. Job: `b9dc4008187b4ddf8146496d43774a43`. Checkpoint conservato nel workspace isolato `.cache/advisor-specialists-novera-2026-11-10-attempt-5`.

La campagna complessiva ha così consumato **50 richieste/tentativi**, con **0,018730768 USD riportati** più una riserva di 0,0005435 USD per il primo tentativo senza risposta: **0,019274268 USD** includendo la riserva, che rimane una stima. L'eventuale estensione del numero di richieste richiede consenso; il tetto monetario non è stato aumentato.

## Comportamento osservato

- L'analista tenta due volte requisiti non letterali, riceve l'errore e corregge. Le voci finali di `requirements` e `must_preserve` citano richiesta e vincoli originali, con `requirement_sources` verificati dal backend. Il precedente obbligo inventato di reranking locale non compare più come requisito.
- Documenti inizialmente omette la decisione di configurazione, viene rifiutato e produce poi un candidato parsing. Chunking propone due volte `max_tokens=512`, fuori dal limite 480, e corregge al terzo tentativo. Contesto deve correggere una prima omissione della configurazione.
- Parsing, Chunking, Classic RAG, Contesto e Prompt producono candidati strutturati. Prompt fornisce due `generation_candidates`: nella run precedente il campo era vuoto. GraphRAG dichiara `not_needed` con motivazione, invece di lasciare la decisione implicita.
- Query invia due domande pertinenti, una a Classic RAG sull'espansione della query e una a Prompt sulla generazione con evidenze BM25. Classic RAG risponde con `kind=answer` e `reply_to` valido; la risposta raggiunge Query nel giro successivo. Tutti e tre i messaggi hanno destinatari pertinenti; nessun automessaggio. Nella run precedente tutti i 12 messaggi erano diretti a Contesto.
- Prompt riceve la domanda ma non restituisce una risposta collegata: resta **una domanda irrisolta**. Il codice valida le risposte fornite, ma non richiede ancora che ogni domanda ricevuta riceva una risposta esplicita o un blocco motivato.
- Query usa erroneamente `reply_to` su un messaggio non classificato come risposta, poi tenta una risposta senza domanda ricevuta corrispondente. Entrambi gli output vengono rifiutati. Alla fine corregge il report, consumando due retry aggiuntivi.
- **Zero tool invocati**: le 21 azioni del modello sono tutte `finish`. I controlli migliorano la conformità di configurazioni e messaggi, ma non dimostrano ancora una scelta migliore dei tool.

Trace: 21 eventi `agent_call`, otto `agent_output_rejected`, 11 report specialistici, tre messaggi. Gli eventi `agent_messages_delivered` sono cinque: includono la stessa inbox mostrata nei retry della singola invocazione di Query, non cinque dialoghi distinti.

## Interpretazione e passo successivo

I controlli deterministici funzionano su input reali e alcuni output finali sono più completi. Non è dimostrato un miglioramento complessivo: cambiano sia il codice sia il numero di giri, manca la parte progettista/critico e questa è una sola run. Il costo dei retry resta concreto: otto rifiuti su 21 chiamate.

Il prossimo problema riproducibile è la mancata risposta di Prompt a una domanda ricevuta. Va richiesta una risposta collegata oppure una dichiarazione esplicita di mancata risposta. Per valutare il critico occorre prima completare il percorso dal checkpoint, con un'estensione autorizzata del numero di richieste; non occorre ricominciare l'analisi del corpus.

Comando:

```sh
.venv/bin/python -m scripts.run_advisor_design_specialists --output documentazione/valutazioni/consulente-specialisti-2026-11-10/attempt-5 --workspace .cache/advisor-specialists-novera-2026-11-10-attempt-5 --max-calls 21 --max-rounds 2 --discussion-rounds 2 --budget-usd 0.10765 --live
```

[Risultato ed eventi](pilot-result.json), [ledger delle chiamate](pilot-provider-calls.json), [riepilogo economico](pilot-summary.json). La modalità viene scelta dall'utente prima della partenza nel menu del frontend (`AdvisorPanel.tsx`), oppure dal chiamante API nel campo `AdvisorRequest.mode`; default UI `design`, default API `improve`. Gli agenti non cambiano automaticamente modalità durante il lavoro.
