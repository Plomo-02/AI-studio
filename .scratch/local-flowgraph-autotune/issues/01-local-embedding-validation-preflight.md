# 01: Parità locale per embedding, validazione e preflight FlowGraph

**What to build:** Risolvere la configurazione di embedding dal registro profili del workspace in tutti i punti di validazione FlowGraph, preflight delle esecuzioni, pianificazione degli esperimenti, planner/preparazione GraphRAG e semantic chunking (con fallback trasparente alle variabili d'ambiente). Aggiornare la verifica delle capacità provider per controllare nodo per nodo i profili risolti ed esporre `requires_llm` nel piano, permettendo al pulsante Esegui di FlowGraph di abilitarsi su `can_run` anche quando i singoli nodi usano override locali. Mantenere i tool Python ed MCP `stdio` dietro opt-in di piattaforma con messaggio esplicativo chiaro nell'interfaccia.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] Con profilo Embedding locale (es. Ollama) configurato nel workspace e senza `OPENROUTER_API_KEY`, indicizzazione semantica, validazione FlowGraph (`dense`, `hybrid`, `mmr`, GraphRAG vettoriale) ed esecuzione locale risultano pronte (`dense_ready: true`, `can_run: true`) e completano localmente.
- [x] Il semantic chunking risolve il profilo Embedding del workspace senza richiedere variabili d'ambiente OpenRouter.
- [x] Un FlowGraph con default globale OpenRouter privo di API key ma nodo LLM configurato con override locale risulta eseguibile (`can_run: true`) e sblocca il pulsante Esegui; se un nodo attivo non ha credenziali risolte, la validazione restituisce `can_run: false` con avviso esplicito privo di riferimenti hardcoded impropri a OpenRouter.
- [x] L'opt-in per sottoprocessi locali (tool Python e MCP `stdio`) resta disabilitato di default e mostra in UI una guida chiara su come abilitarlo.
