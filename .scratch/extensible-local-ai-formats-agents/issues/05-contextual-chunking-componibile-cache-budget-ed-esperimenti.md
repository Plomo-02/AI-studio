# 05: Contextual Chunking componibile (structural + llm) con citazioni protette, cache persistente, budget ed Esperimenti

**What to build:** Introdurre il **Contextual Chunking** come arricchimento componibile attivabile sopra qualsiasi strategia base di splitting, in modalità `structural` (deterministica a costo zero) o `llm` (con cache persistente, piano e budget esplicito `max_contextual_calls` in job asincrono cancellabile), preservando intatti `Chunk.text` e `SourceRange` per le citazioni e confrontabile negli Esperimenti grid-search.

**Blocked by:** 02: Registro Profili AI multi-dialetto (OpenRouter, Ollama, vLLM, OpenAI-compatible), discovery e sicurezza rete, 03: Parser Office e Web in puro Python (DOCX, XLSX, CSV, PPTX, HTML file e URL snapshot anti-SSRF)

**Status:** ready-for-agent

- [ ] `Chunk` mantiene separati `text`/`SourceRange` originali (citazioni e apertura documento invariati) dal testo contestualizzato `retrieval_text` usato da BM25, embedding e opzionalmente reranking
- [ ] Qualsiasi strategia di chunking base può attivare `contextual_mode` (`none`, `structural`, `llm`) con template strutturale o prompt LLM e profilo provider configurabili nelle *Opzioni avanzate*
- [ ] La modalità `llm` usa cache persistente su disco per chunk, calcola un piano pre-esecuzione con unità già in cache, rispetta `max_contextual_calls` (anche per modelli locali) e supporta cancellazione cooperativa nel job asincrono
- [ ] *Anteprima chunk* distingue chiaramente *Contesto aggiunto* e *Testo citabile originale* prima dell'applicazione sull'intero corpus
- [ ] Gli *Esperimenti* grid-search possono confrontare `contextual_mode` (`none`, `structural`, `llm`) sul Golden Dataset includendo le chiamate di contesto nella stima del piano
- [ ] Test pytest verificano invarianza citazioni/`SourceRange`, cache persistente, budget, cancellazione e retrieval su `retrieval_text`
