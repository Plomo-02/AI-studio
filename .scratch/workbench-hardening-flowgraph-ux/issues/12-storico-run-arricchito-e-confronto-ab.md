# 12: Storico Run arricchito e Confronto A/B side-by-side nella vista Risultati

**What to build:** Trasformare lo storico delle esecuzioni nella vista Risultati in uno strumento di analisi reale arricchendo ogni voce con metadati chiave e introducendo una modalità di Confronto A/B affiancata tra due run selezionate.

**Blocked by:** 08: Workspace Shell non-modale, topbar Conversazione/Memoria, sezione Documenti & Ingestion e Consulente dietro toggle Beta, 09: CRUD completo risorse (versioni Flowgraph, conversazioni, Golden Dataset, run) e protezione indici/GraphRAG

**Status:** resolved

- [x] Lo storico delle run nella vista Risultati mostra per ogni esecuzione stato, data/ora, modello utilizzato, latenza totale e costo riportato (oltre alla domanda)
- [x] L'utente può selezionare due run qualsiasi (Run A e Run B) dallo storico e aprire una vista di Confronto A/B affiancata
- [x] Il Confronto A/B mostra fianco a fianco risposta, citazioni, chunk recuperati, metriche di retrieval/qualità/tempo/token/costo e le differenze principali di parametri o struttura del Flowgraph tra le due run
- [x] Test backend (metadati elenco run) e verifiche UI confermano il caricamento dello storico arricchito e il confronto tra due run reali salvate

## Comments

- **Backend (`src/raglab/storage.py`, `src/raglab/api.py`, `tests/test_run_history_enriched.py`):** aggiornato `Store.recent_runs(limit=50)` e `GET /api/runs` per restituire `id`, `status`, `started_at`, `question`, `model`, `duration_ms`, `cost_reported_usd`, `cost_partial`, `index_id`, `graph_hash`, `mode` e `generation_enabled` con fallback sicuri su artefatti assenti, corrotti o run interrotte/cancellate.
- **Diff & UI (`frontend/src/runDiff.ts`, `frontend/src/__tests__/runDiff.test.ts`, `frontend/src/RunHistoryCompare.tsx`, `frontend/src/main.tsx`, `frontend/src/types.ts`, `frontend/src/workspace.css`):** aggiunti helper puri per diff configurazione/Flowgraph, classificazione chunk condivisi vs unici e delta metriche/giudizi; sostituita la lista storico nella vista Risultati con selezione Run A / Run B, pannello Confronto A/B affiancato (risposte, metriche con delta, citazioni/chunk con apertura fonte, diff grafo/parametri) e supporto apertura/eliminazione con conferma.
- **Verifiche:** `ruff check`, `pytest` (`tests/test_run_history_enriched.py` + 492 passed non-archive), `node scripts/check_graph_helpers.mjs`, `tsc --noEmit`, `vitest run` (37 passed inclusi 5 test in `runDiff.test.ts`), `npm run build` OK. (Nota: 5 test pre-esistenti in `test_advisor_collaboration.py`, `test_advisor_error_analysis.py` e `test_advisor_faithful_compilation.py` falliscono nel worktree isolato per assenza di file gitignored sotto `documentazione/valutazioni/`).
