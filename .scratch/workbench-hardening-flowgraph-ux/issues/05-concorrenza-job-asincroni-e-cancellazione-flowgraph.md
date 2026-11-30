# 05: Lock granulari, job asincroni leggeri, thread-safety e cancellazione reale Flowgraph (cancelled)

**What to build:** Eliminare i blocchi `409` su operazioni non correlate sostituendo il lock globale del workspace con lock granulari per risorsa, rendere non-bloccanti le operazioni lunghe tramite job asincroni leggeri interrogabili e cancellabili, correggere la cancellazione delle esecuzioni Flowgraph affinché termini con stato reale `cancelled`, mettere in sicurezza tutti gli stati condivisi tra thread e garantire il flush dell'osservabilità in chiusura.

**Blocked by:** 02: Fondamenta piattaforma backend: SQLite WAL senza leak, Auth/Origin configurabile, SecretStore unificato e pooling HTTP

**Status:** ready-for-agent

- [ ] Interrompere un'esecuzione Flowgraph live produce stato esplicito `cancelled` sia sulla run sia sull'esecuzione (e mai `blocked_configuration` o `completed`)
- [ ] Durante l'esecuzione di un esperimento, di un build GraphRAG o di una run Flowgraph, operazioni indipendenti nello stesso workspace (come creare una conversazione, caricare documenti o salvare impostazioni account) completano senza errore `409`
- [ ] Operazioni lunghe come parsing multimodale, indicizzazione semantica, build GraphRAG e preparazione vettori GraphRAG girano come job asincroni leggeri con polling dello stato e cancellazione cooperativa anziché tenere bloccata una richiesta HTTP sincrona
- [ ] La riconciliazione all'avvio dei job interrotti dopo un riavvio del server funziona indipendentemente dal riutilizzo del PID di processo (compatibile con container) e tollera eventuali file di job corrotti
- [ ] Tutti i registri in memoria condivisi tra thread (esecuzioni, esperimenti, catalogo modelli, chiavi temporanee, stati OAuth pendenti, client osservabilità) sono protetti da race condition e le trace di osservabilità vengono scaricate correttamente alla chiusura
- [ ] Test backend verificano cancellazione con stato `cancelled`, operazioni concorrenti senza `409` spuri, ciclo di vita/cancellazione dei job asincroni e recupero dopo riavvio
