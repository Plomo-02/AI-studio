# Run counselor Novera dopo la correzione dei finding — 16 novembre 2026

**Esito:** `failed` in `pipeline-design`, 18 chiamate OpenRouter completate, **0,04140747 USD** riportati, nessun costo incerto e nessuna domanda test nei contesti. Modello: `z-ai/glm-5.3-flash`, reasoning `low`. Nessun Flowgraph né revisione finale.

Questa run segue la correzione offline del validator `missing_dependency`. Non ha raggiunto il critico. L’analista ha avuto due output respinti per requisiti non copiati letteralmente dalla richiesta, poi ha completato il brief. In seguito l’architetto ha avuto quattro output respinti: ricetta v1, JSON malformato, nuovo parsing legato all’indice esistente e, infine, copertura incompleta della ricetta.

L’ultimo progetto includeva `future_hybrid` fra i componenti, ma lo dichiarava futuro e lo ometteva da `component_mapping`. Il validator ha correttamente rifiutato il progetto: quel componente non può essere tradotto nel template primario. Il feedback però diceva solo «La ricetta deve mappare ogni componente teorico esattamente una volta», senza mostrare l’ID mancante.

La modifica successiva rende l’errore diagnostico e chiarisce nel prompt che `components` contiene solo la pipeline primaria; proposte future vanno in `alternatives`/`open_questions`. Suite offline poi passata. Questa run non verifica la modifica successiva.

Artefatti: [risultato](result.json), [chiamate redatte](provider-calls.json), [riepilogo](summary.json), [protocollo](protocol.json). Nessun codice è stato modificato per correggere il validator delle dipendenze prima o durante questa run; la correzione è coperta da test offline.
