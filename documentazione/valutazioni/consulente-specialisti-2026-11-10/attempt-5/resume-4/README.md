# Verifica reale del nuovo flusso — 10 novembre 2026

## Protocollo e risultato

Su richiesta dell'utente è stata eseguita una verifica mirata del tratto modificato. Il job del tentativo 5 è ripartito dal **progetto già prodotto**, prima della revisione: non è una nuova esecuzione completa dall'analista. La revisione precedente e lo stato iniziale sono conservati in [checkpoint-before-recheck.json](checkpoint-before-recheck.json). L'operazione `graph.update_state(..., as_node='design')` ha riaperto il nodo di revisione; l'evento `diagnostic_review_recheck` registra il passaggio. Il [protocollo](resume-protocol.json) congela gli hash aggiornati e indica `updated_contract=true`, `recheck_review=true`.

Modello invariato: `qwen/qwen3.7-flash` via OpenRouter, ragionamento disabilitato come nelle prove precedenti. Stesso corpus sintetico Novera e stesso progetto, nessun contenuto holdout inviato; zero contaminazioni rilevate dal controllo locale. Nessuna esecuzione della pipeline RAG o valutazione delle sue risposte.

Esito: **failed** dopo **4 nuove chiamate**, tutte del critico. **0,002250138 USD** nuovi costi riportati. Il limite di richieste non è stato raggiunto: l'arresto dipende dai quattro output consecutivi rifiutati e dal limite di passi del ruolo.

Totale tentativo 5, incluse le fasi precedenti: **42 chiamate e 0,018261416 USD riportati**. Totale campagna: **71 richieste/tentativi su 80**, **0,030062066 USD riportati**, più riserva stimata di 0,0005435 USD per la richiesta storica senza risposta, ossia 0,030605566 USD includendo la riserva. Nove richieste restano nel limite autorizzato. Il ledger di questa directory è cumulativo: non sommarlo ai ledger delle riprese precedenti.

## Comportamento osservato

Il critico riceve i fatti strutturali estratti dal codice e classifica le proprie contestazioni. Continua però a richiedere `generate.require_sources`; il contratto attuale di `generate` espone soltanto `model` e `max_output_tokens`. Tutte e quattro le risposte vengono rifiutate con:

```text
Correzione non supportata: generate.require_sources; parametri configurabili: ['max_output_tokens', 'model']
```

L'elenco corretto dei parametri è presente in `verified_facts.configurable_parameters.generate` nel payload, e il feedback dei retry ripete il vincolo. Il modello non modifica la richiesta. Il controllo deterministico evita che questa correzione non valida venga inoltrata allo specialista Prompt. **Non è stata accettata alcuna nuova revisione** e nessuno specialista viene riaperto in questa verifica. Il campo `design_review` eventualmente presente nell'export è quello della revisione precedente, non un nuovo risultato accettato.

Il critico ripete anche l'accusa di collegamento mancante, sebbene Generazione dipenda già da Contesto. Nel campo strutturato inverte però i ruoli: segnala `component_id=context_preparation`, `dependency=generation`, mentre nel testo chiede di aggiungere Contesto alle dipendenze di Generazione. Il controllo attuale non rileva questa incoerenza fra testo e campo strutturato, perché verifica la coppia dichiarata. Anche l'aggiunta della coppia invertita produrrebbe un ciclo: il controllo delle correzioni dovrebbe quindi verificarne l'effetto sul DAG, oltre alla presenza della singola dipendenza.

Le formulazioni delle critiche riprendono quasi letteralmente la revisione precedente, ricevuta in `previous_review`. È un possibile effetto di ancoraggio, non una causa dimostrata da un confronto controllato. Sarebbe utile confrontare una revisione indipendente sul medesimo progetto, senza il precedente giudizio, mantenendo invariato il resto.

**Zero tool richiesti**: tutte le quattro azioni sono `finish`. Per sapere quali parametri sono configurabili non mancavano informazioni: erano già nei fatti verificati e nel feedback. L'assenza di tool non spiega da sola il fallimento.

## Copertura e limiti

Questa prova conferma con output reali il rifiuto di una correzione su un parametro inesistente. Non verifica il nuovo checkpoint per singolo specialista, le riattivazioni GraphRAG o la risposta obbligatoria alle domande: il critico si blocca prima di quei passaggi. Tali percorsi rimangono verificati offline nella suite da 462 test superati e uno saltato.

Il progetto rimane invariato e senza ricetta compilabile. Nessun miglioramento empirico della qualità del counselor o della pipeline RAG viene dichiarato. La raccolta è terminata al fallimento, senza correzioni del codice o ulteriori richieste a pagamento durante il tentativo.

## Comando

```sh
.venv/bin/python -m scripts.resume_advisor_design_specialists --source documentazione/valutazioni/consulente-specialisti-2026-11-10/attempt-5 --checkpoint documentazione/valutazioni/consulente-specialisti-2026-11-10/attempt-5/resume-3 --output documentazione/valutazioni/consulente-specialisti-2026-11-10/attempt-5/resume-4 --workspace .cache/advisor-specialists-novera-2026-11-10-attempt-5 --updated-contract --recheck-review --live
```

Il runner ha superato Ruff ed è stato preparato offline prima dell'esecuzione. [Riepilogo](pilot-summary.json), [risultato ed eventi](pilot-result.json), [ledger e risposte](pilot-provider-calls.json). Non sono state aggiunte trace Langfuse: la prova conserva gli artefatti interni.
