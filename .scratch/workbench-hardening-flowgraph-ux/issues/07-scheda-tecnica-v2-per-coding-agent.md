# 07: Scheda tecnica v2 per coding agent: modalità bozza, fedeltà parametri, Copia Markdown e riepilogo ultima run

**What to build:** Potenziare la Scheda tecnica pensata per il passaggio a un coding agent rendendola esportabile anche in bozza senza indice, fedele ai parametri realmente eseguiti dal motore, ricca delle configurazioni di parsing/GraphRAG/vision, resiliente a connessioni rimosse su nodi esclusi, dotata di opzione per allegare il riepilogo dell'ultima run e corredata in UI dal pulsante Copia Markdown (fissando anche il crash della modale di stampa).

**Blocked by:** 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP, 03: Fondamenta qualità frontend: client API unificato tipizzato, setup Vitest e comando unico di verifica pre-commit

**Status:** resolved

- [x] La Scheda tecnica può essere generata ed esportata anche in modalità bozza quando il workspace non ha ancora un indice creato
- [x] Tutti i nodi (inclusi retrieval, GraphRAG, Agent Graph e context) sono esportati con i parametri effettivi validati dal motore, eliminando la discrepanza sul `top_k` predefinito del retrieval
- [x] Quando presenti nella pipeline o nell'indice, il documento include configurazione di parsing dei documenti, configurazione di build GraphRAG e modello vision
- [x] Una connessione MCP, Decision Model o tool custom eliminato su un nodo escluso dal percorso del risultato non blocca l'export con `422`, ma viene segnalato come nota esplicita nel documento
- [x] L'utente può scegliere di includere nel Markdown esportato un riepilogo dell'ultima run eseguita (esito, metriche, tempi, token e costi)
- [x] La modale UI offre **Copia Markdown negli appunti** oltre a Download e Stampa, e un popup di stampa bloccato dal browser mostra un messaggio leggibile senza sollevare `InvalidStateError`
- [x] Test backend verificano modalità bozza, fedeltà dei default, inclusione parsing/GraphRAG/vision, nodi esclusi resilienti e riepilogo ultima run

## Comments

- **2026-12-01 (feat/07-technical-export-v2):** Implementato il potenziamento Scheda Tecnica v2:
  - `src/raglab/graph_studio.py`: allineato il default `retrieve.top_k` in `node_catalog()` a `5` (`RetrievalConfig().top_k`) ed estratto l'helper `node_model()`.
  - `src/raglab/technical_export.py`: reso opzionale `ExportRequest.index_id` per export in bozza; validazione di tutti i nodi tramite `node_model()`; inclusione di `parsing_defaults`/`parse_report`, configurazione build/vettori GraphRAG e `vision_model`; tolleranza su connessioni/tool/indici/KG mancanti in nodi esclusi da `order` con avviso esplicito nel Markdown (mantenendo `422` sui nodi attivi); aggiunta opzione `include_last_run` / `run_id` con sezione `## Riepilogo ultima run`.
  - `frontend/src/TechnicalExport.tsx`, `frontend/src/GraphStudio.tsx`, `frontend/src/experiments.css`: abilitata apertura Scheda Tecnica in modalità bozza (`index_id: indexId || null`), risolto `InvalidStateError` verificando `!element.open` prima di `showModal()`, aggiunti pulsante **Copia Markdown** e toggle **Includi riepilogo ultima run**.
  - Test aggiunti in `tests/test_technical_export_v2.py` e `frontend/src/__tests__/technicalExport.test.ts`. Verifiche: `ruff`, `tsc --noEmit`, `vitest` (16 passed), `node scripts/check_graph_helpers.mjs`, `vite build` e `pytest` (`500 passed, 1 skipped`; le uniche 5 failure nella suite completa appartengono a `test_advisor_*` che leggono artefatti storici gitignored in `documentazione/valutazioni/**` non presenti nel worktree).
