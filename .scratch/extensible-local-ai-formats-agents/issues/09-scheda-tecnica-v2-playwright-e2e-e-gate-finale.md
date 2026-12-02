# 09: Scheda Tecnica v2 completa, Suite Playwright E2E estesa e gate finale di verifica

**What to build:** Allineare completamente la *Scheda tecnica v2* affinché esporti ogni nuova impostazione (profili AI, reranking custom, parser Office/HTML, Contextual/Late Chunking e inventario inline+esterno degli agenti), estendere la suite Playwright E2E su tutte le nuove viste e flussi end-to-end su desktop e mobile, e chiudere il gate unico pre-commit verde su `main`.

**Blocked by:** 05: Contextual Chunking componibile (structural + llm) con citazioni protette, cache persistente, budget ed Esperimenti, 06: Late Chunking pluggable (HTTP late_chunking=true + extra locale optional) e Cross-Encoder locale opzionale, 08: Configurazione inline sul nodo Agente (Skill on_demand/always_on, Tool Python/HTTP/built-in e MCP) con merge retrocompatibile

**Status:** resolved

- [x] La *Scheda tecnica v2* include senza esporre segreti: profili/provider AI per ruolo e per nodo, parametri completi di `rerank`, configurazione di parsing Office/HTML (`source_url` incluso), `contextual_mode`/template/prompt, `late_chunking` e l'inventario unificato di Skill, tool Python, endpoint HTTP e MCP (`http`/`stdio`) di ogni agente
- [x] La suite Playwright E2E verifica in workspace isolato (zero chiamate a pagamento, desktop e mobile): tab *Impostazioni* (profilo AI locale simulato, Skill e tool Python testato), stepper *Documenti & Ingestion* (upload `DOCX`/`CSV`/`HTML`, filtro `SearchablePicker`, *Opzioni avanzate*, anteprima Contextual chunk) e *Flowgraph Studio* (configurazione inline Agente + `+ Crea nuovo` + badge, `rerank` custom e *Scheda tecnica v2*)
- [x] L'intero gate di verifica (`ruff`, `pytest`, `tsc --noEmit`, `vitest`, build Vite senza chunk oltre 500 kB, `check_advisor_contracts.py` e `check_workbench_e2e.py`) termina completamente verde
- [x] Nessuna modifica è stata apportata a `src/raglab/advisor/` e tutta la specifica risulta tracciata e chiusa

## Comments

- `src/raglab/technical_export.py` & `src/raglab/embeddings.py`: esportazione Scheda tecnica v2 aggiornata con `_sanitized_providers_section` (ruoli + profili senza chiavi o header segreti), `resolve_embedding_config` (con fallback env + dimensioni/max_embedding_tokens/late_chunking_mode), `_document_parse_reports` con `source_url` redatto via `public_url` e `fetched_at`, gestione `split_provider_override` per `generate`/`multi_query`/`graph_agent`, `_sanitized_mcp_record` HTTP/`stdio` senza segreti, ed esportazione unificata dell'inventario effettivo per ciascun nodo agente (`_agent_effective_inventory`).
- `tests/test_technical_export_v2.py`: test completo di tutti i campi esportati e assenza garantita di API key, header custom, token MCP, variabili ambiente `stdio`, token endpoint e secret query URL.
- `scripts/check_workbench_e2e.py`: esteso `run_extensible_features_e2e` con profilo Ollama + discovery mockata, creazione Skill e tool Python eseguito con `"Testa script"`, upload/parsing `DOCX`/`HTML`, Contextual Chunking `structural` preview e Step 4 Late Chunking diagnostic, Flowgraph `llm_rerank` + Agente inline (`+ Crea nuovo` Skill, Python tool, MCP, badge compatti entro larghezza fissa) + *Scheda tecnica v2* e responsiveness mobile (390×844) su tutte le viste, correggendo la regex HTML5 `/v` (`^[a-zA-Z0-9][a-zA-Z0-9._\-]{0,79}$`) rilevata da Chromium in `InlineResourceModal.tsx`.
