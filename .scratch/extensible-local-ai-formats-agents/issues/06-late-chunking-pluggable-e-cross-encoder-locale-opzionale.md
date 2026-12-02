# 06: Late Chunking pluggable (HTTP late_chunking=true + extra locale optional) e Cross-Encoder locale opzionale

**What to build:** Implementare il vero **Late Chunking** tramite contratto pluggable `LateChunkingEmbedder` con due backend concreti (client HTTP nativo `late_chunking=true` a zero dipendenze pesanti e runner locale opzionale `.[local-ml]` con `transformers` + `torch` MPS/CPU caricato lazy) più il backend `cross_encoder_local` sul nodo `rerank`, mantenendo snella la base installata e bloccando chiaramente in validazione i profili non compatibili.

**Blocked by:** 04: Embedding locali adattivi (auto-dimensioni, cache isolata, limite token) e Reranking customizzabile (api_rerank + llm_rerank)

**Status:** resolved

- [x] L'interfaccia `LateChunkingEmbedder` supporta il pooling per chunk dopo encoding full-document e valida esplicitamente che il profilo scelto dichiari `late_chunking` prima di pianificare o indicizzare
- [x] Il backend HTTP invia richieste `late_chunking=true` compatibili (es. Jina/TEI compatibile) senza dipendenze locali pesanti ed è coperto da test HTTP end-to-end
- [x] L'extra opzionale `.[local-ml]` (`transformers`, `torch` con rilevamento `mps`/`cpu`) viene importato solo on-demand per `LocalLateChunkingEmbedder` e per `cross_encoder_local`, restituendo un messaggio esplicativo di installazione se assente senza impattare la suite `pytest` standard
- [x] Step 4 di *Documenti & Ingestion* e *Anteprima chunk* espongono l'opzione Late Chunking e la diagnostica di compatibilità del profilo
- [x] Test dedicati con marker opzionale `@pytest.mark.local_ml` affiancano i test HTTP standard verdi di default

## Comments

- `pyproject.toml`: aggiunto extra opzionale `local-ml = ["transformers>=4.44,<5", "torch>=2.4,<3"]` e registrato il marker pytest `local_ml`.
- `src/raglab/late_chunking.py`, `src/raglab/embeddings.py`, `src/raglab/reranking.py`, `src/raglab/graphs.py`, `src/raglab/api.py`: implementati `LateChunkingEmbedder`, `HttpLateChunkingEmbedder` (`late_chunking=True` via client pooled + dialetto pulito), `LocalLateChunkingEmbedder` (import lazy con auto-rilevamento `mps`/`cpu` e mean-pooling su token span), validazione anticipata capacità `late_chunking` e implementazione `cross_encoder_local` con fallback diagnostico chiaro quando `.[local-ml]` non è installato.
- Frontend: esteso `frontend/src/providerCapabilities.ts` con `checkLateChunkingCapability`, Step 4 di `DocumentsIngestionPanel.tsx` con selettore Late Chunking (`off`/`http`/`local`) e diagnostica profilo, e `ChunkingPanel.tsx` con diagnostica compatibilità embedding/Late Chunking.
- Verifiche: `tests/test_late_chunking.py` (`6 passed, 2 skipped` con marker `@pytest.mark.local_ml`), `providerCapabilities.test.ts`, e `bash scripts/verify.sh` verde senza chunk `> 500 kB`.
