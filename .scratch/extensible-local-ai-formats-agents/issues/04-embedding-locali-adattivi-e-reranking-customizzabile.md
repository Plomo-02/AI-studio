# 04: Embedding locali adattivi (auto-dimensioni, cache isolata, limite token) e Reranking customizzabile (api_rerank + llm_rerank)

**What to build:** Rendere gli embedding compatibili con qualsiasi modello e profilo locale rilevando automaticamente le dimensioni e adattando cache e limite token, e rendere il nodo `rerank` del Flowgraph completamente personalizzabile con supporto sia a endpoint `/rerank` HTTP sia a `LLM-as-a-Reranker` utilizzabile anche 100% in locale con Ollama.

**Blocked by:** 02: Registro Profili AI multi-dialetto (OpenRouter, Ollama, vLLM, OpenAI-compatible), discovery e sicurezza rete

**Status:** resolved

- [x] La configurazione embedding supporta `provider_id`, rileva automaticamente la dimensionalità vettoriale dal profilo o dalla prima risposta e isola la cache su `(provider_id, base_url, model, dimensions, max_embedding_tokens)`
- [x] Lo splitting dei chunk rispetta il limite `max_embedding_tokens` configurabile sul profilo embedder superando il tetto hardcoded `512` token di E5 quando il modello lo consente, ed esegue chiamate locali a costo `$0.00 (locale)`
- [x] Il nodo `rerank` supporta selezione backend (`api_rerank`, `llm_rerank`, più segnaposto validato per `cross_encoder_local`), `provider_id`, `score_threshold`, istruzione/criterio custom, selezione campo (`canonical` vs `retrieval`), blend `alpha` e budget documenti/byte
- [x] `llm_rerank` riordina i candidati usando un qualsiasi profilo chat (incluso Ollama locale) con validazione rigorosa degli indici/score JSON
- [x] La validazione Flowgraph verifica la compatibilità delle capacità del profilo selezionato e segnala chiaramente alternative locali (`mmr` o `llm_rerank`) se il profilo non supporta `/rerank`
- [x] Ispettore `rerank` aggiornato con controlli essenziali a vista e parametri esperti in *Opzioni avanzate*, coperto da test pytest su embedding adattivi e reranking custom

## Comments

Implementato in TDD su branch `feat/ext-04-embeddings-rerank`:
- **Embedding adattivi (`src/raglab/embeddings.py`, `chunking.py`, `splitters.py`, `providers.py`, `pipeline.py`):** esteso `EmbeddingConfig` con `provider_id`, `base_url`, `dimensions` opzionale con auto-rilevamento dal profilo o dalla prima risposta HTTP e persistenza su `Store`, `max_embedding_tokens` (`64..32768`, default `512`), e isolamento della cache in `semantic_hash()` su `(provider_id, base_url, model, dimensions, max_embedding_tokens)` preservando l'hash legacy di default. Parametrizzato `max_embedding_tokens` in `chunking.py` e `splitters.py` superando il limite fisso `512` e garantendo accounting `$0.00 (locale)` senza `cost_partial`.
- **Reranking customizzabile (`src/raglab/reranking.py`, `pipeline_models.py`, `graphs.py`, `graph_studio.py`, `composable.py`, `service.py`):** esteso `RerankConfig` con `mode` (`api_rerank`, `llm_rerank`, `cross_encoder_local`), `score_threshold`, `instruction`, `text_field` (`canonical` vs `retrieval`), `blend_alpha`; implementato `/rerank` multi-provider, `llm_rerank` su profili chat (incluso Ollama) con validazione JSON rigorosa (`{results: [{index, score}]}` / `{ranking: [{index, score}]}`), placeholder `ConfigurationError` per `cross_encoder_local`, e validazione capacità Flowgraph con suggerimento esplicito di `llm_rerank` o `mmr`.
- **UI Ispettore (`frontend/src/DecisionFields.tsx`, `frontend/src/providerCapabilities.ts`, `frontend/src/GraphStudio.tsx`, `frontend/src/workspace.css`):** aggiunto `RerankFields` con `ProviderOverrideField`, controlli essenziali in alto, warning inline di compatibilità capacità (`checkRerankProviderCapability`) e cassetto collassabile *Opzioni avanzate*.
