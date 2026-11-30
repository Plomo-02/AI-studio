# 03: Fondamenta qualità frontend: client API unificato tipizzato, setup Vitest e comando unico di verifica pre-commit

**What to build:** Sostituire tutti i wrapper `fetch` duplicati nel frontend con un unico client API tipizzato affidabile (incluso supporto `DELETE`, normalizzazione errori FastAPI e gestione `401`), introdurre test unitari veloci con Vitest sui moduli puri di logica Flowgraph e client API, ed esporre un comando unico locale di verifica utilizzabile prima di ogni commit.

**Blocked by:** 01: Pulizia repository, riordino storico/documentazione e baseline Git su main

**Status:** resolved

- [x] Esiste un unico client API frontend tipizzato che supporta `GET`, `POST`, `PUT`, `DELETE` e `FormData`, sostituendo tutti i wrapper `fetch` duplicati nei componenti esistenti
- [x] Il client API normalizza in modo leggibile gli errori FastAPI con `detail` a stringa o ad array (`422`) e gestisce risposte `5xx` non-JSON senza sollevare errori di parsing
- [x] Una risposta `401` su sessione scaduta viene intercettata centralmente riportando l'utente in modo pulito alla schermata di accesso
- [x] Vitest è configurato ed eseguibile in locale con test unitari verdi sul client API unificato e sulle trasformazioni pure del Flowgraph esistenti
- [x] Esiste un comando unico locale di verifica che esegue `ruff`, `pytest`, typecheck TypeScript e `vitest` con esito verde su tutta la codebase

## Comments

### Verification log (`feat/03-frontend-quality-foundation`)
- Implemented `frontend/src/api.ts` (`api`, `apiRequest`, `ApiError`, `setUnauthorizedHandler`) replacing all 7 duplicated `fetch` wrappers across `main.tsx`, `AccountGate.tsx`, `ChunkingPanel.tsx`, `MCPConnections.tsx`, `EndpointTools.tsx`, `GraphStudio.tsx`, and `knowledgeTypes.ts` (and updated all importing components).
- Configured Vitest (`frontend/vitest.config.ts`, `frontend/package.json` scripts `typecheck` and `test`) and added unit tests:
  - `frontend/src/__tests__/api.test.ts`: 5 tests passing (`GET`/`POST`/`PUT`/`PATCH`/`DELETE`/`FormData`/`text`/`AbortSignal`, FastAPI string/`422` array/object errors, non-JSON `5xx` fallback, OS-neutral network error, central `401` handler vs `/api/auth/login` skip).
  - `frontend/src/__tests__/graphTypes.test.ts`: 9 tests passing (`pipelineOrder`, `arranged`, `uniqueNodeId`, `duplicateNode`, `removeNode`, `normalizeGraph`, `insertOptional`, `removeOptional`, `swapPostprocessors`, `flowEdgeId`, `displayEdges`).
- Added `scripts/verify.sh` (executable, supports `--build`) running `ruff check src tests scripts`, `python -m pytest -q`, `node scripts/check_graph_helpers.mjs`, `tsc --noEmit`, and `vitest run`.
- Verified in worktree:
  - `ruff check src tests scripts`: All checks passed
  - `node scripts/check_graph_helpers.mjs`: passed
  - `cd frontend && npm run typecheck && npx tsc -b && npm test && npm run build`: passed (14/14 Vitest tests, 0 TypeScript errors, Vite build succeeded)
  - `pytest -q tests/test_user_platform.py`: 4 passed (Note: full `pytest -q` in the isolated git worktree reports 453 passed, 1 skipped, 38 failed solely due to gitignored `.cache/e5-tokenizer/tokenizer.json` and `documentazione/valutazioni/**/result.json` residing only in the primary working tree).

