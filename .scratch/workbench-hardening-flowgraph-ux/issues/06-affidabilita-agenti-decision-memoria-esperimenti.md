# 06: Affidabilità motori AI core: retrieval configurabile per Self-RAG/ReAct, costi/score Jev/Laya, memoria agenti ed esperimenti grid-search

**What to build:** Risolvere i bug funzionali e le limitazioni nei motori AI core (escluso il Consulente): permettere la scelta del metodo di retrieval (`bm25`, `dense`, `hybrid`) su `self_rag` e sul tool `search` degli agenti ReAct, proteggere `reflection_agent` senza indice, correggere costi e score di Jev/Laya, completare la visibilità della memoria usata dagli agenti e correggere pianificazione e budget holdout negli esperimenti grid-search.

**Blocked by:** 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP, 05: Lock granulari, job asincroni leggeri, thread-safety e cancellazione reale Flowgraph (cancelled)

**Status:** resolved

- [x] I nodi `self_rag` e il tool `search` degli agenti ReAct permettono di configurare il metodo di retrieval (`bm25`, `dense`, `hybrid`) sia nei contratti API sia nell'ispettore UI, eseguendo realmente il metodo scelto invece del solo BM25
- [x] Il nodo `reflection_agent` privo di indice collegato non solleva eccezioni se il modello richiede un nuovo retrieval, gestendo il vincolo in modo esplicito e tracciato
- [x] I nodi Decision Model (Jev/Laya) gestiscono risposte `score` prive di campo `confidence` separato senza errori, espongono l'artefatto `decision` nella trace/report e non azzerano il costo OpenRouter noto della run (distinguendo costo noto cumulato e presenza di costi sconosciuti)
- [x] La pianificazione di un esperimento grid-search valida e stima le chiamate anche quando gli assi includono il chunking, e lo split test/holdout si arresta al raggiungimento del budget esattamente come lo split dev
- [x] Quando un agente utilizza la memoria conversazionale senza nodo Query Rewrite, il report top-level della run include i metadati della memoria usata; in preflight, il superamento del budget memoria produce sempre un warning esplicito leggibile
- [x] Test backend coprono ogni singolo caso sopra (retrieval dense/hybrid su agenti, reflection senza indice, Jev/Laya score e costi parziali, chunking sweep + holdout budget, report memoria agenti)

## Comments

- Added `retrieval_mode`, `candidate_k`, `rrf_k`, and `min_score` to `AgentConfig` (inherited by `LoopConfig`), wired `embedder` and `RetrievalConfig` through `composable.py` (`execution_plan` + `agent`), `agent_runtime.py` (`Toolset`, `run_agent`, `run_loop`), and exposed the inspector controls in `frontend/src/AgentFields.tsx`.
- Guarded `build_context` and `reflection_agent` critique re-retrieval when `index is None`, tracing explicit warnings and step constraints without raising.
- Updated `decisions.py` to derive `confidence` for `score` responses omitting it, preserved `decisions` artifacts in `composable.py` and `api.py`, and updated `Ledger.summary()` (`pipeline.py`) + `run_metrics()` (`metrics.py`) to preserve accumulated known costs alongside `cost_partial` and `has_unknown_cost`.
- Updated `experiments.py` `plan()` to run `execution_plan()` on chunking sweep candidates too, and added incremental holdout tracking with budget-exhaustion stop matching the dev split.
- Populated top-level `report["memory"]` from agent runs and added readable preflight memory budget warnings in `composable.py`.
- Added TDD test coverage in `tests/test_core_ai_reliability.py`.
