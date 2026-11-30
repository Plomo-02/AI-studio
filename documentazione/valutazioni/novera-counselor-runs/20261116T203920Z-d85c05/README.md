# Run counselor Novera con diagnosi di ricetta — 16 novembre 2026

**Esito:** `failed` prima della revisione, dopo 21 chiamate OpenRouter completate, costo noto **0,05132221 USD**, nessuna chiamata dal costo sconosciuto e nessuna domanda test nel contesto. Modello: `z-ai/glm-5.3-flash`, reasoning `low`. Il workspace non contiene un giudizio del critico.

La run ha riprovato il counselor dopo che il prompt è stato chiarito per escludere componenti futuri dalla pipeline primaria e il validator è stato migliorato per mostrare ID mancanti, extra e duplicati. Gli specialisti hanno ripreso l’analisi; la run si è fermata quando il controllo OpenRouter ha rifiutato una nuova richiesta con `Limite globale della valutazione raggiunto`. Il registro contiene 21 chiamate concluse e zero richieste senza costo. Il job ha 23 riserve di chiamata applicative; il totale stimato è 1.417.540 token sui 10.000.000 configurati. Non è una misura di qualità RAG.

La ripresa iniziale ha confermato che la 18ª operazione si era fermata nel guard locale senza una richiesta OpenRouter registrata. Ripresa autorizzata entro il medesimo tetto da 0,08 USD. Il counselor ha poi eseguito altre richieste, fino a fermarsi di nuovo al guard. La singola run resta sotto il proprio tetto monetario.

La patch per `missing_dependency` resta verificata offline, ma non ha avuto una verifica reale: il run precedente si era fermato in architettura e questo non ha raggiunto la revisione. Nemmeno il prompt migliorato sulla ricetta ha ancora una verifica reale conclusiva.

Artefatti: [risultato](result.json), [chiamate redatte](provider-calls.json), [riepilogo](summary.json), [protocollo](protocol.json). Il limite cumulativo configurato è **0,50 USD**. Dopo le run del 16 novembre risultano **0,380434526 USD riportati** e **0,079466625 USD di riserve**, **0,459901151 USD** totali; restano **0,040098849 USD**. `bash scripts/run-novera.sh --plan` blocca una nuova run da 0,08 USD.
