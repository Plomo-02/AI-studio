# 09: CRUD completo risorse (versioni Flowgraph, conversazioni, Golden Dataset, run) e protezione indici/GraphRAG

**What to build:** Offrire gestione completa del ciclo di vita (eliminazione e rinomina dove appropriato) sia via API sia in UI per versioni Flowgraph, conversazioni, Golden Dataset e run singole, proteggendo al contempo indici e grafi GraphRAG da eliminazioni che romperebbero le citazioni storiche, e correggendo tutte le etichette fuorvianti e stringhe hardcoded residue.

**Blocked by:** 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP, 03: Fondamenta qualità frontend: client API unificato tipizzato, setup Vitest e comando unico di verifica pre-commit, 08: Workspace Shell non-modale, topbar Conversazione/Memoria, sezione Documenti & Ingestion e Consulente dietro toggle Beta

**Status:** ready-for-agent

- [ ] L'utente può rinominare ed eliminare versioni Flowgraph (che mostrano anche timestamp di creazione), conversazioni e Golden Dataset, ed eliminare singole run storiche sia via API sia dalla UI con conferma chiara
- [ ] Eventuali tentativi di eliminazione di un indice o di un grafo GraphRAG attivo o referenziato da run esistenti vengono rifiutati esplicitamente dal backend preservando la provenienza delle citazioni
- [ ] Tutte le etichette errate o specifiche di ambiente sono corrette (incluso il pulsante sul nodo `graph_retrieve` che deve riferirsi a GraphRAG e non a Flowgraph, i riferimenti a comandi Windows mostrati su macOS, gli esempi FastAPI e il testo hardcoded del modello Consulente)
- [ ] Test backend verificano tutti i nuovi endpoint di rinomina/eliminazione, l'isolamento per account e il rifiuto delle cancellazioni vietate su indici e grafi GraphRAG
