# 06: Late Chunking pluggable (HTTP late_chunking=true + extra locale optional) e Cross-Encoder locale opzionale

**What to build:** Implementare il vero **Late Chunking** tramite contratto pluggable `LateChunkingEmbedder` con due backend concreti (client HTTP nativo `late_chunking=true` a zero dipendenze pesanti e runner locale opzionale `.[local-ml]` con `transformers` + `torch` MPS/CPU caricato lazy) più il backend `cross_encoder_local` sul nodo `rerank`, mantenendo snella la base installata e bloccando chiaramente in validazione i profili non compatibili.

**Blocked by:** 04: Embedding locali adattivi (auto-dimensioni, cache isolata, limite token) e Reranking customizzabile (api_rerank + llm_rerank)

**Status:** ready-for-agent

- [ ] L'interfaccia `LateChunkingEmbedder` supporta il pooling per chunk dopo encoding full-document e valida esplicitamente che il profilo scelto dichiari `late_chunking` prima di pianificare o indicizzare
- [ ] Il backend HTTP invia richieste `late_chunking=true` compatibili (es. Jina/TEI compatibile) senza dipendenze locali pesanti ed è coperto da test HTTP end-to-end
- [ ] L'extra opzionale `.[local-ml]` (`transformers`, `torch` con rilevamento `mps`/`cpu`) viene importato solo on-demand per `LocalLateChunkingEmbedder` e per `cross_encoder_local`, restituendo un messaggio esplicativo di installazione se assente senza impattare la suite `pytest` standard
- [ ] Step 4 di *Documenti & Ingestion* e *Anteprima chunk* espongono l'opzione Late Chunking e la diagnostica di compatibilità del profilo
- [ ] Test dedicati con marker opzionale `@pytest.mark.local_ml` affiancano i test HTTP standard verdi di default
