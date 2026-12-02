## Summary

AI Studio diventa un workbench AI locale ed estensibile end-to-end attraverso 5 track e 9 ticket (`01`–`09`) su `feat/extensible-local-ai-formats-agents`, mantenendo intatto `src/raglab/advisor/` (`0` diff vs `main`).

```diff
src/raglab/
├── providers.py                 # Registry profili multi-dialetto (openrouter, ollama, openai_compatible), discovery /v1/models + /api/tags
├── embeddings.py                # Auto-dimensioni, cache composita, max_embedding_tokens adattivo, $0.00 locale
├── late_chunking.py             # LateChunkingEmbedder (HTTP late_chunking=true + LocalLateChunkingEmbedder MPS/CPU lazy)
├── reranking.py                 # api_rerank, llm_rerank (JSON validato), cross_encoder_local lazy, score_threshold, instruction, text_field, blend_alpha
├── office_web_parsing.py        # Parser puro Python DOCX/XLSX/CSV/PPTX/HTML + URL snapshot anti-SSRF (<=3 redirect, 15s, 20 MiB)
├── contextual_chunking.py       # Contextual Chunking structural + llm su Chunk.retrieval_text (cache su disco, budget, cancellazione), grid-search Esperimenti
├── python_tools.py              # Registry + esecuzione isolata python -I (<=30s, <=256 KB), gate RAG_ALLOW_LOCAL_EXECUTION
├── agent_tools.py               # MCP http + stdio (env cifrato, cleanup deterministico, gate RAG_ALLOW_LOCAL_EXECUTION)
├── skills_store.py              # CRUD & import SKILL.md (YAML frontmatter + Markdown)
├── agent_runtime.py             # Skill always_on/on_demand + tool load_skill in Live Trace + merge deduplicato con nodi tools/mcp_tools/tools_merge
└── technical_export.py          # Scheda tecnica v2 con profili/ruoli, rerank custom, Office/HTML, Contextual/Late, inventario agenti e zero segreti

frontend/src/
├── SearchablePicker.tsx         # Picker accessibile con ricerca e chip di categoria
├── SetupPanel.tsx               # 3 tab (Provider AI & Modelli, Strumenti & Skill, Account & Beta)
├── ProviderProfilesPanel.tsx    # Profili AI, ruoli predefiniti, discovery modelli, header custom cifrati
├── SkillsPanel.tsx              # Libreria Skill SKILL.md + import
├── PythonToolsPanel.tsx         # Script Python custom + "Testa script" isolato
├── DocumentsIngestionPanel.tsx  # Stepper a 4 fasi + "Mostra tutte le fasi" + Step 4 Late Chunking
├── ChunkingPanel.tsx / ChunkPreview.tsx  # Opzioni avanzate contextual + separazione "Contesto aggiunto" / "Testo citabile originale"
├── DecisionFields.tsx           # Ispettore rerank custom + Opzioni avanzate + avvisi capacità
├── AgentFields.tsx / InlineResourceModal.tsx / GraphNode.tsx  # Configurazione inline Skill/Python/MCP + "+ Crea nuovo" + badge compatti
└── ExperimentPanel.tsx          # Grid-search contextual_mode (none, structural, llm)
```

### Controllo sicurezza & compatibilità

- **Advisor invariato (`git diff main...HEAD -- src/raglab/advisor/` = `0` righe):** `split_provider_override()` gestisce `provider_id` per `generate`, `multi_query` e `graph_agent` senza modificare i campi controllati da `require_complete`.
- **Execution & network gates:** `RAG_ALLOW_LOCAL_EXECUTION` protegge sia MCP `stdio` che `python -I`; `RAG_ALLOW_PRIVATE_PROVIDER_HOSTS` protegge host privati provider mentre `fetch_url_snapshot` blocca loopback/privati/link-local/multicast su host iniziale e redirect.
- **Zero caricamenti ML al boot:** `torch` e `transformers` sono nell'extra opzionale `.[local-ml]` e vengono importati solo on-demand in `late_chunking.py` / `reranking.py`.

## Evidence

- **Before (`main`):** supporto solo OpenRouter con tetto embedding hardcoded a `512` token, reranking fisso `/rerank`, solo Markdown/PDF, niente Contextual/Late Chunking, niente MCP `stdio` / Python custom / Skill `SKILL.md` configurabili dal nodo agente.
- **After (`feat/extensible-local-ai-formats-agents` @ gate completo post-fix):**
  - **Ruff lint:** `All checks passed!`
  - **Pytest:** `637 passed, 3 skipped in 84.77s` (`1` test solo Windows `test_atomic_storage_retries_temporary_windows_reader_lock`, `2` test opt-in `@pytest.mark.local_ml` auto-skippati senza `.[local-ml]`)
  - **Graph helpers:** `Graph helpers: rewrite esplicito, MMR, swap locale e migrazione verificati.`
  - **Vitest + TypeScript:** `Test Files 14 passed (14)`, `Tests 68 passed (68)` (`tsc -b && vite build`)
  - **Vite bundle size:** chunk JS massimo `210.91 kB` (`react-vendor`), `0` warning sopra `500 kB`
  - **Advisor contract Playwright:** `passed` (`desktop_mobile: passed`, `errors: []`, `openrouter_calls: 0`, `user_workspace_modified: false`)
  - **Playwright Workbench E2E (estesa Ticket 09):** `passed` (`desktop_and_mobile: passed`, `console_and_page_errors: 0`, `openrouter_calls: 0`, inclusa verifica regex HTML5 `/v` in `InlineResourceModal.tsx` e responsiveness mobile `390x844` su Flowgraph, Documenti, Impostazioni e Playground)
  - **Two-axis Code Review (`main...HEAD`):** verificati assenza diff su `src/raglab/advisor/`, integrità modelli `require_complete`, SSRF anti-redirect, secret masking API & Scheda tecnica v2, isolamento `python -I`, lazy import `.[local-ml]` e chiusura di tutti i ticket `01`–`09`.

## Merge Danger

**Door:** Two-way

Tutte le estensioni sui contratti esistenti (`ChunkConfig`, `EmbeddingConfig`, `RerankConfig`, `AgentConfig`, `LoopConfig`) sono retrocompatibili con default sicuri invariati rispetto al comportamento baseline su `main`.

**Blast Radius:** Medium

Tocchi trasversali su backend API, ingestion, runtime agenti e UI React (con bundle Vite rigenerato in locale, nessuna modifica a schema database distruttiva né a `src/raglab/advisor/`). Le funzionalità `stdio` e `python -I` richiedono opt-in esplicito tramite `RAG_ALLOW_LOCAL_EXECUTION=1`, e l'extra `.[local-ml]` resta facoltativo.
