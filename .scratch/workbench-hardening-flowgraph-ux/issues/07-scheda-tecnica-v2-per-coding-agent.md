# 07: Scheda tecnica v2 per coding agent: modalità bozza, fedeltà parametri, Copia Markdown e riepilogo ultima run

**What to build:** Potenziare la Scheda tecnica pensata per il passaggio a un coding agent rendendola esportabile anche in bozza senza indice, fedele ai parametri realmente eseguiti dal motore, ricca delle configurazioni di parsing/GraphRAG/vision, resiliente a connessioni rimosse su nodi esclusi, dotata di opzione per allegare il riepilogo dell'ultima run e corredata in UI dal pulsante Copia Markdown (fissando anche il crash della modale di stampa).

**Blocked by:** 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP, 03: Fondamenta qualità frontend: client API unificato tipizzato, setup Vitest e comando unico di verifica pre-commit

**Status:** ready-for-agent

- [ ] La Scheda tecnica può essere generata ed esportata anche in modalità bozza quando il workspace non ha ancora un indice creato
- [ ] Tutti i nodi (inclusi retrieval, GraphRAG, Agent Graph e context) sono esportati con i parametri effettivi validati dal motore, eliminando la discrepanza sul `top_k` predefinito del retrieval
- [ ] Quando presenti nella pipeline o nell'indice, il documento include configurazione di parsing dei documenti, configurazione di build GraphRAG e modello vision
- [ ] Una connessione MCP, Decision Model o tool custom eliminato su un nodo escluso dal percorso del risultato non blocca l'export con `422`, ma viene segnalato come nota esplicita nel documento
- [ ] L'utente può scegliere di includere nel Markdown esportato un riepilogo dell'ultima run eseguita (esito, metriche, tempi, token e costi)
- [ ] La modale UI offre **Copia Markdown negli appunti** oltre a Download e Stampa, e un popup di stampa bloccato dal browser mostra un messaggio leggibile senza sollevare `InvalidStateError`
- [ ] Test backend verificano modalità bozza, fedeltà dei default, inclusione parsing/GraphRAG/vision, nodi esclusi resilienti e riepilogo ultima run
