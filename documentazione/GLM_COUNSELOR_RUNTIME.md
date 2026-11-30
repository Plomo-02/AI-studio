# GLM low su tutti i ruoli del counselor — 10 novembre 2026

Aggiornamento: l'utente ha autorizzato 0,50 USD complessivi e la [run completa GLM](valutazioni/consulente-specialisti-2026-11-10/glm-full-1/README.md) è stata eseguita. Consulenza teorica completata in 16 chiamate per 0,039143 USD riportati, con un tool usato e critico `coherent`; una diagnosi locale successiva trova però multi-query e chunking strutturale non conservati dal compilatore. Non considerare la pipeline pronta da applicare.

Implementazione richiesta dopo la [prova diagnostica del critico GLM](valutazioni/consulente-specialisti-2026-11-10/CONFRONTO_GLM.md). Questo aggiornamento configura il runtime reale del counselor e aggiunge ai suoi input i comportamenti fissi della generazione.

## Policy del modello nelle nuove consulenze

`AdvisorRequest.model_policy` viene salvato nella richiesta con questi default:

- modello `z-ai/glm-5.3-flash`;
- ragionamento attivo, `reasoning_effort=low`;
- massimo 16.384 token di output per invocazione del ruolo;
- provider OpenRouter `z-ai`, timeout 300 secondi;
- controllo tecnico del contesto della chiamata a 1.000.000 di token stimati conservativamente.

La policy vale per tutti i 16 ruoli: analista, coordinatore, documenti, chunking, GraphRAG, Classic RAG, supervisore RAG, query, contesto, architettura, prompt, tool, memoria, assemblatore, critico e verificatore. Vengono eseguiti solo quelli pertinenti al percorso selezionato; il modello di default è comunque uguale per tutti.

Il trasporto condiviso `OpenRouterGenerator` ora supporta nativamente `LLMConfig.reasoning_effort` e invia `reasoning={enabled:true,effort:low}`. Il counselor costruisce il generatore usando la policy del job, non il modello generativo globale della pipeline. Non è più necessario l'adattamento del trasporto usato nel precedente runner diagnostico.

Le scelte esplicite per singolo ruolo in `models` mantengono precedenza. Se il modello scelto per un ruolo è diverso da quello della policy, non viene imposto il provider Z.AI a quel modello. Le vecchie richieste salvate senza `model_policy` mantengono la risoluzione originaria; non si riscrivono modelli e risultati delle valutazioni storiche. `model_policy=null` resta un percorso esplicito di compatibilità.

L'interfaccia legge il modello di default dal catalogo API e mostra GLM nei campi dei ruoli, con una spiegazione del ragionamento low. Il modello della pipeline RAG proposta resta una decisione della progettazione, non viene imposto automaticamente da questa policy interna del counselor.

Il limite predefinito aggregato dei token stimati del job ora coincide con il massimo tecnico già supportato dall'API (10 milioni), anche nel frontend. Non viene introdotta una quota separata di token nella campagna diagnostica. Rimangono i controlli tecnici su contesto, output e operazioni del motore; la run proposta usa il limite economico come controllo della spesa.

## Cosa è `generate` e cosa viene comunicato agli agenti

`generate` è il nodo del Flowgraph che trasforma domanda e contesto documentale nella risposta finale. I parametri configurabili attuali sono `model` e `max_output_tokens`.

`grounded_generation_contract()` descrive separatamente il comportamento fisso, prendendo il prompt dalla stessa costante usata dal generatore. Include le istruzioni per usare solo le fonti, citarle, astenersi quando insufficienti e trattare i documenti come dati non affidabili. Distingue queste istruzioni dalla validazione deterministica: forma JSON, etichette valide e non duplicate, citazioni richieste per una risposta senza astensione e lista vuota in caso di astensione.

Queste verifiche **non dimostrano il supporto semantico delle affermazioni**. Il contratto lo dichiara esplicitamente. L'assenza di `require_sources` o `citation_policy` fra i parametri modificabili di `generate` non implica l'assenza delle istruzioni: non occorre sostituirlo con un agente soltanto per ottenerle.

Le informazioni arrivano a specialisti e progettista tramite `runtime_behaviours`; il critico le riceve in `verified_facts.runtime_behaviours`. Il tool `describe_node(generate)` restituisce lo stesso contratto. Il prompt del critico gli chiede esplicitamente di tenerne conto. Il catalogo compatto usato per le impronte storiche non viene modificato con questi nuovi metadati.

## Prove sul Mac

La prova del trasporto nativo esegue tutti i 16 ruoli con HTTP simulato e verifica il modello, il ragionamento low, il provider e il limite di output effettivamente inviati. Controlla inoltre che i default globali della generazione RAG non vengano cambiati, che un override per ruolo rimuova il vincolo al provider Z.AI e che le vecchie richieste conservino la propria configurazione.

Un'altra prova verifica che il contratto fisso sia presente negli input di specialisti, progettista e critico e nel risultato del tool. Queste sono prove offline del codice, non nuove misure di qualità degli LLM.

Comandi eseguiti:

```sh
.venv/bin/ruff check src tests scripts
.venv/bin/python -m pytest -q -o addopts='--basetemp=.cache/pytest-glm-all-counselor-full'
cd frontend
npm run build
```

Risultati: **Ruff superato**, **466 test superati e uno saltato** in 40,24 secondi, build TypeScript/Vite superata. La build conserva gli avvisi su `use client` di React Flow e sul bundle oltre 500 KB; non ci sono errori di compilazione.

## Nuova prova reale preparata

Runner: `scripts/run_glm_counselor.py`. [Protocollo proposto](valutazioni/consulente-specialisti-2026-11-10/glm-full-1/protocol.json): nuova consulenza teorica completa sul brief Novera `simple-positive`, tutti i ruoli configurati GLM low, soli dati dev, due round massimi del progetto e due giri di discussione. Non costruisce KG, non esegue risposte RAG e non usa l'holdout per progettare o scegliere.

Preparazione offline eseguita con zero chiamate modello:

```sh
.venv/bin/python -m scripts.run_glm_counselor --output documentazione/valutazioni/consulente-specialisti-2026-11-10/glm-full-1 --budget-usd 0.41
```

Stima iniziale: 0,08–0,25 USD. Il residuo economico della vecchia autorizzazione era circa 0,03495 USD, conteggiando prudentemente i costi sconosciuti. L'utente ha autorizzato di portare il tetto complessivo da 0,12 a 0,50 USD. La prova ha riservato al massimo 0,41 USD; il totale precedente riportato più riserve era 0,085051091 USD. **La run è stata avviata e completata: 0,039143 USD riportati**, sotto la stima iniziale. Risultati e limiti sono nel report collegato all'inizio della guida.
