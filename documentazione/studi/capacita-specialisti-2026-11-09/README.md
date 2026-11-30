# Studio delle capacità e piano degli specialisti

9 novembre 2026. **Nessuna implementazione del counselor, nessuna nuova chiamata
OpenRouter, nessuna configurazione privata letta.**

Aprire lo [studio HTML con catalogo filtrabile](studio.html) oppure il
[piano completo Markdown](STUDIO_E_PIANO.md). L’HTML è autonomo, senza rete:
permette di cercare fra i parametri, filtrare per responsabile e aprire schema
completo del campo/modello e prompt proposti. Non è una nuova UI dell’app.

## Cosa contiene

- 54 famiglie configurabili/input, 463 dichiarazioni dirette di campo e
  908 percorsi espansi: modelli condivisi ripetuti nei diversi contesti.
- Tutti i 25 tipi di nodo query e 106 operazioni API; 74 parametri operativi,
  44 opzioni CLI e 33 riferimenti ai nomi di variabili di avvio.
- Copertura di ogni campo con un responsabile o un’autorità di sistema/utente.
- Piano e prompt per tutti i 16 ruoli esistenti e due ruoli proposti, `models`
  ed `evaluation`, non aggiunti al backend.
- 93 operazioni logiche proposte per tool, con input/output/effetti e ruoli.
  Non vengono caricate tutte in un prompt; possono condividere pochi handler.
- 26 note sulle condizioni runtime, campi inattivi e differenze UI/API.

## File principali

- [Studio e schede dei 18 ruoli proposti](STUDIO_E_PIANO.md).
- [Catalogo completo con default, valori, limiti, superficie e proprietario](CATALOGO_PARAMETRI.md).
- [CSV dei parametri](parametri.csv) e [percorsi annidati JSON](parametri.json).
- [Piano agenti JSON e prompt integrali](piano-agenti.json); [contratto comune](prompts/comune.txt).
- [Tool proposti, contratto per operazione](TOOL_PROPOSTI.md) e [JSON](tool-proposti.json).
- [Schemi reali](schemi-modelli.json), [catalogo nodi](catalogo-nodi.json),
  [famiglie e fonti](famiglie.json), [effetti per contesto](effetti-per-contesto.json).
- [Mappa API](mappa-api.json), [parametri operativi](parametri-operazioni-api.json),
  [OpenAPI app](openapi-app.json), [OpenAPI account](openapi-account.json).
- [Opzioni CLI](parametri-cli.json), [nomi delle variabili d’avvio](configurazione-avvio.json).
- [Manifest/hash delle fonti](manifest.json), [verifiche](verifica.json).

## Evidenze e limiti

Le fonti sono i contratti Python, i componenti React e il codice che esegue i
parametri, oltre alle guide aggiornate. OpenAPI è stata generata in directory
temporanee isolate: non è stata interrogata una sessione dell’utente.
Non sono stati letti valori di segreti o impostazioni del suo account.

«Tutti» riguarda le interfacce configurabili finite del codice ispezionato.
Le chiavi arbitrarie dei metadati e gli schemi di server MCP/endpoint esterni
sono insiemi aperti: il piano richiede di scoprirli nel contesto autorizzato,
non afferma di averli enumerati senza un servizio. Layout, zoom e filtri di
sola visualizzazione sono distinti dai parametri che cambiano l’esecuzione.

L’esposizione UI è ricavata dai sorgenti, con controlli condizionali e lacune
esplicite. Non c’è stata una nuova QA browser del documento. Il modello
completo mostra anche i riferimenti annidati; i limiti incrociati possono
richiedere i validatori Python e le note runtime, non solo JSON Schema.

Il codice di produzione non è cambiato: non è stato necessario ripetere le
419 prove del blocco precedente. Sono controllati hash di 110 sorgenti,
copertura di famiglie e nodi, responsabilità, prompt, JSON, collegamenti e
sintassi JavaScript del lettore. Non sono benchmark della qualità degli agenti.

## Rigenerazione documentale

I file generati dipendono dalla versione dei sorgenti. Conservare questa
cartella come snapshot; per studiare una versione successiva copiarla in una
nuova cartella e aggiornare anche testo, proprietà UI e note di efficacia.

Dalla radice del progetto, senza inferenza:

```sh
.venv/bin/python documentazione/studi/capacita-specialisti-2026-11-09/estrai_catalogo.py
.venv/bin/python documentazione/studi/capacita-specialisti-2026-11-09/completa_catalogo.py
.venv/bin/python documentazione/studi/capacita-specialisti-2026-11-09/componi_piano.py
.venv/bin/python documentazione/studi/capacita-specialisti-2026-11-09/componi_tool.py
.venv/bin/python documentazione/studi/capacita-specialisti-2026-11-09/render_studio.py
```

`STUDIO_E_PIANO.template.md` contiene il testo di base; `componi_piano.py`
conserva le istruzioni dei singoli ruoli. Sono generatori di documentazione,
non componenti installati nel consulente.
