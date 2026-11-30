# Avviare una run Novera con TOML e vedere la trace

Configurazione: [`config/novera-counselor.toml`](../config/novera-counselor.toml). Contiene il tetto complessivo autorizzato (0,50 USD), il costo precedente già riportato e riservato (0,230519796 USD), il tetto della prossima run (0,20 USD), le directory di output e l'opzione Langfuse. Non contiene credenziali. Il runner somma automaticamente i costi noti e le riserve dei tentativi successivi presenti nella directory `output_root`; rifiuta una nuova run che supererebbe il tetto. Per un altro dataset o modello serve un runner diverso: questi sono fissati dal protocollo Novera/GLM.

Dalla cartella del progetto:

```bash
bash scripts/run-novera.sh --plan
bash scripts/run-novera.sh
```

`--plan` controlla budget e configurazione senza chiamare modelli. Il secondo comando è una nuova run reale: avvia Docker Desktop e il Langfuse locale quando necessari, attende che siano pronti, poi chiama OpenRouter. Stampa i percorsi del workspace isolato e della cartella risultati. Ogni run riceve un nome nuovo; un lock impedisce due avvii contemporanei tramite questo comando. Al termine il runner esporta le trace in attesa. Il limite di 0,20 USD è nel TOML; non sono introdotte quote aggiuntive della campagna sui token. Rimangono i limiti tecnici del motore.

Per vedere le nuove trace: aprire [Langfuse locale](http://localhost:3000/project/ai-studio/traces), accedere con `lab@localhost.test` e leggere la password in `.cache/langfuse/.env` (`LANGFUSE_LOCAL_PASSWORD`) sul proprio Mac. Le trace della run del 13 novembre già conclusa non appaiono in Langfuse perché quel processo non aveva l'esportazione attiva; i suoi eventi restano in `documentazione/valutazioni/consulente-specialisti-2026-11-13/glm-full-3/result.json` e le trace delle due query nel workspace `.cache/glm-counselor-novera-dev-3`.

In Langfuse si possono aprire le osservazioni annidate `consulente`, ruolo, `openrouter` e `strumento`; nelle query RAG, `pipeline` e `nodo`. Si vedono input/output pubblici, durata, stato ed errori; uso e costo compaiono quando il provider li riporta. Cercare `level:ERROR` per i passaggi falliti, ma leggere anche stato e report: un lavoro `incomplete` può terminare senza eccezione. Credenziali e campi di reasoning sono oscurati prima dell'esportazione; domande e testi del corpus restano nella copia locale di Langfuse. Langfuse mostra l'evidenza della sequenza, ma non genera automaticamente una spiegazione causale o una correzione consigliata.

La scheda **Trace** di AI Studio mostra gli errori dei nodi e la scheda **Risposta** l'errore generale della query. Per la consulenza, **Attività e log** mostra gli errori di validazione restituiti agli agenti. Gli export JSON conservano dettagli ulteriori rispetto alle etichette sintetiche dell'interfaccia. La [guida Langfuse](LANGFUSE_LOCALE.md) descrive l'installazione e le limitazioni.

Verifica del 13 novembre: `bash scripts/run-novera.sh --plan` ha restituito `ready`, con 0,181813546 USD riportati, 0,04870625 USD riservati e 0,20 USD per la nuova run; `PYTHONPATH=. .venv/bin/pytest tests/test_run_novera_config.py -q` ha superato la prova del budget cumulativo; Ruff e `bash -n scripts/run-novera.sh` sono passati. Non è stata lanciata una nuova run a pagamento per verificare questa scorciatoia; il servizio Docker era fermo prima dell'intervento.
