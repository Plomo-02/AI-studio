# 09: Scheda Tecnica v2 completa, Suite Playwright E2E estesa e gate finale di verifica

**What to build:** Allineare completamente la *Scheda tecnica v2* affinché esporti ogni nuova impostazione (profili AI, reranking custom, parser Office/HTML, Contextual/Late Chunking e inventario inline+esterno degli agenti), estendere la suite Playwright E2E su tutte le nuove viste e flussi end-to-end su desktop e mobile, e chiudere il gate unico pre-commit verde su `main`.

**Blocked by:** 05: Contextual Chunking componibile (structural + llm) con citazioni protette, cache persistente, budget ed Esperimenti, 06: Late Chunking pluggable (HTTP late_chunking=true + extra locale optional) e Cross-Encoder locale opzionale, 08: Configurazione inline sul nodo Agente (Skill on_demand/always_on, Tool Python/HTTP/built-in e MCP) con merge retrocompatibile

**Status:** ready-for-agent

- [ ] La *Scheda tecnica v2* include senza esporre segreti: profili/provider AI per ruolo e per nodo, parametri completi di `rerank`, configurazione di parsing Office/HTML (`source_url` incluso), `contextual_mode`/template/prompt, `late_chunking` e l'inventario unificato di Skill, tool Python, endpoint HTTP e MCP (`http`/`stdio`) di ogni agente
- [ ] La suite Playwright E2E verifica in workspace isolato (zero chiamate a pagamento, desktop e mobile): tab *Impostazioni* (profilo AI locale simulato, Skill e tool Python testato), stepper *Documenti & Ingestion* (upload `DOCX`/`CSV`/`HTML`, filtro `SearchablePicker`, *Opzioni avanzate*, anteprima Contextual chunk) e *Flowgraph Studio* (configurazione inline Agente + `+ Crea nuovo` + badge, `rerank` custom e *Scheda tecnica v2*)
- [ ] L'intero gate di verifica (`ruff`, `pytest`, `tsc --noEmit`, `vitest`, build Vite senza chunk oltre 500 kB, `check_advisor_contracts.py` e `check_workbench_e2e.py`) termina completamente verde
- [ ] Nessuna modifica è stata apportata a `src/raglab/advisor/` e tutta la specifica risulta tracciata e chiusa
