# 05: Lock granulari, job asincroni leggeri, thread-safety e cancellazione reale Flowgraph (cancelled)

**What to build:** Eliminare i blocchi `409` su operazioni non correlate sostituendo il lock globale del workspace con lock granulari per risorsa, rendere non-bloccanti le operazioni lunghe tramite job asincroni leggeri interrogabili e cancellabili, correggere la cancellazione delle esecuzioni Flowgraph affinché termini con stato reale `cancelled`, mettere in sicurezza tutti gli stati condivisi tra thread e garantire il flush dell'osservabilità in chiusura.

**Blocked by:** 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP

**Status:** resolved

- [x] Interrompere un'esecuzione Flowgraph live produce stato esplicito `cancelled` sia sulla run sia sull'esecuzione (e mai `blocked_configuration` o `completed`)
- [x] Durante l'esecuzione di un esperimento, di un build GraphRAG o di una run Flowgraph, operazioni indipendenti nello stesso workspace (come creare una conversazione, caricare documenti o salvare impostazioni account) completano senza errore `409`
- [x] Operazioni lunghe come parsing multimodale, indicizzazione semantica, build GraphRAG e preparazione vettori GraphRAG girano come job asincroni leggeri con polling dello stato e cancellazione cooperativa anziché tenere bloccata una richiesta HTTP sincrona
- [x] La riconciliazione all'avvio dei job interrotti dopo un riavvio del server funziona indipendentemente dal riutilizzo del PID di processo (compatibile con container) e tollera eventuali file di job corrotti
- [x] Tutti i registri in memoria condivisi tra thread (esecuzioni, esperimenti, catalogo modelli, chiavi temporanee, stati OAuth pendenti, client osservabilità) sono protetti da race condition e le trace di osservabilità vengono scaricate correttamente alla chiusura
- [x] Test backend verificano cancellazione con stato `cancelled`, operazioni concorrenti senza `409` spuri, ciclo di vita/cancellazione dei job asincroni e recupero dopo riavvio

## Comments

- **Implementation summary (2026-12-01):**
  - **Real Flowgraph cancellation (`cancelled`):** Added dedicated `ExecutionCancelledError` in `src/raglab/progress.py`, updated `checkpoint()` to raise it instead of `ConfigurationError`, and propagated `"cancelled"` status through `src/raglab/engine.py` (node trace & `flow_summary`), `src/raglab/agent_runtime.py`, `src/raglab/pipeline.py`, `src/raglab/composable.py`, `src/raglab/service.py`, `src/raglab/experiments.py`, and `src/raglab/progress.py` (emitting `execution_finished` with `status="cancelled"`). Updated the legacy assertion in `tests/test_decisions_loops_live.py`.
  - **Granular resource locks (`src/raglab/locks.py`):** Implemented `ResourceLockRegistry` with non-blocking per-resource locking (`try_acquire`, `release`, `try_acquire_many`, `hold`, `is_locked`, `has_prefix`). Isolated `app.state.active` exclusively for `advisor/api.py`, and wired `api.py`, `platform.py`, `memory_api.py`, `import_api.py`, `knowledge/api.py`, and `experiments.py` to granular locks (`conversation:{id}`, `import:{id}`, `index_build`, `semantic_index`, `knowledge_build`, `knowledge_vectors:{id}`, `execution:{id}`, `experiment`, `judge:{run_id}`, `account_settings`, `parsing_defaults`).
  - **Async job runner & `boot_id` startup reconciliation (`src/raglab/jobs.py`, `src/raglab/storage.py`):** Added per-workspace `JobManager` persisting jobs to `workspace/jobs/{job_id}.json` with `owner_boot_id = uuid4().hex`, `kind`, `status`, `progress`, `result`, `error`, cooperative `cancel_event`, and `GET /api/jobs`, `GET /api/jobs/{job_id}`, `POST /api/jobs/{job_id}/cancel`. Routed `import_api.py` (`execute_parse`, `execute_index`), `api.py` (`apply_chunking`, `build_semantic_index`), and `knowledge/api.py` (`run_job`, `embedding_prepare`) through `JobManager` supporting `?background=true` (`202 Accepted`) while keeping synchronous `background=False` default compatible. Added `boot_id`-based startup reconciliation and corrupted-file tolerance across `jobs.py`, `knowledge/api.py`, `knowledge/building.py`, `experiments.py`, and `storage.py` (`runs.boot_id` + `reconcile_runs`).
  - **Thread-safety & observability flush:** Guarded `platform.py` `catalog` cache, `mcp_oauth.py` `pending` OAuth states, `experiments.py` `exp_jobs`, `progress.py` `find()`, and `observability.py` `_client` initialization with `threading.Lock`; registered `observability.flush()` via `atexit` and FastAPI shutdown lifespans in `api.py` and `platform.py`.
- **Verification:**
  - `ruff check src tests scripts`: passed (`All checks passed!`).
  - `pytest -q tests/test_concurrency_jobs_cancel.py`: 10 passed.
  - `bash scripts/verify.sh` pytest stage: 505 passed, 1 skipped; 5 pre-existing advisor evaluation tests failed solely due to gitignored `documentazione/valutazioni/` archives absent in the worktree (identical to baseline).
  - `node scripts/check_graph_helpers.mjs`, `cd frontend && npx tsc --noEmit && npm test`: all passed (Vitest: 14 passed).
