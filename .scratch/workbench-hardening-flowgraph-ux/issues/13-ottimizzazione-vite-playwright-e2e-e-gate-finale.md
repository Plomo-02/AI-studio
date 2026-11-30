# 13: Code-splitting Vite, prestazioni canvas, suite Playwright E2E riallineata e gate finale di verifica

**What to build:** Chiudere il consolidamento ingegneristico ottimizzando il bundle frontend (eliminando i warning > 500 kB) e la memoizzazione dei nodi del canvas, riallineando ed eseguendo l'intera suite Playwright E2E su desktop e mobile per il nuovo Flowgraph Studio e workspace, e verificando il passaggio completo del gate unico pre-commit.

**Blocked by:** 04: MCP OAuth reale in browser, resilienza registri ed eliminazione connessioni MCP e Decision Model, 06: Affidabilità motori AI core: retrieval configurabile per Self-RAG/ReAct, costi/score Jev/Laya, memoria agenti ed esperimenti grid-search, 07: Scheda tecnica v2 per coding agent: modalità bozza, fedeltà parametri, Copia Markdown e riepilogo ultima run, 09: CRUD completo risorse (versioni Flowgraph, conversazioni, Golden Dataset, run) e protezione indici/GraphRAG, 11: Flowgraph Debugging & Live Execution: validazione multi-errore cliccabile, persistenza overlay run, live edges e auto-reconnect anti-409, 12: Storico Run arricchito e Confronto A/B side-by-side nella vista Risultati

**Status:** ready-for-agent

- [ ] La build Vite usa lazy-loading sui pannelli pesanti e `manualChunks` mirati, completando senza alcun warning di chunk oltre 500 kB e senza doppie importazioni di fogli di stile React Flow
- [ ] I nodi del canvas mantengono una memoizzazione effettiva evitando ricreazioni superflue delle callback a ogni render durante drag e selezione
- [ ] Gli script Playwright E2E sono aggiornati al nuovo layout Flowgraph Studio e shell full-page e passano su desktop e mobile in workspace temporaneo isolato con zero errori JavaScript e zero chiamate OpenRouter a pagamento di default
- [ ] La verifica E2E include esplicitamente: shortcut Flowgraph non attivi dietro altre viste, stato vuoto Conoscenza, auto-splicing, drag-and-drop senza reset zoom, validazione cliccabile in bozza, auto-reconnect anti-`409`, Confronto A/B, CRUD UI e Scheda tecnica (bozza, copia, stampa)
- [ ] Il comando unico locale di verifica (`ruff`, `pytest`, `tsc --noEmit`, `vitest`, build Vite) termina completamente verde
