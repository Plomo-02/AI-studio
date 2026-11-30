# 11: Flowgraph Debugging & Live Execution: validazione multi-errore cliccabile, persistenza overlay run, live edges e auto-reconnect anti-409

**What to build:** Rendere immediati il debug e il monitoraggio live nel Flowgraph Studio: validazione multi-errore cliccabile funzionante anche in bozza, persistenza dell'overlay dell'ultima run durante il tuning dei parametri, nodi e archi animati in diretta durante l'esecuzione, riconnessione automatica anti-`409` dopo refresh o errore temporaneo e apertura diretta degli artefatti dai nodi della trace.

**Blocked by:** 05: Lock granulari, job asincroni leggeri, thread-safety e cancellazione reale Flowgraph (cancelled), 10: Flowgraph Studio a viewport piena: layout IDE, dock a tab, ergonomia canvas, auto-splicing e Undo/Redo con scorciatoie

**Status:** ready-for-agent

- [ ] La validazione backend e frontend restituisce tutti gli errori del grafo in una lista strutturata (con riferimento a `node_id` quando applicabile), funziona anche in modalità bozza senza indice, e cliccare un errore nel tab Validazione evidenzia e centra il nodo colpevole sul canvas
- [ ] Modificare un parametro dopo una run non azzera immediatamente stato, tempi e flussi della run sul canvas, ma mantiene l'overlay visibile con un badge *"Bozza modificata rispetto alla run"* e un'azione per chiuderlo
- [ ] Durante l'esecuzione live i nodi mostrano badge di stato/step/iterazione/tool in corso e gli archi attraversati si animano in tempo reale
- [ ] L'identificativo dell'esecuzione attiva viene salvato nello storage utente per riconnettersi automaticamente (con retry su errori transitori di rete e pulizia del polling su unmount) o consentire l'annullamento dopo un refresh di pagina, evitando il blocco `409`
- [ ] Cliccare un nodo nella Live Trace o nei passi eseguiti apre l'ispettore con gli artefatti (input, output, chiamate API con token/costi) già espansi e visibili
- [ ] Test backend, Vitest sulla proiezione flusso/stati e verifiche UI coprono validazione multi-errore in bozza, persistenza overlay e riconnessione/cancellazione live
