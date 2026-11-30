# 03: Fondamenta qualità frontend: client API unificato tipizzato, setup Vitest e comando unico di verifica pre-commit

**What to build:** Sostituire tutti i wrapper `fetch` duplicati nel frontend con un unico client API tipizzato affidabile (incluso supporto `DELETE`, normalizzazione errori FastAPI e gestione `401`), introdurre test unitari veloci con Vitest sui moduli puri di logica Flowgraph e client API, ed esporre un comando unico locale di verifica utilizzabile prima di ogni commit.

**Blocked by:** 01: Pulizia repository, riordino storico/documentazione e baseline Git su main

**Status:** ready-for-agent

- [ ] Esiste un unico client API frontend tipizzato che supporta `GET`, `POST`, `PUT`, `DELETE` e `FormData`, sostituendo tutti i wrapper `fetch` duplicati nei componenti esistenti
- [ ] Il client API normalizza in modo leggibile gli errori FastAPI con `detail` a stringa o ad array (`422`) e gestisce risposte `5xx` non-JSON senza sollevare errori di parsing
- [ ] Una risposta `401` su sessione scaduta viene intercettata centralmente riportando l'utente in modo pulito alla schermata di accesso
- [ ] Vitest è configurato ed eseguibile in locale con test unitari verdi sul client API unificato e sulle trasformazioni pure del Flowgraph esistenti
- [ ] Esiste un comando unico locale di verifica che esegue `ruff`, `pytest`, typecheck TypeScript e `vitest` con esito verde su tutta la codebase
