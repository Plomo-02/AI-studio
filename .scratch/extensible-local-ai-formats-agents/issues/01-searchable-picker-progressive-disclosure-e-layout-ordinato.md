# 01: SearchablePicker trasversale, Progressive Disclosure e riorganizzazione di Impostazioni & Documenti

**What to build:** Rendere ordinato e ricercabile l'intero workbench prima di introdurre nuovi provider, formati, chunking e strumenti: aggiungere un selettore ricercabile unificato (`SearchablePicker` con ricerca istantanea e chip di categoria) su tutte le liste lunghe esistenti, raggruppare le impostazioni esperte in cassetti collassabili *Opzioni avanzate*, organizzare *Impostazioni* in 3 tab interne e trasformare *Documenti & Ingestion* in un flusso guidato a 4 step.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] È disponibile un componente riutilizzabile `SearchablePicker` con campo di ricerca istantanea, pulsante di svuotamento, chip di filtro per categoria, contatore risultati, stato vuoto e supporto sia a selezione singola che multipla
- [x] Il pannello Chunking sostituisce la griglia piatta delle strategie con `SearchablePicker` ricercabile per tipologia/categoria e racchiude i parametri esperti in un cassetto collassabile *Opzioni avanzate* lasciando visibili i campi essenziali
- [x] *Impostazioni* è organizzata in tre schede interne accessibili (`Provider AI & Modelli`, `Strumenti & Skill`, `Account & Beta`) e usa ricerca/filtro sul catalogo modelli
- [x] *Documenti & Ingestion* segue uno stepper a 4 fasi (`1. Sorgenti File/URL`, `2. Parsing & Anteprima`, `3. Chunking & Contesto`, `4. Indice & Embedding`) con filtro ricerca/formato su documenti e versioni indice e opzioni parsing esperte collassate in *Opzioni avanzate*
- [x] Storico run in Risultati e selettore Golden Dataset offrono ricerca/filtro rapido coerente
- [x] Test unitari Vitest sulla logica di filtro/ricerca e controlli Playwright E2E esistenti passano senza regressioni né warning di bundle oltre 500 kB

## Comments

- **Componenti e UI (`frontend/src/pickerFilter.ts`, `frontend/src/SearchablePicker.tsx`, `frontend/src/workspace.css`, `ChunkingPanel.tsx`, `SetupPanel.tsx`, `DocumentsIngestionPanel.tsx`, `ParsingFields.tsx`, `RunHistoryCompare.tsx`, `GoldenDatasetPanel.tsx`):** introdotti i filtri puri + `SearchablePicker`, cassetti *Opzioni avanzate* (Progressive Disclosure), *Impostazioni* a 3 tab (`Provider AI & Modelli`, `Strumenti & Skill`, `Account & Beta`), stepper a 4 step su *Documenti & Ingestion* (con toggle vista completa opzionale) e filtri rapidi su storico run e Golden Dataset.
- **Verifiche:** `ruff check`, `pytest -q` (`560 passed, 1 skipped`), `tsc --noEmit`, `vitest run` (`10` file / `51` test passati inclusi 3 nuovi test in `searchablePicker.test.ts`), `vite build` senza warning `> 500 kB`, `check_advisor_contracts.py` ok e `check_workbench_e2e.py` ok (`desktop_and_mobile: passed`, `console_and_page_errors: 0`).
