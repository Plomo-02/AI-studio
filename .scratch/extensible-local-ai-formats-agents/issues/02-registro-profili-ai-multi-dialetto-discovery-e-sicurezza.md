# 02: Registro Profili AI multi-dialetto (OpenRouter, Ollama, vLLM, OpenAI-compatible), discovery e sicurezza rete

**What to build:** Permettere di configurare in *Impostazioni* più profili AI oltre a OpenRouter (`Ollama`, `vLLM`, `LM Studio` e server OpenAI-compatible) con discovery automatica dei modelli, assegnazione indipendente per ruolo, override sul singolo nodo Flowgraph, normalizzazione del dialetto HTTP, policy di sicurezza localhost vs LAN e contabilità economica a costo zero locale.

**Blocked by:** 01: SearchablePicker trasversale, Progressive Disclosure e riorganizzazione di Impostazioni & Documenti

**Status:** resolved

- [x] Gli utenti possono creare, modificare, testare ed eliminare profili AI per workspace con segreti ed header custom cifrati, scegliendo tipo (`openrouter`, `ollama`, `openai_compatible`), `base_url`, chiave opzionale, timeout, path endpoint opzionali e parametri base di generazione
- [x] Il pulsante **"Testa connessione & carica modelli"** interroga `/v1/models` con fallback automatico `/api/tags` per Ollama e aggiorna le capacità dichiarate (`chat`, `embeddings`, `vision`, `rerank`, `late_chunking`)
- [x] `localhost`, `127.0.0.1` e `::1` sono ammessi di default nei profili AI, mentre host LAN privati richiedono opt-in esplicito tramite configurazione di piattaforma
- [x] I payload inviati a `ollama` e `openai_compatible` omettono i campi specifici OpenRouter (evitando errori HTTP `400`) e commutano automaticamente il parsing PDF `openrouter_pdf` su `vision` PNG locale
- [x] Le chiamate verso profili locali registrano costo zero locale (`$0.00 (locale)`) senza marcare la run o il Confronto A/B come costo parziale o sconosciuto
- [x] Gli utenti possono assegnare un profilo predefinito per ruolo e fare override con un selettore ricercabile direttamente sui nodi Flowgraph e nei modelli locali senza prefisso `provider/`
- [x] Test HTTP backend e unitari frontend verificano CRUD, discovery, guardie SSRF LAN, dialetti e contabilità locale

## Comments

- **Backend (`src/raglab/providers.py`, `config.py`, `pipeline_models.py`, `agent_models.py`, `pdf_models.py`, `knowledge/agent.py`, `generation.py`, `pdf_ai.py`, `document_parsing.py`, `markdown_parsing.py`, `pipeline.py`, `metrics.py`, `storage.py`, `service.py`, `composable.py`, `agent_runtime.py`, `api.py`):** implementato il registro profili AI per workspace (`openrouter` integrato + profili `ollama` e `openai_compatible` con `api_key` e `custom_headers` cifrati tramite `SecretStore` e mascherati in lettura), `RoleDefaults`, guardia SSRF con loopback consentito di default e opt-in `RAG_ALLOW_PRIVATE_PROVIDER_HOSTS`, discovery `/v1/models` con fallback `/api/tags` per Ollama, normalizzazione dialetti payload, switch automatico `openrouter_pdf` -> `vision` PNG su profili locali, contabilità `$0.00` (`cost_source="local"`, `cost_note="Locale ($0.00)"`) senza `cost_partial`, e rilassamento di `ModelName` per modelli locali (`^\S+$`) + `provider_id` sui nodi LLM/agenti/router/rewrite/parse.
- **Frontend (`frontend/src/providerCapabilities.ts`, `ProviderProfilesPanel.tsx`, `ProviderOverrideField.tsx`, `SetupPanel.tsx`, `AgentFields.tsx`, `DecisionFields.tsx`, `MemoryFields.tsx`, `GraphStudio.tsx`, `RunHistoryCompare.tsx`, `main.tsx`, `types.ts`):** aggiunto pannello CRUD profili AI con `SearchablePicker`, pulsante **"Testa connessione & carica modelli"**, cassetto *Opzioni avanzate*, assegnazione ruoli predefiniti, selettore `provider_id` sugli ispettori dei nodi Flowgraph e visualizzazione `$0.000000 (locale)` in storico/confronto/metriche.
- **Verifiche:** `ruff check src tests` (All checks passed!), `pytest -q tests/test_ai_providers.py tests/test_graph_pipeline.py tests/test_core_ai_reliability.py` (`44 passed`), `npx tsc --noEmit`, `npm test` (`11` file / `55` test passati inclusi 4 nuovi test in `providerCapabilities.test.ts`), `npm run build` ok senza warning chunk `> 500 kB`.
