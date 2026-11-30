# 12: Storico Run arricchito e Confronto A/B side-by-side nella vista Risultati

**What to build:** Trasformare lo storico delle esecuzioni nella vista Risultati in uno strumento di analisi reale arricchendo ogni voce con metadati chiave e introducendo una modalità di Confronto A/B affiancata tra due run selezionate.

**Blocked by:** 08: Workspace Shell non-modale, topbar Conversazione/Memoria, sezione Documenti & Ingestion e Consulente dietro toggle Beta, 09: CRUD completo risorse (versioni Flowgraph, conversazioni, Golden Dataset, run) e protezione indici/GraphRAG

**Status:** ready-for-agent

- [ ] Lo storico delle run nella vista Risultati mostra per ogni esecuzione stato, data/ora, modello utilizzato, latenza totale e costo riportato (oltre alla domanda)
- [ ] L'utente può selezionare due run qualsiasi (Run A e Run B) dallo storico e aprire una vista di Confronto A/B affiancata
- [ ] Il Confronto A/B mostra fianco a fianco risposta, citazioni, chunk recuperati, metriche di retrieval/qualità/tempo/token/costo e le differenze principali di parametri o struttura del Flowgraph tra le due run
- [ ] Test backend (metadati elenco run) e verifiche UI confermano il caricamento dello storico arricchito e il confronto tra due run reali salvate
