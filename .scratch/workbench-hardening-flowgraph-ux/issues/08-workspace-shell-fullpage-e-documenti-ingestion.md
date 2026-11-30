# 08: Workspace Shell non-modale, topbar Conversazione/Memoria, sezione Documenti & Ingestion e Consulente dietro toggle Beta

**What to build:** Trasformare la shell del workspace in una navigazione full-page fluida (eliminando il modal unico bloccante), portare il selettore compatto Conversazione/Memoria nella topbar globale, separare il flusso documentale in una vista dedicata *Documenti & Ingestion* distinta da *Impostazioni*, mettere il Consulente dietro toggle Beta, correggere i bug di shell/empty-state e ripulire il CSS legacy e i font bloccanti offline.

**Blocked by:** 03: Fondamenta qualità frontend: client API unificato tipizzato, setup Vitest e comando unico di verifica pre-commit, 05: Lock granulari, job asincroni leggeri, thread-safety e cancellazione reale Flowgraph (cancelled)

**Status:** ready-for-agent

- [ ] Tutte le sezioni (`Flowgraph`, `Documenti & Ingestion`, `Risultati / Playground`, `Conoscenza`, `Golden Dataset`, `Impostazioni`) si aprono come viste full-page reali nella shell principale con rail laterale sempre cliccabile, indicatore attivo coerente e URL hash sincronizzato (refresh e tasto Indietro del browser preservano la vista)
- [ ] L'avatar utente nella rail è cliccabile e apre un menu account con profilo e logout
- [ ] Il selettore compatto **Conversazione / Memoria** risiede nella topbar globale ed è usabile in modo coerente da Flowgraph, Playground e GraphRAG senza rubare altezza al canvas
- [ ] Upload file, gestione importazioni, configurazione/predefiniti di parsing, anteprima, chunking e versioni indice vivono in **Documenti & Ingestion** (collegati ai job asincroni e con reset dello stato temporaneo di re-parsing e guard sicuro su `explicit_headers`), mentre **Impostazioni** contiene solo account, chiave/modelli OpenRouter, connessioni MCP/Jev-Laya e toggle Beta
- [ ] Il **Consulente** è nascosto di default dalla rail e riattivabile tramite un toggle *Beta / In pausa* in Impostazioni, senza modificare il backend del Consulente
- [ ] Un workspace vuoto mostra un onboarding chiaro con CTA dirette verso *Documenti & Ingestion* e *Impostazioni*, e aprire *Conoscenza* senza indici mostra uno stato vuoto dedicato anziché cadere nel form Playground
- [ ] I selettori CSS morti della vecchia sidebar e il caricamento bloccante di font remoti sono rimossi, e gli errori globali dell'app sono visibili anche nella vista Flowgraph
