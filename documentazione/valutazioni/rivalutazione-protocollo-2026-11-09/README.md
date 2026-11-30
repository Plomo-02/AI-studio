# Rivalutazione del consulente dopo le correzioni del protocollo

9 novembre 2026. Budget autorizzato massimo **0,30 USD**, 160 richieste,
2.000.000 token stimati. [Protocollo congelato](protocol.json) e
[autorizzazione registrata](authorization.json).

## Esito

- **58 tentativi OpenRouter: 57 completati, uno HTTP 429.**
- **Subtotale noto: 0,020839782 USD.** Una chiamata senza costo riportato;
  totale `null`. Non si assume costo zero per il 429.
- Progetto teorico completato e approvato dal modello, ma con errore semantico
  sull’alternativa con embedding locali.
- Creazione semplice fermata dal provider; GraphRAG incompleto con risorsa non
  selezionata; memoria rifiutata per collegamento incompatibile e poi fermata
  dal limite prudenziale della campagna.
- Nessuna proposta costruita per un confronto delle risposte. Calcolo,
  astensione e conversazioni non rivalutati end-to-end.
- Novera originale: 16 documenti sintetici, 32 domande dev, nessun holdout.
  Nessuna modifica al prodotto durante la raccolta; indice attivo conservato.

[Consuntivo aggregato](campaign-summary.json). La [sezione leggibile dei risultati](attempt-2/report-section.md)
è inclusa anche nel [report principale aggiornato](../../rapporti/interazioni-agenti-2026-11-08/report.md).

## Limite prudenziale

Prenotati 1.997.101 token stimati tramite byte UTF-8 più output massimo.
Usage riportato per le 57 risposte: 548.714 input e 42.045 output, totale
590.759. La richiesta fallita non ha usage. Il limite preventivo è stato
raggiunto prima della spesa monetaria massima; non è stato modificato dopo
l’avvio. Questo arresto appartiene al protocollo di valutazione, non dimostra
un fallimento della memoria del modello.

## Artefatti

- [Registro automatico di rifiuti e consegne](attempt-2/error-register.json).
- [Otto rilievi di proposta/costruzione e due problemi di provider/valutazione](attempt-2/findings.json),
  con riferimenti e hash dei valori citati. Sono nuove istanze, anche di classi già note.
- [Ledger completo e output pubblici](attempt-2/provider-calls.json), con percorsi
  dei payload inviati. Nessun ragionamento privato o credenziale incluso.
- [Prove selezionate dei modelli](attempt-2/selected-model-evidence.json).
- [Contratto context e prova del KG non pronto](attempt-2/contract-and-readiness-proof.json).
- [Due fixture di output reali rifiutate nel replay offline](attempt-2/new-replay-fixtures.json).
- [Copertura delle correzioni nei payload effettivi](attempt-2/protocol-coverage.json).
- [Manifest di esecuzione e hash del programma di prova](attempt-2/execution-manifest.json).
- [Sorgente esatto dell’harness eseguito](attempt-2/harness-eseguito.py), verificato contro il suo hash.
- [Verifica Langfuse](attempt-2/langfuse-verification.json): HTTP 200, cinque
  osservazioni restituite per la radice; copertura completa delle chiamate nella
  gerarchia non verificata. Trace `d95bc755ccfe7020e8396d24335a4942`.

Le fonti delle singole consulenze:
[teorico](attempt-2/theoretical-simple/consultation.json),
[semplice](attempt-2/novera/create/consultation.json),
[GraphRAG](attempt-2/novera/improve/consultation.json),
[memoria](attempt-2/novera/memory/consultation.json).

I controlli di retrieval sono [BM25](attempt-2/controls/baseline.json),
[BM25 con più contesto](attempt-2/controls/bm25-strong.json) e
[GraphRAG valido](attempt-2/controls/graphrag-valid.json). Tutti coprono le evidenze
annotate delle 30 domande dev per le quali la metrica è definita; due domande
senza risposta non hanno score di retrieval. Non sono risultati generativi.

## Tentativi e riproducibilità

Il primo avvio è fallito prima di qualsiasi inferenza: il programma di prova
passava `parser` alla factory dell’app, che non accetta quell’argomento.
Il solo harness è stato corretto per impostare il parser rifiutante nei
provider del consulente. Primo errore, manifest e summary sono preservati
nella radice. La campagna reale è nella sottocartella `attempt-2`.
[Elenco dei tentativi](attempts.json). Non è stata scartata spesa per ripartire.

Il programma è `scripts/reevaluate_advisor_protocol.py`. Prima è stato eseguito
senza `--live`, poi sono stati controllati Ruff, i blocchi degli ausiliari e
l’iniezione dei provider senza rete. Avvio riuscito:

```sh
.venv/bin/python -m scripts.reevaluate_advisor_protocol --output documentazione/valutazioni/rivalutazione-protocollo-2026-11-09/attempt-2 --workspace .cache/rivalutazione-protocollo-2026-11-09-attempt-2 --budget-usd 0.30 --live
```

Log di esecuzione: `.cache/rivalutazione-protocollo-2026-11-09-attempt-2.log`.
Non rilanciare il comando sullo stesso ledger o workspace: il programma lo
rifiuta. Una nuova campagna richiede protocollo e autorizzazione appropriati.

I riferimenti nei rilievi, i JSON, i costi, le coperture, gli hash delle fonti
congelate e le due fixture sono verificati offline. Il prodotto non è stato
modificato: rimane valida l’ultima suite 419 superati/uno escluso Windows.
L’HTML del report è stato rigenerato. Non viene dichiarata una nuova QA browser
del file locale, che il browser di automazione non consente di aprire.
