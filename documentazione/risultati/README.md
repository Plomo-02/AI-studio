# Baseline BM25 del 29 ottobre 2026

Esecuzione reale, solo retrieval, nessuna richiesta generativa. Configurazione: chunk a token E5 384/48, top-k 5, nessun reranking, nessun filtro. Corpus: 30 pagine FastAPI con snippet risolti. Set: 20 domande dev, di cui 17 rispondibili. Le evidenze sono controllate dall'assistente; la revisione umana è ancora da fare.

File completi: [JSON](baseline-bm25.json) e [CSV per domanda](baseline-bm25.csv).

| Misura | Risultato |
| --- | --- |
| Evidence Recall@5 | 0,7941176471 |
| Complete evidence rate | 0,7647058824, cioè 13/17 |
| Domande rispondibili valutate | 17 |
| Domande non rispondibili, escluse dal denominatore | 3 |
| Chiamate LLM | 0 |
| Correttezza generativa e astensione semantica | Non misurate |

Un'evidenza è coperta se almeno l'80% del suo intervallo canonico è nell'unione dei primi cinque chunk della stessa fonte/versione. La recall è la frazione delle evidenze coperte per domanda, mediata sulle rispondibili. In presenza di insiemi alternativi sufficienti, si sceglie quello con copertura migliore. Complete evidence richiede che ogni evidenza di almeno un insieme sufficiente sia coperta. Per una sola evidenza basta quindi coprire il suo intervallo all'80%.

Le domande dev-01, dev-13 e dev-17 non recuperano la relativa evidenza; dev-15 recupera una delle due evidenze necessarie. Non si corregge la baseline per nascondere gli errori. Le domande sono poche e alcune condividono evidenze, quindi il risultato non stima la qualità generale. Tempi mediani e p95 nel JSON descrivono questa singola esecuzione locale; non sono un benchmark di produzione e non includono il tempo di indicizzazione o caricamento dell'indice.

Riproduzione:

```powershell
.\.venv\Scripts\python.exe -m raglab ingest data\fastapi-pilot
.\.venv\Scripts\python.exe scripts\build_questions.py
.\.venv\Scripts\python.exe -m raglab evaluate
```

I nuovi risultati vengono scritti in `reports/baseline-bm25/`; cambieranno le misure di tempo, mentre gli score deterministici devono essere riproducibili a parità di artefatti e configurazione.

## Verifica delle tre modalità dal frontend

Il [report del test singolo](search-modes-smoke.json) conserva tre run reali della stessa domanda italiana `dev-17`. BM25 e densa sono esecuzioni di solo retrieval; l'ibrida comprende anche una risposta generativa. Non è un confronto aggregato né una misura conclusiva delle tre architetture.

| Modalità | Evidence Recall@5 rispetto agli intervalli annotati |
| --- | --- |
| BM25 | 0 |
| Densa | 1 |
| Ibrida RRF | 0 |

La run ibrida ha comunque recuperato un altro passaggio di `query-params.md` con l'indicazione di usare il default `None` e ha prodotto una risposta coerente col riferimento. Quel passaggio equivalente non è fra gli intervalli attualmente annotati: questo caso segnala la necessità di arricchire e rivedere gli insiemi alternativi di evidenze prima di un confronto sistematico. I punteggi sono lasciati come misurati. Non si presume che RRF migliori ogni domanda.

L'embedding della query è stato calcolato nella run densa e riutilizzato dalla run ibrida: il report distingue costo reale e cache hit. La prima indicizzazione completata del corpus ha consumato 82.352 token e 0,00082352 USD riportati da OpenRouter, separati dai costi delle domande.
