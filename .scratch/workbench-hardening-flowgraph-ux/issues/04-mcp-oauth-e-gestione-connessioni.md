# 04: MCP OAuth reale in browser, resilienza registri ed eliminazione connessioni MCP e Decision Model

**What to build:** Rendere pienamente funzionante l'autorizzazione OAuth dei server MCP nei browser reali (Gmail, Notion, Linear e server custom), migliorare diagnosi errori e resilienza dei registri di connessioni ed esporre nella UI l'eliminazione delle connessioni MCP e Decision Model (Jev/Laya) già supportata lato backend.

**Blocked by:** 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP, 03: Fondamenta qualità frontend: client API unificato tipizzato, setup Vitest e comando unico di verifica pre-commit

**Status:** ready-for-agent

- [ ] Un redirect cross-site verso il callback OAuth MCP conserva la sessione autenticata (grazie a `SameSite=Lax`), completa lo scambio PKCE S256 e marca la connessione come autorizzata senza errore `401`
- [ ] Risposte token OAuth prive di `expires_in` o con `expires_in` nullo vengono gestite con una scadenza di fallback sicura senza eccezioni
- [ ] Eventuali errori specifici di configurazione OAuth (es. Client ID mancante o metadati non validi) vengono preservati e mostrati all'utente invece di essere sovrascritti da un messaggio generico
- [ ] La lista delle connessioni MCP e quella dei Decision Model ignorano eventuali file spuri non conformi presenti su disco invece di fallire con `500`
- [ ] L'utente può eliminare connessioni MCP e connessioni Jev/Laya direttamente dalla UI, aggiornando immediatamente selettore e stato di validazione del Flowgraph
- [ ] Test di integrazione HTTP/Platform coprono il flusso callback OAuth, `expires_in` nullo, messaggi di errore, file spuri e cancellazione delle connessioni
