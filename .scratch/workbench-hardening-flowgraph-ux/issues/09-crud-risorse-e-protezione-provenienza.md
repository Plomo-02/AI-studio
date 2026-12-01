# 09: CRUD completo risorse (versioni Flowgraph, conversazioni, Golden Dataset, run) e protezione indici/GraphRAG

**What to build:** Offrire gestione completa del ciclo di vita (eliminazione e rinomina dove appropriato) sia via API sia in UI per versioni Flowgraph, conversazioni, Golden Dataset e run singole, proteggendo al contempo indici e grafi GraphRAG da eliminazioni che romperebbero le citazioni storiche, e correggendo tutte le etichette fuorvianti e stringhe hardcoded residue.

**Blocked by:** 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP, 03: Fondamenta qualità frontend: client API unificato tipizzato, setup Vitest e comando unico di verifica pre-commit, 08: Workspace Shell non-modale, topbar Conversazione/Memoria, sezione Documenti & Ingestion e Consulente dietro toggle Beta

**Status:** resolved

- [x] L'utente può rinominare ed eliminare versioni Flowgraph (che mostrano anche timestamp di creazione), conversazioni e Golden Dataset, ed eliminare singole run storiche sia via API sia dalla UI con conferma chiara
- [x] Eventuali tentativi di eliminazione di un indice o di un grafo GraphRAG attivo o referenziato da run esistenti vengono rifiutati esplicitamente dal backend preservando la provenienza delle citazioni
- [x] Tutte le etichette errate o specifiche di ambiente sono corrette (incluso il pulsante sul nodo `graph_retrieve` che deve riferirsi a GraphRAG e non a Flowgraph, i riferimenti a comandi Windows mostrati su macOS, gli esempi FastAPI e il testo hardcoded del modello Consulente)
- [x] Test backend verificano tutti i nuovi endpoint di rinomina/eliminazione, l'isolamento per account e il rifiuto delle cancellazioni vietate su indici e grafi GraphRAG

## Comments

- **Backend CRUD + provenienza (`storage.py`, `api.py`, `memory_api.py`, `datasets.py`, `knowledge/api.py`):**
  - Aggiunti `PATCH /api/graphs/{graph_id}` e `DELETE /api/graphs/{graph_id}` (con `created_at` esposto in `GET /api/graphs`, `save_graph` e `load_graph`).
  - Aggiunti `PATCH /api/conversations/{identifier}` e `DELETE /api/conversations/{identifier}` con eliminazione transazionale di `memory_summaries`, `conversation_turns` e `conversations` sotto lock `conversation:{id}`.
  - Aggiunti `PATCH /api/datasets/{identifier}` e `DELETE /api/datasets/{identifier}`.
  - Aggiunto `DELETE /api/runs/{run_id}` con rimozione di `judgments`, `web_run_metadata`, `runs` e file `runs/{run_id}*` e protezione `409 Conflict` su run `running` o in valutazione (`judge:{run_id}`).
  - Aggiunti `DELETE /api/indexes/{index_id}` e `DELETE /api/knowledge/{graph_id}` con rifiuto `409 Conflict` quando la risorsa è attiva, referenziata da run storiche (`index_id`, `source_index_ids`, `knowledge_graph_id`, `execution_plan`, `graph`, `trace`) o (per gli indici) usata da un grafo GraphRAG dipendente.
  - Corretto `"active": bool(body.activate)` in `execute_chunking` e `apply_chunking`, `"AI Studio — "` in `reporting.py`, descrizione agnostica in `chunking_service.py` e comando `bash scripts/build-ui.sh` in `api.py`.
- **Frontend CRUD UI + pulizia etichette:**
  - `GraphStudio.tsx`: timestamp `created_at` nel selettore versioni, azioni Rinomina/Elimina con conferma inline, pulsante `graph_retrieve` corretto in `"Costruisci o esplora GraphRAG"`.
  - `ConversationPanel.tsx` / `ConversationTopbar.tsx`: aggiunta eliminazione conversazione con conferma e sincronizzazione della lista nella topbar.
  - `GoldenDatasetPanel.tsx`: aggiunte rinomina ed eliminazione dataset con conferma.
  - `main.tsx`: aggiunta eliminazione singola run nello storico con conferma e placeholder neutro.
  - Rimossi riferimenti Windows/FastAPI/GLM hardcoded in `EndpointTools.tsx`, `ChunkingPanel.tsx`, `GraphRagPanel.tsx`, `ExperimentPanel.tsx`, `AdvisorPanel.tsx`.
- **Test:** `tests/test_resource_crud_provenance.py` verifica tutti gli endpoint CRUD, l'isolamento multi-account e il rifiuto `409` per la provenienza su indici e GraphRAG.
