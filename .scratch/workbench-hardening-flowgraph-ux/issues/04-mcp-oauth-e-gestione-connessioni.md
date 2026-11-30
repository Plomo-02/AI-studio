# 04: MCP OAuth reale in browser, resilienza registri ed eliminazione connessioni MCP e Decision Model

**What to build:** Rendere pienamente funzionante l'autorizzazione OAuth dei server MCP nei browser reali (Gmail, Notion, Linear e server custom), migliorare diagnosi errori e resilienza dei registri di connessioni ed esporre nella UI l'eliminazione delle connessioni MCP e Decision Model (Jev/Laya) già supportata lato backend.

**Blocked by:** 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP, 03: Fondamenta qualità frontend: client API unificato tipizzato, setup Vitest e comando unico di verifica pre-commit

**Status:** resolved

- [x] Un redirect cross-site verso il callback OAuth MCP conserva la sessione autenticata (grazie a `SameSite=Lax`), completa lo scambio PKCE S256 e marca la connessione come autorizzata senza errore `401`
- [x] Risposte token OAuth prive di `expires_in` o con `expires_in` nullo vengono gestite con una scadenza di fallback sicura senza eccezioni
- [x] Eventuali errori specifici di configurazione OAuth (es. Client ID mancante o metadati non validi) vengono preservati e mostrati all'utente invece di essere sovrascritti da un messaggio generico
- [x] La lista delle connessioni MCP e quella dei Decision Model ignorano eventuali file spuri non conformi presenti su disco invece di fallire con `500`
- [x] L'utente può eliminare connessioni MCP e connessioni Jev/Laya direttamente dalla UI, aggiornando immediatamente selettore e stato di validazione del Flowgraph
- [x] Test di integrazione HTTP/Platform coprono il flusso callback OAuth, `expires_in` nullo, messaggi di errore, file spuri e cancellazione delle connessioni

## Comments

- **mcp_oauth.py:** Aggiunto `_parse_expires_in` per gestire `expires_in` assente, `None`, booleano o non numerico con fallback sicuro a `3600.0`; preservati i dettagli specifici di errore (`ValueError`, `KeyError`, status HTTP e `error`/`error_description` OAuth, inclusa la pagina di callback HTML escapata) in `discover()`, `authorize()`, `callback()` e `access_token()`; protetto il registro `pending` con `RLock` e resi null-safe i campi lista/stringa dei metadati OAuth.
- **agent_tools.py, decisions.py, endpoint_tools.py:** Validazione strutturale al caricamento e skip resiliente di file spuri/malformati/non-UUID nelle funzioni di listing con ordinamento deterministico; aggiunto `DELETE /api/tools/endpoints/{identifier}` mantenendo la compatibilità `POST .../delete`.
- **Frontend (`MCPConnections.tsx`, `DecisionFields.tsx`, `workspace.css`):** Aggiunto pulsante *Elimina connessione* con conferma inline (`Conferma eliminazione` / `Annulla`), chiamata `api.delete(...)`, aggiornamento immediato del selettore e notifica `onRegistryChange?.()` per rieseguire la validazione Flowgraph.
