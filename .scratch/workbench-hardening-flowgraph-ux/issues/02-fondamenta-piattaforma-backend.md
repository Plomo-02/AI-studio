# 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP

**What to build:** Consolidare le fondamenta di persistenza, sicurezza, configurazione e rete del backend così che ogni richiesta autenticata chiuda correttamente le connessioni SQLite, i database supportino concorrenza fluida in modalità WAL, i segreti cifrati condividano un unico `SecretStore` protetto con permessi `0600`, la piattaforma esponga una configurazione esplicita per host/origini/public URL/cookie (`SameSite=Lax`) pronta per la futura Fase C e le chiamate HTTP esterne riusino un client condiviso con connection pooling.

**Blocked by:** 01: Pulizia repository, riordino storico/documentazione e baseline Git su main

**Status:** ready-for-agent

- [ ] Ogni operazione sul database degli account chiude deterministicamente la propria connessione SQLite senza accumulare file descriptor aperti tra richieste autenticate consecutive
- [ ] Sia il database account sia i database dei workspace attivano modalità WAL, `busy_timeout` adeguato e `foreign_keys` attivi, con scrittura atomica coerente degli artefatti
- [ ] Host consentiti, origini ammesse, public base URL (usato dai callback OAuth) e politica cookie sono guidati da configurazione esplicita di piattaforma anziché liste `localhost` hardcoded, con cookie di sessione impostato a `SameSite=Lax` e `HttpOnly`
- [ ] Tutte le chiavi e credenziali cifrate (account OpenRouter, connessioni MCP, Decision Model Jev/Laya, tool HTTP personalizzati) passano attraverso un unico `SecretStore` con permessi file `0600`
- [ ] Le chiamate HTTP verso servizi esterni riusano un client condiviso con connection pooling e gestione pulita di timeout e chiusura
- [ ] I test di integrazione HTTP e piattaforma verificano chiusura connessioni, concorrenza WAL, configurazione Auth/Origin/cookie e persistenza segreti via `SecretStore`
