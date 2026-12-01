# 04: Embedding locali adattivi (auto-dimensioni, cache isolata, limite token) e Reranking customizzabile (api_rerank + llm_rerank)

**What to build:** Rendere gli embedding compatibili con qualsiasi modello e profilo locale rilevando automaticamente le dimensioni e adattando cache e limite token, e rendere il nodo `rerank` del Flowgraph completamente personalizzabile con supporto sia a endpoint `/rerank` HTTP sia a `LLM-as-a-Reranker` utilizzabile anche 100% in locale con Ollama.

**Blocked by:** 02: Registro Profili AI multi-dialetto (OpenRouter, Ollama, vLLM, OpenAI-compatible), discovery e sicurezza rete

**Status:** ready-for-agent

- [ ] La configurazione embedding supporta `provider_id`, rileva automaticamente la dimensionalità vettoriale dal profilo o dalla prima risposta e isola la cache su `(provider_id, base_url, model, dimensions, max_embedding_tokens)`
- [ ] Lo splitting dei chunk rispetta il limite `max_embedding_tokens` configurabile sul profilo embedder superando il tetto hardcoded `512` token di E5 quando il modello lo consente, ed esegue chiamate locali a costo `$0.00 (locale)`
- [ ] Il nodo `rerank` supporta selezione backend (`api_rerank`, `llm_rerank`, più segnaposto validato per `cross_encoder_local`), `provider_id`, `score_threshold`, istruzione/criterio custom, selezione campo (`canonical` vs `retrieval`), blend `alpha` e budget documenti/byte
- [ ] `llm_rerank` riordina i candidati usando un qualsiasi profilo chat (incluso Ollama locale) con validazione rigorosa degli indici/score JSON
- [ ] La validazione Flowgraph verifica la compatibilità delle capacità del profilo selezionato e segnala chiaramente alternative locali (`mmr` o `llm_rerank`) se il profilo non supporta `/rerank`
- [ ] Ispettore `rerank` aggiornato con controlli essenziali a vista e parametri esperti in *Opzioni avanzate*, coperto da test pytest su embedding adattivi e reranking custom
