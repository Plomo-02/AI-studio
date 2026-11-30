# Run Novera con specialisti e contratti nuovi

[Nuova run dopo le correzioni, tentativo 5](attempt-5/README.md): requisiti e dialogo più conformi, ma zero tool; arresto dopo 21 richieste residue prima di progettista e critico. La campagna raggiunge così 50 richieste/tentativi e 0,018730768 USD riportati più una riserva di 0,0005435 USD per il tentativo senza risposta. I totali nella sezione seguente sono quelli storici fino al tentativo 4.

[Diagnosi successiva di tool, messaggi e revisione](tool-investigation/README.md): evidenze della run e prova offline del protocollo tool, senza nuove chiamate pagate.

Preparata ed eseguita il 10 novembre 2026. Stato: **run teorica completata al quarto tentativo**. Budget massimo autorizzato: 0,12 USD e 50 richieste complessive.

Protocolli congelati: [tentativo 2](attempt-2/pilot-protocol.json) e [tentativo riuscito 4](attempt-4/pilot-protocol.json). Una proposta teorica sul corpus sintetico Novera (16 documenti), con soli dati dev disponibili alla consulenza. Analista, specialisti pertinenti, supervisore RAG, progettista e critico usano Qwen3.7 Flash. Consultazioni solo lettura, un round di discussione; nessuna costruzione di KG, benchmark di risposte o domanda test. Il provider registra input/output redatti, uso, costo noto/sconosciuto e budget globale. Le domande holdout sono usate soltanto come controllo locale di contaminazione del provider, non inviate agli agenti.

Stima: 0,02–0,08 USD, tetto autorizzato 0,12 USD, fino a 50 chiamate. Su richiesta dell’utente non c’è un tetto separato di 800.000 token nella campagna. Il backend mantiene il proprio massimo tecnico di 10 milioni di token stimati, ma il guardiano della run arresta le chiamate in base al costo in USD. Tariffe verificate il 10 novembre sulla [pagina OpenRouter di Qwen3.7 Flash](https://openrouter.ai/qwen/qwen3.7-flash): 0,03 USD/M token input, 0,13 USD/M token output. Il guardiano stima prima di ogni chiamata il costo di input e output, con margine del 25%, e somma i costi noti e le riserve dei costi sconosciuti. Costi upstream non riportati resteranno sconosciuti, non zero. L'autorizzazione della campagna del 9 novembre è chiusa e non viene riutilizzata.

Comando offline già eseguito:

```sh
.venv/bin/python -m scripts.run_advisor_design_specialists --output documentazione/valutazioni/consulente-specialisti-2026-11-10/attempt-2 --workspace .cache/advisor-specialists-novera-2026-11-10
```

Risultato della sola preparazione iniziale: `prepared_not_executed`, zero chiamate. La chiave salvata ha poi funzionato nella run reale, senza essere esportata. Il file attempt-1 conserva il vecchio piano non eseguito con il tetto token che l’utente ha rimosso.

## Esiti e costo della campagna

| Tentativo | Esito | Richieste | Costo riportato |
| --- | --- | ---: | ---: |
| [1](attempt-1/pilot-protocol.json) | Preparazione offline | 0 | 0 USD |
| [2](attempt-2/pilot-summary.json) | Blocco rete locale prima della risposta | 1 tentata | Sconosciuto; riserva 0,0005435 USD |
| [3](attempt-3/pilot-summary.json) | Documenti esaurisce i retry | 5 completate | 0,001467272 USD |
| [4](attempt-4/pilot-summary.json) | Progetto teorico e revisione completati | 23 completate | 0,010333378 USD |

Totale **29 richieste/tentativi su 50**, **0,011800650 USD riportati**. Incluso il costo stimato prudenzialmente per la richiesta senza risposta: **0,012344150 USD**, sotto 0,12 USD. La riserva è una stima, non una spesa osservata. Il quarto tentativo aveva limite 44 richieste e 0,11798 USD. Holdout inviati/eseguiti: zero; contaminazioni rilevate dal provider: zero.

Nel tentativo 3 Documenti riceveva anche i campi JSON di Chunking e Retrieval, compilava configurazioni fuori dominio e consumava i quattro passi. Ora schema ed esempio mostrano solo i candidati di competenza di ciascun ruolo; il backend controlla anche i campi storici `parsing_candidates`, `chunking_candidates` e `memory_candidates`. Documenti ha concluso al primo passo nel tentativo 4. **47 test mirati** e **Ruff** superati.

Il tentativo 4 ha attraversato analista, Documenti, Chunking, specialisti RAG/query/contesto/prompt, discussione, supervisore RAG, analista di consolidamento, progettista e critico. Trace interna: **23 chiamate**, **17 invocazioni di ruolo**, **13 report specialistici**, **12 messaggi**, **2 consegne di messaggi**, **zero tool invocati**. I nuovi tool erano disponibili, ma questa run non dimostra che gli agenti sappiano usarli. Il contatore backend di 1.129.840 token è una prenotazione/stima tecnica, non la quota della campagna né il consumo fatturato.

Sei output sono stati rifiutati e poi corretti: due di Chunking (limite `max_tokens` e `semantic_buffer` frazionario), uno del progettista (specifica Prompt inesistente), tre del critico (riferimenti inesistenti). Il critico ha infine giudicato il progetto `coherent` con sei check `pass`.

Il progetto sceglie BM25 con reranking locale e citazioni, e sconsiglia GraphRAG per questo corpus piccolo. È una **scelta teorica, non un confronto misurato**. GraphRAG non ha prodotto `graph_rag_candidates`, Prompt non ha prodotto `generation_candidates`; Classic RAG e Context hanno invece proposto specifiche strutturate. `flowgraph_recipe=null`: il progetto approvato **non è compilabile in Flowgraph** tramite il compilatore attuale. Nessuna pipeline è stata eseguita: mancano misure di qualità, costo e latenza delle risposte rispetto alla baseline.

La revisione confonde in parte ID di chunk presenti con citazioni che sostengono davvero le affermazioni; accosta inoltre `precision_at_k` e validità delle citazioni. Il progetto assume un reranker locale senza modello/implementazione definita e aggiunge dettagli non richiesti nel brief breve. Il giudizio `coherent` non prova validità empirica o costruibilità.

Comandi dell'ultimo tentativo:

```sh
.venv/bin/python -m pytest tests/test_advisor_specifications.py tests/test_advisor_error_analysis.py -q -o addopts='--basetemp=.cache/pytest-advisor-specialists-role-scope-2'
.venv/bin/ruff check src/raglab/advisor/runtime.py src/raglab/advisor/specifications.py scripts/run_advisor_design_specialists.py tests/test_advisor_specifications.py
.venv/bin/python -m scripts.run_advisor_design_specialists --output documentazione/valutazioni/consulente-specialisti-2026-11-10/attempt-4 --workspace .cache/advisor-specialists-novera-2026-11-10-attempt-4 --max-calls 44
.venv/bin/python -m scripts.run_advisor_design_specialists --output documentazione/valutazioni/consulente-specialisti-2026-11-10/attempt-4 --workspace .cache/advisor-specialists-novera-2026-11-10-attempt-4 --max-calls 44 --live --budget-usd 0.11798
```

Esiti: `47 passed`, `All checks passed`, `prepared_not_executed`, `completed`. [Progetto, revisione ed eventi](attempt-4/pilot-result.json); [chiamate redatte](attempt-4/pilot-provider-calls.json). Langfuse locale non era disponibile perché il daemon Docker non era attivo; resta la trace interna.

Ordine di intervento: separare verifica degli ID e supporto fattuale; richiedere specifiche concrete e marcare esplicitamente non compilabili i progetti senza ricetta; verificare con test l'uso dei nuovi tool; solo dopo confrontare BM25 e GraphRAG validi sugli stessi casi dev, mantenendo holdout escluso dalla selezione e chiedendo nuovo budget per il benchmark.
