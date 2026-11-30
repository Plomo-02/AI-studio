# Seconda run reale del counselor Novera dev — 16 novembre 2026

**Esito:** `failed` nella fase `pipeline-design-review`, dopo 27 chiamate avviate: 26 con costo noto per **0,06805445 USD** e una chiamata senza costo riportato, riservata per **0,030760375 USD**. Nessuna domanda test è entrata nel contesto. Il modello usato in tutti i ruoli è `z-ai/glm-5.3-flash`, reasoning `low`. Non è stato costruito né verificato un Flowgraph e non è stata misurata qualità RAG.

La run è partita con `bash scripts/run-novera.sh`. L'analista ha chiesto se ogni risposta dovesse avere una citazione singola o potesse citarne più d'una. La ripresa ha chiarito: citare ogni affermazione fattuale; usare più fonti quando servono; una fonte è sufficiente se sostiene l'intera affermazione. La run è rimasta solo teorica e dev-only.

## Risultato osservato

Il problema del protocollo tra GraphRAG e Classic RAG non si è ripetuto. GraphRAG, Classic RAG e gli altri specialisti hanno completato le analisi; Classic RAG ha usato `list_resources` due volte e GraphRAG una volta. Il progettista ha prodotto un progetto teorico. Il critico ha individuato una contraddizione reale: i report di context e Classic RAG presuppongono un reranker prima della costruzione del contesto, ma il progetto mappa direttamente retrieval su context e non include quel componente. Ha inoltre segnalato che un'alternativa `evidence_top_k=8` non è confrontabile con retrieval `top_k=5`.

Il backend ha rifiutato per tre volte il finding principale con `Dipendenza richiesta inesistente o riferita allo stesso componente`. Il finding dichiarava `kind=missing_dependency` e `dependency=rerank`, ma `rerank` mancava per definizione dal progetto. `check_review_references` richiede invece che ogni dipendenza citata esista già fra i componenti. La regola impedisce al critico di segnalare una dipendenza mancante, proprio il caso che quel tipo di finding dovrebbe rappresentare. I tre output del critico sono stati rifiutati; la quarta chiamata è terminata senza costo riportato con `Provider irraggiungibile o risposta HTTP non valida`. Il giudizio non è arrivato al progettista per la correzione.

La causa primaria è una contraddizione nel contratto/validatore dei finding, non la qualità della revisione del critico. La segnalazione su `rerank` è supportata dagli stessi riferimenti controllati nel progetto. Il validatore deve distinguere una dipendenza inesistente perché è un finding valido di tipo `missing_dependency` da un riferimento inventato o malformato. La forma più sicura è rappresentare separatamente il componente di destinazione e il tipo di nodo mancante, poi verificare il tipo contro il catalogo dei nodi e l'ammissibilità della dipendenza. Non basta accettare qualunque stringa sconosciuta.

## Prossima correzione circoscritta

1. Rendere esplicito nello schema `missing_dependency` il componente a cui manca il collegamento e il nodo/componente richiesto, con un riferimento al tipo di nodo valido.
2. Validare il componente esistente, il tipo mancante nel catalogo e l'assenza della dipendenza. Rifiutare ID arbitrari, dipendenze già presenti e auto-dipendenze.
3. Aggiungere test per dipendenza realmente assente, dipendenza già presente, tipo sconosciuto e collegamento a sé stesso.
4. Ripetere un run teorico dev entro il budget già autorizzato e verificare che il finding arrivi al progettista e che la revisione possa essere rivalutata. Non usare domande test per progettare o selezionare la pipeline.

## Trace e artefatti

Langfuse locale ha ricevuto la trace `5980319c97076d6d06a137de8f3582b7`. Aprire [la trace in Langfuse](http://localhost:3000/project/ai-studio/traces/5980319c97076d6d06a137de8f3582b7) mentre Docker Desktop e Langfuse sono attivi. La trace registra `consulente.ruolo` e `openrouter` con livello `ERROR` al termine della quarta chiamata del critico.

- [Export della consulenza e degli eventi](result.json)
- [Chiamate e output redatti](provider-calls.json)
- [Riepilogo costi e stato](summary.json)
- [Protocollo e limiti della run](protocol.json)

Totale prudente della campagna dopo questa run: **0,287704846 USD riportati** e **0,079466625 USD di riserve** per chiamate senza costo noto, **0,367171471 USD** complessivi sul tetto autorizzato di **0,50 USD**. Le riserve non sono costi effettivi. Il budget della singola run non è stato superato.
