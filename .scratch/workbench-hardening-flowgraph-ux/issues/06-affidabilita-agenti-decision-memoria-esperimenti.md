# 06: Affidabilità motori AI core: retrieval configurabile per Self-RAG/ReAct, costi/score Jev/Laya, memoria agenti ed esperimenti grid-search

**What to build:** Risolvere i bug funzionali e le limitazioni nei motori AI core (escluso il Consulente): permettere la scelta del metodo di retrieval (`bm25`, `dense`, `hybrid`) su `self_rag` e sul tool `search` degli agenti ReAct, proteggere `reflection_agent` senza indice, correggere costi e score di Jev/Laya, completare la visibilità della memoria usata dagli agenti e correggere pianificazione e budget holdout negli esperimenti grid-search.

**Blocked by:** 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP, 05: Lock granulari, job asincroni leggeri, thread-safety e cancellazione reale Flowgraph (cancelled)

**Status:** ready-for-agent

- [ ] I nodi `self_rag` e il tool `search` degli agenti ReAct permettono di configurare il metodo di retrieval (`bm25`, `dense`, `hybrid`) sia nei contratti API sia nell'ispettore UI, eseguendo realmente il metodo scelto invece del solo BM25
- [ ] Il nodo `reflection_agent` privo di indice collegato non solleva eccezioni se il modello richiede un nuovo retrieval, gestendo il vincolo in modo esplicito e tracciato
- [ ] I nodi Decision Model (Jev/Laya) gestiscono risposte `score` prive di campo `confidence` separato senza errori, espongono l'artefatto `decision` nella trace/report e non azzerano il costo OpenRouter noto della run (distinguendo costo noto cumulato e presenza di costi sconosciuti)
- [ ] La pianificazione di un esperimento grid-search valida e stima le chiamate anche quando gli assi includono il chunking, e lo split test/holdout si arresta al raggiungimento del budget esattamente come lo split dev
- [ ] Quando un agente utilizza la memoria conversazionale senza nodo Query Rewrite, il report top-level della run include i metadati della memoria usata; in preflight, il superamento del budget memoria produce sempre un warning esplicito leggibile
- [ ] Test backend coprono ogni singolo caso sopra (retrieval dense/hybrid su agenti, reflection senza indice, Jev/Laya score e costi parziali, chunking sweep + holdout budget, report memoria agenti)
