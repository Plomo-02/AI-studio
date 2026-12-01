# 01: SearchablePicker trasversale, Progressive Disclosure e riorganizzazione di Impostazioni & Documenti

**What to build:** Rendere ordinato e ricercabile l'intero workbench prima di introdurre nuovi provider, formati, chunking e strumenti: aggiungere un selettore ricercabile unificato (`SearchablePicker` con ricerca istantanea e chip di categoria) su tutte le liste lunghe esistenti, raggruppare le impostazioni esperte in cassetti collassabili *Opzioni avanzate*, organizzare *Impostazioni* in 3 tab interne e trasformare *Documenti & Ingestion* in un flusso guidato a 4 step.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] È disponibile un componente riutilizzabile `SearchablePicker` con campo di ricerca istantanea, pulsante di svuotamento, chip di filtro per categoria, contatore risultati, stato vuoto e supporto sia a selezione singola che multipla
- [ ] Il pannello Chunking sostituisce la griglia piatta delle strategie con `SearchablePicker` ricercabile per tipologia/categoria e racchiude i parametri esperti in un cassetto collassabile *Opzioni avanzate* lasciando visibili i campi essenziali
- [ ] *Impostazioni* è organizzata in tre schede interne accessibili (`Provider AI & Modelli`, `Strumenti & Skill`, `Account & Beta`) e usa ricerca/filtro sul catalogo modelli
- [ ] *Documenti & Ingestion* segue uno stepper a 4 fasi (`1. Sorgenti File/URL`, `2. Parsing & Anteprima`, `3. Chunking & Contesto`, `4. Indice & Embedding`) con filtro ricerca/formato su documenti e versioni indice e opzioni parsing esperte collassate in *Opzioni avanzate*
- [ ] Storico run in Risultati e selettore Golden Dataset offrono ricerca/filtro rapido coerente
- [ ] Test unitari Vitest sulla logica di filtro/ricerca e controlli Playwright E2E esistenti passano senza regressioni né warning di bundle oltre 500 kB
