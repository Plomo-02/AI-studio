# Trace Langfuse in locale

Setup verificato sul Mac arm64 l'8 novembre 2026: Docker Desktop 4.98.0,
engine 29.9.2, Langfuse server/worker 4.76.0 e SDK Python 4.18.0.
Le inferenze restano su OpenRouter; Langfuse registra gli eventi in locale.

## Installazione e avvio

Docker Desktop deve essere installato dalla fonte ufficiale e avviato.
Il bootstrap ordinario di AI Studio non installa Docker globalmente.

```bash
uv sync --locked --extra observability
bash scripts/langfuse-local.sh up
bash scripts/langfuse-local.sh status
RAG_WORKSPACE=.cache/macos-advisor-audit bash scripts/start-ui.sh
```

Se un server AI Studio occupa già la porta 8000, arrestarlo dal terminale che
lo ha avviato prima dell'ultimo comando. La sola modifica ai file non aggiorna
un processo Python esistente. Durante questa sessione il riavvio finale è
rimasto bloccato dalla revisione automatica delle approvazioni; le campagne
standalone hanno invece usato la nuova strumentazione.

Interfaccia: [Langfuse locale](http://localhost:3000/project/ai-studio/traces).
Account locale `lab@localhost.test`; password generata nel campo
`LANGFUSE_LOCAL_PASSWORD` di `.cache/langfuse/.env`. Aprire il file nell'editor
locale quando serve accedere; non copiarlo in report, screenshot o chat.

`scripts/langfuse-local.sh` genera al primo avvio credenziali casuali con
permessi 600. `.cache/langfuse/sdk.env` contiene soltanto URL/chiavi del
progetto Langfuse e l'abilitazione trace. Nessuna chiave OpenRouter è copiata.
La directory è esclusa da Git. `uv.lock` è aggiornato per l'extra opzionale.

Il compose avvia web, worker, PostgreSQL, Redis, ClickHouse e MinIO.
Solo web 3000 e endpoint media 9090 sono pubblicati su **127.0.0.1**;
i database restano nella rete Docker. Telemetria server disabilitata.
I tag delle immagini sono in `infra/langfuse/compose.yml`; server/worker e
ClickHouse hanno versioni esplicite, alcune dipendenze tag di serie. Il pinning
per digest non è ancora completato: questi tag non equivalgono a un lock immutabile.

```bash
bash scripts/langfuse-local.sh logs
bash scripts/langfuse-local.sh stop
```

`stop` conserva volumi e trace. Non usare `down -v` per un arresto ordinario.
Per un processo Python avviato senza lo script UI, impostare prima:

```bash
export RAG_TRACE_ENV_FILE="$PWD/.cache/langfuse/sdk.env"
```

Senza configurazione esplicita l'esportatore resta disabilitato. Lo script UI
riconosce automaticamente il file SDK locale. L'extra è opzionale: un errore
dell'esportatore non deve interrompere né ripetere inferenze dell'applicazione.

## Cosa cercare

La lista Tracing comprende `consulente`, `consulente.ruolo`, `pipeline`,
`nodo`, `openrouter` e `strumento`, annidati secondo il contesto effettivo.
Filtro `level:ERROR` per gli errori; aprire una pipeline per vedere nodo,
generazioni, tool, input/output pubblici, tempi e uso/costo quando riportati.
Un consulente che conclude `incomplete` senza eccezione non è necessariamente
marcato ERROR: leggere anche report e stato del lavoro.

Prova verificata nel browser: calcolo `173 + 289`, trace
`d461475895e1ed110bbb97fddcaedf48`, risultato tool 462 e rifiuto delle citazioni.
La schermata è conservata in `.cache/langfuse-calcolo.jpg`.
Prompt e risposte permettono di verificare il comportamento pubblico; i campi
reasoning/thought, le credenziali e i valori della chiave runtime vengono
oscurati prima dell'esportazione. Le trace contengono comunque testo del
corpus e delle domande, conservato nel Docker locale.

Verificati HTTP 200 della salute/API, autenticazione SDK e ricezione eventi,
oltre alla navigazione del dettaglio nel browser. Le trace del vecchio PC non
sono importate. Le trace native di AI Studio e gli artefatti delle run restano
il riferimento per gli ID, gli intervalli delle fonti e il workflow eseguito.

Fonti di configurazione:
[Docker Compose ufficiale](https://langfuse.com/self-hosting/deployment/docker-compose),
[inizializzazione automatica](https://langfuse.com/self-hosting/administration/headless-initialization),
[SDK](https://langfuse.com/docs/observability/sdk/instrumentation).


Aggiornamento successivo dell'8 novembre: limite temporaneo della revisione
rientrato, server AI Studio sulla porta 8000 avviato con il nuovo codice.
Vedere il registro Mac. Il pinning Docker tramite digest rimane aperto.
