# 10: Flowgraph Studio a viewport piena: layout IDE, dock a tab, ergonomia canvas, auto-splicing e Undo/Redo con scorciatoie

**What to build:** Riprogettare l'editor Flowgraph in uno studio a viewport piena con dock inferiore a tab, editing fluido del canvas (drag-and-drop senza salti `fitView`, nodi compatti con ID visibile e click-to-inspect, auto-splicing sui nodi pass-through) e un sistema affidabile di Undo/Redo debounced con scorciatoie tastiera strettamente confinate alla vista Flowgraph e badge di modifiche non salvate.

**Blocked by:** 03: Fondamenta qualità frontend: client API unificato tipizzato, setup Vitest e comando unico di verifica pre-commit, 08: Workspace Shell non-modale, topbar Conversazione/Memoria, sezione Documenti & Ingestion e Consulente dietro toggle Beta

**Status:** ready-for-agent

- [ ] Il Flowgraph occupa l'intera altezza del viewport con toolbar compatta superiore, Libreria Nodi collassabile a sinistra, canvas al centro, Ispettore/Artefatti dockato a destra e dock inferiore richiudibile/ridimensionabile a tab (*Esegui & Risultato*, *Live Trace*, *Validazione*, *Esperimenti*)
- [ ] L'utente può trascinare un nodo dalla Libreria Nodi nel punto scelto del canvas o aggiungerlo con click al centro del viewport, e modifiche come collegamento archi, aggiunta, duplicazione, rimozione o Undo/Redo non invocano più `fitView` automatico (che resta solo su template, auto-layout e comando esplicito)
- [ ] Cliccare un nodo apre direttamente l'ispettore mantenendo larghezza stabile sul canvas (senza allargamento a scatto); ogni card mostra discretamente il proprio `node.id`, rinominabile dall'ispettore, e le porte offrono feedback visivo di compatibilità durante il drag
- [ ] Eliminare un nodo intermedio pass-through (`mmr`, `rerank`, `rewrite`, `multi_query`, `hyde`) ricuce automaticamente i collegamenti compatibili tra monte e valle
- [ ] Undo e Redo supportano debounce sui campi di testo/numerici e batching sugli aggiornamenti multi-campo; `Cmd/Ctrl+Z`, `Cmd/Ctrl+Shift+Z`, `Cmd/Ctrl+S`, `Cmd/Ctrl+Enter` e `Delete`/`Backspace` funzionano solo quando il Flowgraph è la vista attiva e il focus non è in un campo editabile (senza mai cancellare nodi mentre si è in altre viste o con doppia cancellazione dopo rimozione arco)
- [ ] Un indicatore visivo nella toolbar segnala chiaramente quando la bozza presenta modifiche non salvate rispetto all'ultima versione salvata, e i conflitti CSS tra fogli di stile del Flowgraph e del workspace sono eliminati
- [ ] Test Vitest coprono auto-splicing, rinomina ID, undo/redo batching e rilevamento dirty state
