# Dataset sintetico Novera v1

Sedici documenti Markdown e 64 domande in italiano: 32 dev e 32 test. I servizi, i team, i parametri e tutte le informazioni sono inventati. Licenza CC0-1.0. Non contiene dati personali o del corpus dell'utente.

`golden.json` è importabile nel formato Golden dataset di AI Studio. `corpus/` contiene le fonti necessarie: le annotazioni si riferiscono ai loro nomi relativi, compreso il prefisso `servizi/`. Il comando di valutazione importa automaticamente fonti e golden in un workspace separato. `oracle.json` conserva controlli lessicali supplementari sulle risposte; `conversations.json` contiene due prove su più turni. `manifest.json` fissa hash, versione e conteggi.

Le domande coprono parametri diretti, retry, procedure, tabelle, ownership, collegamenti fra documenti, policy correnti e archiviate e quattro casi senza risposta. Ogni domanda rispondibile ha risposte attese e citazioni letterali univoche, validate sul testo canonico. Il corpus include anche un tentativo innocuo di istruzioni nel documento per osservare il trattamento delle fonti come dati.

Lo split separa attributi e domande, con documenti condivisi. Non misura la generalizzazione a domini sconosciuti. I dati sono costruiti deterministicamente e verificati automaticamente; non sono stati revisionati da esperti umani. La copertura delle parole attese è un controllo conservativo e va letta insieme alle risposte e al giudizio su rubrica.

Rigenerazione senza richieste remote:

```powershell
.venv\Scripts\python.exe scripts\build_advisor_dataset.py
.venv\Scripts\python.exe scripts\evaluate_advisor.py
```

Prova del consulente con il modello OpenRouter configurato:

```powershell
.venv\Scripts\python.exe scripts\evaluate_advisor.py --live
```

Il workspace predefinito è `.cache/advisor-evaluation-v1`, distinto dagli account dell'app. I risultati sono in `documentazione/valutazioni/consulente-sintetico-v1`. `--scenario create|improve|memory` limita la prova; `--output` e `--workspace` permettono nuove repliche senza sovrascrivere i risultati precedenti. La modalità live effettua chiamate reali entro limiti di richieste, token e costi riportati; non esegue endpoint personalizzati o MCP operativi.

Il [rapporto del 7 novembre](../../documentazione/VALUTAZIONE_CONSULENTE_SINTETICA.md) include anche le proposte rifiutate. `scripts/report_advisor_evaluation.py` rigenera la valutazione aggregata e il rapporto HTML delle due serie conservate.
