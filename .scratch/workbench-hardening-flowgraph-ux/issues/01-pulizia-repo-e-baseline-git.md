# 01: Pulizia repository, riordino storico/documentazione e baseline Git su main

**What to build:** Ripulire la repository da file estranei, residui locali e duplicazioni storiche, riallineare la documentazione principale allo stato reale del codice e preparare una baseline Git pulita su `main` nel rispetto delle best practice (Conventional Commits, branch dedicati, verifica preventiva in sola lettura di `origin` e nessun push automatico).

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] Lo script estraneo di classificazione immagini (contenente un URL interno aziendale) e il file di appunti obsoleti sono rimossi dal repository
- [x] Le regole di ignore Git escludono i file di sistema macOS e i file incrementali TypeScript, e tutti i file di sistema residui nel working tree sono rimossi
- [x] I ref temporanei locali di checkpoint esterni sono rimossi dal database Git locale
- [x] Gli script sperimentali one-off delle campagne storiche sono spostati in una sottocartella dedicata agli esperimenti, lasciando nella directory principale degli script solo bootstrap, build, avvio e verifiche QA
- [x] La documentazione storica duplicata e gli export pesanti rigenerabili sono snelliti mantenendo i documenti Markdown chiave, i dataset di riferimento e i diagrammi essenziali
- [x] README principale e documento di stato verificato sono coerenti tra loro e con lo stato reale del codice (senza tabelle milestone o affermazioni contraddittorie)
- [x] Lo stato del remote `origin` è verificato in sola lettura prima di creare i commit iniziali su `main` (senza alcun force-push o push automatico)
- [x] Il working tree su `main` risulta pulito e le verifiche esistenti (lint backend, test backend e typecheck frontend) passano tutte

## Comments

- **Verifica `origin` (sola lettura):** eseguito `GIT_TERMINAL_PROMPT=0 git ls-remote origin` → exit 128 (`fatal: could not read Username for 'https://github.com': terminal prompts disabled`); nessuna credenziale interattiva in CLI per il repository remoto privato, quindi inizializzata la baseline locale su `main` senza alcun `git push` né force-push.
- **Pulizia e riordino:** rimossi `scripts/confronta_classificazione_immagini.py`, `note_da_aggiungere.txt`, `frontend/tsconfig.tsbuildinfo`, tutti i `.DS_Store`, i 5 ref `refs/codex/turn-diffs/checkpoints/*`, gli export HTML/JSON/CSV rigenerabili pesanti e le appendici duplicate in `documentazione/`; spostati i 19 script sperimentali + `templates/` in `scripts/experiments/` aggiornando gli import in `tests/` e `scripts/experiments/`.
- **Verifica finale Ticket 01:**
  - `.venv/bin/ruff check src tests scripts` → `All checks passed!`
  - `.venv/bin/python -m pytest -q` → `491 passed, 1 skipped in 44.50s`
  - `node scripts/check_graph_helpers.mjs` → OK
  - `npx tsc --noEmit` (in `frontend/`) → OK (0 errori)
  - `find . -name ".DS_Store" -o -name "*.tsbuildinfo"` → nessun file residuo; `git show-ref` → nessun `refs/codex/*` residuo.
