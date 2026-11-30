# Correzioni della collaborazione del counselor — 10 novembre 2026

Queste modifiche affrontano gli errori osservati nella [diagnosi della run reale](valutazioni/consulente-specialisti-2026-11-10/tool-investigation/README.md). La verifica della correzione è offline, con modelli programmati nei test. Nessuna nuova chiamata OpenRouter e nessun dato holdout sono stati usati per implementarla.

## Modalità del consulente

- `design`: analisi del brief, riscontri tecnici, proposta teorica e revisione. Non costruisce risorse né esegue benchmark. Ora ammette revisioni limitate del progetto.
- `create`: propone una nuova pipeline nel contesto del corpus selezionato, con assemblaggio e controlli del percorso operativo.
- `improve`: propone modifiche alla pipeline fornita o alla baseline. Condivide con `create` il percorso operativo di specialisti, assemblaggio, validazione, critica e verifica. La presenza del grafo in input definisce il punto di partenza; non sono due motori indipendenti.
- `explain`: analisi degli specialisti e sintesi del supervisore, senza assemblaggio finale.

Esperimenti e preparazione di risorse dipendono dalle relative autorizzazioni della richiesta; selezionare una modalità operativa non abilita automaticamente chiamate o benchmark. I limiti di richieste, tool e token già presenti continuano ad applicarsi.

## Requisiti con provenienza controllata

In `design`, `requirements` e `must_preserve` dell'analista devono contenere citazioni letterali da richiesta, vincoli o chiarimenti originali. Il backend verifica ogni voce, conserva l'intero testo dei vincoli in `must_preserve` e costruisce `requirement_sources`. Un requisito tecnico inventato, come «il reranking deve avvenire localmente», viene rifiutato se non è nel testo originale. L'errore torna allo stesso analista prima che gli specialisti ricevano il requisito.

Interpretazioni e proposte tecniche rimangono in ipotesi e report specialistici. I chiarimenti sono conservati nello stato e disponibili anche al consolidamento. La verifica prova l'origine testuale: non dimostra equivalenza semantica, completezza dell'estrazione o correttezza della soluzione. Il critico riceve ancora richiesta originale e regole per controllare questi aspetti.

## Messaggi instradati e risposte collegate

L'esempio di risposta non suggerisce più Contesto come destinatario. Ogni specialista riceve una directory di competenze. Il backend rifiuta automessaggi e destinatari che il ciclo di discussione non può consultare. Una risposta richiede `kind=answer`, `reply_to` con l'ID di una domanda presente nella propria inbox e destinatario uguale al mittente originale.

Gli ID dei messaggi consegnati sono persistiti. La discussione richiama soltanto destinatari di nuovi messaggi e dipendenze necessarie; non rilancia l'intero gruppo. Le risposte possono essere consegnate all'autore della domanda nel turno successivo. Le domande senza risposta, incluse quelle arrivate dopo la chiusura del giro, restano in `unresolved_messages`, visibili a progettista, critico e nel risultato. Una domanda consegnata senza risposta non è dichiarata risolta né ripetuta automaticamente a ogni giro.

## Specifiche esplicite e tool del critico

Per i domini con campi candidati, il report deve fornire una configurazione valida oppure dichiarare `configuration_status=not_needed|blocked` con `configuration_reason`. Se ci sono candidati, il backend registra `proposed`. Omettere silenziosamente la configurazione generativa ora genera un errore e una richiesta di correzione. Non scegliere GraphRAG rimane legittimo se motivato: non è obbligatorio proporre un KG.

Il critico può leggere passaggi del corpus, consultare il report chunking e i contratti completi GraphRAG, oltre a nodi e risorse. In modalità teorica rimangono vietati probe, benchmark e costruzioni. Il prompt richiede il confronto fra richiesta originale, regole, specifiche e progetto, separando presenza di citazioni e supporto fattuale.

I riferimenti della revisione accettano anche `specialist_reports`, `method_rules` e `tool_observations`. Queste ultime vengono costruite dal runtime dai soli risultati tool riusciti della propria invocazione; il modello non può inventarne i valori. Il backend risolve i percorsi. L'esistenza di un percorso rimane distinta dalla verifica semantica del giudizio. Non si impone un numero minimo di tool: se l'informazione necessaria è già presente, una nuova lettura sarebbe ridondante.

## Revisione negativa con ritorno ai responsabili

Un nuovo giudizio `revise` deve contenere `findings`: componente esistente, specialista responsabile, riferimento verificabile, problema e correzione attesa. Lo specialista pertinente riceve il rilievo completo; se cambia il chunking, vengono riaperti anche gli esperti RAG e Contesto, nell'ordine delle dipendenze.

Specialista e progettista devono rispondere una volta a ciascun rilievo assegnato mediante `revision_responses`, indicando `corrected`, `contested` o `unresolved` e spiegazione. Il critico riceve il progetto aggiornato, i report, il proprio giudizio precedente e lo storico delle revisioni.

Il ciclo usa `max_rounds` già esistente: valore 2 significa proposta iniziale e al massimo una revisione. A esaurimento, un giudizio negativo rimane negativo e `design_readiness.revision_exhausted=true`. Lo storico conserva il dissenso. Non è implementata una votazione che scavalchi automaticamente il critico; le risposte di specialista e progettista sono registrate e verificabili, senza approvazioni attribuite automaticamente.

`design_readiness` separa verdetto teorico, ricetta presente/non presente, limite di revisioni e qualità non misurata. Una ricetta presente deve ancora passare il compilatore; una proposta senza ricetta resta `no_recipe`, anche se il critico la giudica coerente.

## Compatibilità e verifiche

Le aggiunte ai modelli persistiti hanno default per leggere gli artefatti precedenti. La completezza dei nuovi rilievi è obbligatoria nel runtime delle nuove revisioni; la lettura e lo scoring storico mantengono compatibilità. I controlli sintetici congelati in `data/advisor-design-controls-v1/controls.json` non sono stati rigenerati: il loro costruttore esclude i nuovi metadati per mantenere gli hash storici.

Prove in `tests/test_advisor_collaboration.py`: requisito inventato rifiutato prima della propagazione, vincoli e chiarimenti preservati, risposta autentica collegata alla domanda, destinatari e automessaggi rifiutati, nessuna riconsegna inutile, ritorno della revisione ai responsabili, risposta obbligatoria per ciascun rilievo, arresto al limite, specifica mancante segnalata, tool del critico eseguito e risultato citato con percorso valido. Sono prove del comportamento del codice con risposte simulate, non una nuova valutazione della qualità degli agenti reali.

Comandi dalla radice:

```sh
.venv/bin/ruff check src tests scripts
.venv/bin/python -m pytest -q -o addopts='--basetemp=.cache/pytest-counselor-contracts-repair-full-2'
.venv/bin/python -m pytest tests/test_advisor_specifications.py -q -o addopts='--basetemp=.cache/pytest-counselor-legacy-hash'
```

Esiti: Ruff superato; suite completa **456 passed, 1 skipped**. Dopo l'ultima correzione della compatibilità degli hash, la suite specialisti/compilazione ha dato **28 passed**, incluso il nuovo caso di progetto storico senza `revision_responses`. Il compilatore conserva l'impronta del JSON effettivamente approvato, senza ricalcolarla aggiungendo default introdotti successivamente.

La prossima run reale dovrà usare un nuovo protocollo con gli hash aggiornati. Gli artefatti della run precedente restano invariati. Nessuna superiorità su BM25 o miglioramento del modello può essere dedotto dai test offline.
