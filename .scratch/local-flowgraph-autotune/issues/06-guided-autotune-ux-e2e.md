# 06: Esperienza guidata Auto-Tune nella toolbar FlowGraph e verifica E2E completa

**What to build:** Esporre un endpoint backend di suggerimento automatico per ispezionare il grafo FlowGraph corrente e generare preset e assi/controlli visuali adatti (`Veloce`, `Bilanciato`, `Approfondito`), proponendo `chunking.*` solo per pipeline puramente BM25 e indici compatibili dello stesso corpus per pipeline `dense`, `hybrid`, `mmr` o GraphRAG. Aggiungere il pulsante primario bilingue **Auto-Tune** nella toolbar principale di FlowGraph con vista **Guidata** (chip/range visuali senza JSON grezzi, selettore modalità Ottimizza vs Confronta grafi, CTA guidata se manca un Golden Dataset) affiancata alla vista **Avanzata**, e completare i test Playwright end-to-end locali.

**Blocked by:** 01 — Parità locale per embedding, validazione e preflight FlowGraph, 02 — LLM-as-a-Judge su provider locale del workspace e override per esperimento, 03 — Varianti strutturali (toggle ON/OFF pass-through, multi-grafo) e applicazione flessibile, 04 — Cache persistente dei trial e potatura intelligente a 2 fasi, 05 — Vincoli hard (latenza/costo/errori), filtro vincitore e frontiera di Pareto

**Status:** resolved

- [x] Il servizio di suggerimento automatico restituisce configurazioni valide per i preset `Veloce`, `Bilanciato` e `Approfondito` adattate ai nodi attivi nel grafo (con `chunking.*` solo su grafi puramente BM25 e indici compatibili su grafi densi/ibridi/MMR/GraphRAG).
- [x] Dalla toolbar di FlowGraph il pulsante **Auto-Tune** apre la vista **Guidata** in italiano e inglese, mostra una CTA diretta al Golden Dataset quando non ne esiste uno pronto e consente di configurare assi/toggle senza scrivere JSON a mano, con passaggio fluido alla modalità **Avanzata**.
- [x] I test Playwright end-to-end verificano in locale (zero OpenRouter, zero errori console) l'apertura di Auto-Tune, l'esecuzione dello sweep, il riuso della cache su secondo lancio, la visualizzazione dei badge **Pareto** e l'applicazione di una variante sul canvas FlowGraph.
