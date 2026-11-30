# Ricerca parametri, dataset e scheda tecnica

Dal workspace Grafi aprire **Sperimenta parametri**. Il confronto usa il grafo corrente, le sue connessioni reali e un dataset privato dell'account. Le domande sono eseguite indipendentemente, senza leggere o aggiornare la chat attiva.

## Preparare le domande

**Usa domande annotate FastAPI** importa le 20 domande del corpus pilota, se i documenti sono compatibili. Per un altro corpus usare l'editor oppure importare JSON/CSV. Il dataset non viene trattato come un'annotazione del nuovo corpus soltanto perché le domande hanno lo stesso testo.

Per Recall, Precision, MRR, nDCG e copertura del contesto occorrono domande rispondibili con passaggi fonte annotati. L'editor richiede un estratto esatto e univoco del testo canonico; il backend lo converte in intervalli sul documento. Questi intervalli restano validi cambiando i chunk. Un documento diverso, una citazione inesistente o ambigua vengono rifiutati. Il JSON accetta anche `evidence_sets` con intervalli di caratteri già annotati.

Per la correttezza della risposta occorrono risposte di riferimento; le domande dichiarate non rispondibili hanno come esito atteso l'astensione. Faithfulness e pertinenza possono essere valutate anche senza una risposta di riferimento, con le limitazioni del giudice LLM. Una domanda senza annotazioni non riceve un punteggio retrieval inventato.

Esempio di struttura JSON, da compilare con dati effettivi del corpus:

```json
{
  "questions": [
    {
      "id": "dev-1",
      "question": "Domanda sul documento",
      "expected_answer": "Risposta corretta verificata",
      "split": "dev",
      "answerable": true,
      "sources": [
        {"document_name": "manuale.md", "quote": "Passaggio letterale e univoco del documento"}
      ]
    }
  ]
}
```

Il CSV usa le colonne `question,expected_answer,document_name,quote,split,answerable`; `id`, `category` e `language` sono opzionali. Sono ammessi fino a 200 quesiti. I dataset sono versioni immutabili identificate dal contenuto e isolate per account.

## Eseguire la ricerca

Ogni riga della griglia identifica un nodo, un parametro e un elenco JSON di valori, per esempio `retrieve.top_k = [3, 5, 10]`. Sono supportati anche parametri annidati. Per un nodo Indice usare `chunking.max_tokens`, `chunking.overlap`, `chunking.strategy` e gli altri campi del chunking, oppure variare `index_id` tra snapshot già preparati.

Il backend costruisce il prodotto cartesiano completo, aggiunge la baseline e deduplica le combinazioni identiche. Limiti: sei parametri, otto valori per parametro, fino a 128 configurazioni e 2.000 run. Una griglia oltre il limite viene rifiutata, senza troncarla silenziosamente. Configurazioni non valide vengono elencate con il loro errore e non possono vincere.

**Calcola combinazioni** mostra il numero di prove e le richieste stimate. **Avvia confronto** esegue il motore vero: per le metriche retrieval disattiva i nodi classici Risposta; gli altri nodi generativi o agenti del grafo restano attivi. Per le tre metriche sulla risposta genera anche la risposta e chiama un giudice per ogni prova. Il comportamento rimane quello mostrato dalle frecce del grafo.

Il k di valutazione è fisso fra tutte le varianti, distinto dal top-k che si sta cercando; Evidence Recall@5 resta a cinque. Le combinazioni sono ordinate per media della metrica scelta sulle domande `dev`; a parità si preferisce il costo noto minore, poi la baseline. I tempi sono riportati ma non fungono da criterio di selezione, per evitare scelte basate su piccole oscillazioni di latenza.

Le domande `test` non scelgono i parametri. Se richiesto, soltanto vincitore e baseline vengono valutati su questo split dopo la selezione. Con poche domande o senza test separato il pannello espone il limite; la proposta è la migliore tra le combinazioni provate su quel dataset, non una garanzia generale. Le varianti con errori, punteggi mancanti o prove incomplete sono escluse dalla classifica. Se il budget o l'interruzione fermano la ricerca, si conservano le prove ma non si pubblica una raccomandazione completa.

I limiti complessivi di richieste e token vengono applicati prima delle chiamate, anche dentro loop, tool e giudizi; ogni run ha inoltre il proprio limite. I token sono stime conservative e non un tetto in valuta. Un costo non riportato dal servizio rimane sconosciuto. Il confronto dei tempi usa la durata della pipeline; il costo della prova include l'eventuale giudice.

Il chunking locale viene preparato in nuove versioni senza cambiare l'indice attivo. Nuovi indici densi e grafi di conoscenza richiedono preparazione compatibile; per confrontare chunking semantico usare snapshot già preparati, variando `index_id`. La griglia non avvia implicitamente una costruzione semantica fuori dal budget.

## Applicare e consultare i risultati

La tabella mostra punteggi, domande valutate, tempi, costi ed errori, con accesso alle singole run. **Applica al grafo** aggiorna la bozza e resta annullabile; non attiva globalmente un indice e non salva una versione del grafo senza il comando apposito. Se il grafo è cambiato dopo l'esperimento, il backend rifiuta la vecchia proposta. Risultati e storico restano nell'account e si possono esportare in JSON.

Gli esperimenti usano un thread locale, con interruzione cooperativa. Dopo un riavvio quelli non terminati risultano interrotti e conservano le prove salvate; non ripartono automaticamente. Le run prodotte hanno anche i log dell'esperimento. Il monitoraggio legge snapshot in memoria durante l'esecuzione; i file JSON vengono sostituiti atomicamente e su Windows si ritentano brevemente i blocchi temporanei di condivisione.

API principali: `POST /api/datasets`, `/api/datasets/import`, `/api/datasets/pilot`; `POST /api/experiments/plan`; `POST /api/experiments`; `GET /api/experiments/{id}`; `POST /api/experiments/{id}/cancel`; `POST /api/experiments/{id}/recommendation`.

## Scheda tecnica per il coding agent

Il pulsante **Scheda tecnica** apre un'anteprima e offre **Scarica file per coding agent** (`.md`) e **Stampa / Salva PDF**, tramite la stampa del browser.

Il file include ordine di esecuzione, risultato scelto, porte e frecce, prompt completi, parametri e memoria dei nodi, modelli globali e override, limiti della run, configurazioni e versioni degli indici/chunking, schemi dei tool HTTP e connessioni MCP/Jev/Laya da ricreare. Contiene il grafo JSON completo e le verifiche comportamentali da mantenere nel codice di destinazione.

Il file esclude chiavi API, token OAuth, client secret e messaggi della chat. Le credenziali nei campi query URL noti vengono sostituite con segnaposto. I riferimenti ai servizi sono locali all'account e vanno rimappati nel progetto di destinazione. L'anteprima e la stampa trattano il testo dei prompt come testo, senza eseguire HTML. API: `POST /api/graphs/technical-export`.

## Metriche disponibili

Il pannello **Metriche disponibili in AI Studio** descrive retrieval (Recall, Precision, MRR, nDCG e insieme completo), copertura del contesto e validità dei riferimenti, Faithfulness/pertinenza/correttezza su rubrica LLM 0/0,5/1, tempi, volumi, token, richieste, costi disponibili, cache e diagnostica. Queste ultime sono osservazioni di runtime; le metriche qualità richiedono annotazioni o un giudice, come indicato nell'interfaccia.
