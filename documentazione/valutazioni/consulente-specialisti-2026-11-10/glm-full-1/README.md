# Run completa del counselor con GLM low — 10 novembre 2026

## Esito

**Consulenza teorica completata**, verdetto finale `coherent`. La successiva compilazione locale rivela però una **perdita di scelte del progetto**, quindi il risultato non viene considerato un Flowgraph fedele o una pipeline pronta da applicare.

La run reale è partita il 10 novembre alle 17:32:04 ed è terminata alle 17:39:30, ora italiana: circa **7 minuti e 26 secondi**. Job `7d154b1ef9294e70bd8005543f4c6e20`. **16 chiamate OpenRouter**, tutte con risposta da `z-ai/glm-5.3-flash`; **0,039143 USD riportati**, nessun costo sconosciuto nella nuova run. Provider Z.AI, ragionamento low nativo, output massimo 16.384 token per ruolo. I 16 ruoli sono configurati GLM; sono stati attivati gli 11 ruoli distinti pertinenti a questa richiesta, con 12 invocazioni di ruolo perché l'analista compare in due fasi.

Non sono stati eseguiti benchmark di risposte RAG, costruzioni di KG, domande holdout o attivazioni di nuovi indici. Il controllo locale dei payload registra zero contaminazioni holdout. Il giudizio del critico è teorico, non una misura della qualità del retrieval o delle risposte.

## Autorizzazione e protocollo

L'utente ha autorizzato di portare il tetto complessivo della campagna a **0,50 USD**. Il [protocollo congelato](protocol.json) riserva alla nuova prova al massimo 0,41 USD, includendo nel totale precedente 0,047544466 USD riportati e 0,037506625 USD di riserve per costi sconosciuti. Il massimo proposto era quindi 0,495051091 USD.

La campagna aggiornata arriva a **0,086687466 USD riportati** e tre richieste storiche dal costo sconosciuto. Sommando le riserve stimate per queste richieste, il totale prudente è **0,124194091 USD**, entro il tetto di 0,50 USD. Le riserve non sono costi osservati. Richieste/tentativi totali: **91**; la nuova autorizzazione usa il controllo economico, senza la precedente quota di 80 richieste della campagna. Restano i limiti tecnici del motore, qui 300 richieste e 10 milioni di token stimati per job.

Il primo avvio del processo è stato respinto per timeout del controllo automatico dei permessi, prima dell'esecuzione. Il singolo retry consentito ha avviato la run; quel mancato avvio non genera una chiamata modello e non viene contato come tale.

## Flusso effettivamente attraversato

Analista iniziale, Documenti, Chunking, specialisti GraphRAG/Classic RAG/Contesto/Prompt/Query, supervisore RAG, analista di consolidamento, progettista, critico. Ci sono otto report specialistici, nessun messaggio fra agenti e nessuna domanda irrisolta. I giri di discussione non producono ulteriori consultazioni, perché gli agenti non inviano domande. Il secondo round del progetto **non viene attivato**, avendo il critico concluso con `coherent`.

Tre output vengono rifiutati e corretti nello stesso ruolo:

1. L'analista propone un requisito senza citazione letterale: restituito l'errore, corregge.
2. Contesto produce un report JSON senza l'involucro `action/result`: restituito l'errore, corregge.
3. Il critico dichiara `coherent` mantenendo una lista di problemi: il validatore rifiuta la contraddizione. La risposta successiva è formalmente coerente e senza problemi bloccanti.

**Un tool reale viene usato:** Classic RAG consulta `list_resources`, poi conclude il report. Nessun altro tool è invocato. La scelta del tool è pertinente alla verifica dei vettori disponibili per le alternative dense/ibride; non si impone agli altri ruoli di ripetere dati già ricevuti.

## Cosa è migliorato rispetto alle prove precedenti

Il critico cita `verified_facts.runtime_behaviours` e riconosce che il prompt fisso di `generate` copre grounding, citazioni, astensione e trattamento dei documenti come dati. Non chiede un agente soltanto per ottenere quelle policy e non insiste sul parametro inesistente `generate.require_sources`.

GraphRAG è esplicitamente escluso (`not_needed`) con motivazione teorica. Documenti, Chunking, Classic RAG, Contesto e Prompt restituiscono candidati strutturati. Il progettista seleziona ID reali delle specifiche e produce una ricetta `baseline`. Le scelte di parsing, chunking, query e generazione restano da verificare empiricamente: il modello della risposta proposto è `openai/gpt-4o-mini`, distinto dal modello interno GLM del counselor, e la sua disponibilità non è stata provata con chiamate.

Non si può dichiarare una superiorità generale del modello: questa è una sola run dev dopo modifiche al modello, al ragionamento, ai contratti e al contesto. Inoltre il percorso reale con checkpoint delle riparazioni e la gestione delle domande non sono esercitati, perché non c'è una revisione negativa accettata né messaggi. Restano verificati offline.

## Errore trovato nella compilazione

Dopo avere chiuso la raccolta delle chiamate reali è stata eseguita una **diagnosi locale**, senza chiamate modello o preparazioni. `compile_pipeline_design` produce un grafo strutturalmente valido e dichiara `preservation.status=passed`, ma il controllo copre soltanto le specifiche selezionate di retrieval, contesto e generazione e la topologia del template.

Il progetto teorico richiede:

- un componente `query-transform` con `multi_query(count=2, include_original=true, language=it)`;
- chunking strutturale primario con `max_tokens=256`, `overlap=0`.

Il Flowgraph compilato contiene invece solo `query`, `index_ref`, `retrieve`, `context`, `generate`: **nessun nodo `multi_query`**. Riusa l'indice esistente con **chunking `tokens`, 256/32**, anziché applicare la scelta strutturale. La ricetta mappa la trasformazione a `query` e il chunking a `base_index`; questi mapping non rappresentano le operazioni dichiarate nel testo. Il compilatore li accetta perché verifica principalmente stage e target, non la semantica completa delle operazioni.

La diagnosi riporta `structural=true`, `can_run=true` e `multi_query_preserved=false`. `can_run` è un piano tecnico senza esecuzione e **non prova fedeltà al progetto o qualità**. Nessuna bozza è stata salvata o applicata, nessun indice attivato e nessuna risposta generata da questa diagnosi. Gli artefatti della run non sono stati riscritti con un falso risultato positivo di compilazione.

Evidenze: [confronto progetto/compilazione](compilation-comparison.json) e [output del compilatore](compile-diagnostic.json). Il prossimo intervento deve fare sì che il compilatore rappresenti queste scelte oppure rifiuti la ricetta con il motivo preciso; non deve dichiarare preservato un componente che viene ridotto a un'operazione diversa.

## Riproducibilità

```sh
.venv/bin/python -m scripts.run_glm_counselor --output documentazione/valutazioni/consulente-specialisti-2026-11-10/glm-full-1 --budget-usd 0.41 --live
```

Runner con controllo USD condiviso, prezzi espliciti GLM, zero quota token separata nella campagna e snapshot degli hash. [Riepilogo](summary.json), [progetto/revisione/eventi](result.json), [ledger e input/output redatti](provider-calls.json), [protocollo](protocol.json). Trace interna conservata; nessuna nuova verifica di Langfuse.

## Correzione successiva, 13 novembre 2026

La diagnosi sopra resta il risultato storico della run e non viene sovrascritta. Il compilatore aggiornato rifiuta questa ricetta v1 perché `query` e `base_index` non codificano la multi-query e il nuovo chunking proposti. La nuova ricetta v2 richiede selezioni tipizzate e una revisione del progetto: non si può attribuire retroattivamente al critico l'approvazione di parametri ricostruiti dal testo. I test offline dimostrano che una ricetta v2 esplicita conserva le scelte, prepara un indice separato ed esegue le varianti di ricerca con un generatore simulato. [Dettagli](../../../FEDELTA_FLOWGRAPH_COMPILATO.md).
