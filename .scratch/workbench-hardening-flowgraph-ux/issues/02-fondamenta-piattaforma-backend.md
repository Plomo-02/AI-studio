# 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP

**What to build:** Consolidare le fondamenta di persistenza, sicurezza, configurazione e rete del backend così che ogni richiesta autenticata chiuda correttamente le connessioni SQLite, i database supportino concorrenza fluida in modalità WAL, i segreti cifrati condividano un unico `SecretStore` protetto con permessi `0600`, la piattaforma esponga una configurazione esplicita per host/origini/public URL/cookie (`SameSite=Lax`) pronta per la futura Fase C e le chiamate HTTP esterne riusino un client condiviso con connection pooling.

**Blocked by:** 01: Pulizia repository, riordino storico/documentazione e baseline Git su main

**Status:** resolved

- [x] Ogni operazione sul database degli account chiude deterministicamente la propria connessione SQLite senza accumulare file descriptor aperti tra richieste autenticate consecutive
- [x] Sia il database account sia i database dei workspace attivano modalità WAL, `busy_timeout` adeguato e `foreign_keys` attivi, con scrittura atomica coerente degli artefatti
- [x] Host consentiti, origini ammesse, public base URL (usato dai callback OAuth) e politica cookie sono guidati da configurazione esplicita di piattaforma anziché liste `localhost` hardcoded, con cookie di sessione impostato a `SameSite=Lax` e `HttpOnly`
- [x] Tutte le chiavi e credenziali cifrate (account OpenRouter, connessioni MCP, Decision Model Jev/Laya, tool HTTP personalizzati) passano attraverso un unico `SecretStore` con permessi file `0600`
- [x] Le chiamate HTTP verso servizi esterni riusano un client condiviso con connection pooling e gestione pulita di timeout e chiusura
- [x] I test di integrazione HTTP e piattaforma verificano chiusura connessioni, concorrenza WAL, configurazione Auth/Origin/cookie e persistenza segreti via `SecretStore`

## Comments

- **Implementation summary (2026-11-30):**
  - `src/raglab/storage.py`: added `configure_sqlite` (`PRAGMA busy_timeout=10000`, `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`) and shared `atomic_write` helper (`flush`, `os.fsync`, `os.replace` retry) used by `write_json` and `Store.put_bytes`.
  - `src/raglab/accounts.py`: converted `Accounts.db()` to a `@contextmanager` closing connections in `finally` and configuring WAL/pragmas; protected `Accounts.transient_keys` with `self.lock`.
  - `src/raglab/config.py`, `.env.example`, `src/raglab/platform.py`, `src/raglab/api.py`, `src/raglab/mcp_oauth.py`: extracted `PlatformConfig.from_env()` (`RAGLAB_ALLOWED_HOSTS`, `RAGLAB_ALLOWED_ORIGINS`, `RAGLAB_PUBLIC_BASE_URL`, `RAGLAB_COOKIE_SAMESITE`, `RAGLAB_COOKIE_SECURE`), defaulted session cookie to `SameSite=Lax` + `HttpOnly`, removed hardcoded `localhost` host/origin lists, and wired `public_base_url` into MCP OAuth `redirect_uri`.
  - `src/raglab/secrets.py`: added unified `SecretStore` enforcing `0700` directory and `0600` key file permissions, and migrated `accounts.py`, `agent_tools.py`, `mcp_oauth.py`, `decisions.py`, and `endpoint_tools.py` while preserving Fernet format compatibility.
  - `src/raglab/http_client.py`: added thread-safe shared HTTP pool (`get_http_client`, `pooled_client`, `close_http_clients`) with `httpx.Limits(max_connections=100, max_keepalive_connections=20)`, `atexit` and FastAPI lifespan shutdown, and migrated outbound calls in `platform.py`, `generation.py`, `embeddings.py`, `reranking.py`, `pdf_ai.py`, `agent_tools.py`, `mcp_oauth.py`, `decisions.py`, and `endpoint_tools.py`.
- **Verification:**
  - `ruff check src tests`: passed (`All checks passed!`).
  - `pytest -q tests/test_platform_foundation.py tests/test_user_platform.py tests/test_decisions_loops_live.py tests/test_endpoint_tools.py tests/test_service_storage.py`: 67 passed.
  - Full `pytest -q` in worktree: 495 passed, 1 skipped, 5 failed solely due to gitignored `documentazione/valutazioni/` JSON archives absent from the fresh git worktree (identical to baseline).
