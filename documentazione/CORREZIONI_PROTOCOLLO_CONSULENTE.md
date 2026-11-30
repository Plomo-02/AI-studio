# Correzioni del protocollo del consulente

Aggiornamento del 9 novembre 2026. Primo intervento circoscritto successivo
all’[audit delle interazioni](rapporti/interazioni-agenti-2026-11-08/report.md).
Le modifiche sono state implementate e verificate localmente nella sessione
precedente; questa ripresa completa documentazione e attivazione sul Mac.

Sono corretti cinque meccanismi riproducibili. Non è stata ripetuta la
valutazione della qualità delle proposte e non è stata chiamata OpenRouter.
Il percorso teorico a tre ruoli resta separato dalla costruzione del Flowgraph.

## Contratti completi per i tool GraphRAG

Prima, gli schemi degli argomenti più grandi di 4.500 byte erano sostituiti
con una preview testuale. `graph_probe` e `graph_pilot` superavano la soglia.
Nella preview di `graph_probe` mancavano i campi radice `question` e `config`.
Il modello poteva quindi ricevere la descrizione di un tool senza vedere come
comporne correttamente gli argomenti.

Il runtime passa ora lo schema completo, comprese definizioni referenziate,
proprietà, campi obbligatori, default, enumerazioni e vincoli numerici.
Il backend continua a validare gli argomenti e ad applicare i permessi.
I budget generali continuano a limitare le richieste; non sono stati aumentati.

La regressione controlla il pacchetto effettivamente ricevuto dallo specialista
GraphRAG: entrambi gli schemi devono corrispondere a quelli dei modelli di
validazione. Verifica in particolare l’involucro `question/config`, la
configurazione referenziata e il limite `top_k`. `knowledge_graph_id` è una
proprietà della configurazione, non un campo obbligatorio nel suo schema;
la compatibilità con una risorsa esistente resta controllata durante l’uso.

Gli schemi completi occupano più spazio delle preview precedenti. È un costo
di contesto necessario per mantenere il contratto utilizzabile. L’eventuale
compattazione futura deve preservare struttura e riferimenti; tagliare una
stringa JSON non è una compattazione valida di uno schema.

## Messaggi ordinati e limitati al round corrente

Prima, il riduttore ordinava i messaggi per hash. La selezione degli ultimi
12 elementi poteva quindi escludere i messaggi più recenti e includere quelli
di round precedenti.

La pubblicazione conserva ora la sequenza assegnata da SQLite e la fase del
mittente. Il riduttore ordina per round, sequenza e ID. La inbox seleziona
soltanto messaggi diretti al ruolo, del round corrente e del medesimo profilo
documentale; poi conserva gli ultimi 12 in ordine di pubblicazione.

I checkpoint precedenti possono non avere la sequenza: rimane un ordinamento
di ripiego deterministico, senza inventare una cronologia non registrata.
Non è stato necessario migrare lo schema del database: la sequenza era già
presente nella tabella eventi.

La prova mescola messaggi ricevuti da rami differenti, ID in ordine opposto
alla pubblicazione e un vecchio messaggio con sequenza elevata. La inbox deve
contenere i dodici messaggi più recenti del round attuale, nell’ordine corretto.

## Destinatari attivati durante la discussione e consegna osservabile

Prima, un messaggio a uno specialista escluso dal piano non ne provocava
l’attivazione. Nelle run archiviate questo accadeva, per esempio, a `context`.

Durante un passaggio di discussione ancora disponibile, Python aggiunge al
piano gli esperti destinatari dei messaggi del round e del profilo correnti.
Il ruolo riceve un incarico esplicito di risposta ai messaggi nel proprio
dominio. Restano invariati i limiti di discussione, round, chiamate e token.
Con discussione disabilitata non vengono aggiunte chiamate per questo scopo.

Se la richiesta riapre documenti, vengono preservate le dipendenze verso
chunking. Se riguarda chunking, vengono inclusi entrambi gli specialisti RAG
e contesto. La sequenza documenti prima del chunking resta applicata dal grafo.

Dopo una risposta del provider, o il recupero di un’operazione completata già
persistita, il runtime registra `agent_messages_delivered`, con ruolo, fase,
tentativo e ID dei messaggi inclusi nel pacchetto. L’interfaccia mostra la voce
«Messaggi consegnati al modello». Un replay può produrre nuovamente l’evento:
per contare messaggi distinti bisogna deduplicare gli ID, non sommare le righe.

La prova rimuove `context` dal piano iniziale, fa pubblicare due domande dagli
specialisti RAG e controlla l’attivazione e la inbox di `context`. È parametrica
su zero, una e due discussioni: le attivazioni del destinatario devono rispettare
esattamente quel limite. Gli ID negli eventi di consegna devono corrispondere
a quelli presenti nella richiesta.

**Consegna non significa risoluzione.** Non è stato aggiunto un campo
`in_reply_to`, un giudice delle risposte ai messaggi o un ciclo illimitato di
conversazione. Le richieste tardive del supervisore, i destinatari fuori dai
dieci esperti e i messaggi oltre i limiti disponibili non ottengono una nuova
attivazione garantita. Il limite della inbox rimane dodici messaggi.

## Verificatore senza giudizi diretti degli altri revisori

Prima, nei round successivi, `revision_feedback` del verificatore conteneva
il giudizio del critico corrente e quello precedente del verificatore stesso.
Il secondo giudizio poteva quindi essere condizionato da verdetti già espressi.

Il suo pacchetto di revisione conserva validazione e misure dev, ma esclude
le chiavi `critic` e `verifier`. Bundle, requisiti, parametri e controlli
strutturali rimangono disponibili. Gli esperti incaricati delle correzioni
continuano invece a ricevere il feedback necessario per correggere il progetto.

La regressione forza una revisione, controlla gli input del verificatore nel
secondo round e verifica che gli esperti ricevano ancora il problema da correggere.

Questa modifica elimina il passaggio **diretto** dei verdetti. Non rende cieca
l’intera catena: il candidato e i report possono essere stati modificati in base
alle critiche precedenti. Non dimostra nemmeno maggiore affidabilità semantica.

## Divieto effettivo di tool nell’ultimo turno

Prima, il quarto turno riceveva elenco tool vuoto e istruzione di concludere,
ma il ramo di esecuzione continuava a controllare l’allowlist iniziale.
Un modello che ignorava l’istruzione poteva eseguire un quarto tool, senza
avere un turno successivo per usarne il risultato.

Ora il backend rifiuta la richiesta tool dell’ultimo turno prima dell’esecuzione.
L’errore viene registrato e il limite di quattro turni resta invariato.
Un modello che continua a richiedere tool termina con errore di protocollo:
non viene trasformato in una risposta finale inventata.

La prova usa un modello simulato che richiede sempre `memory_policies`.
Devono essere eseguiti soltanto tre tool, seguito da un rifiuto esplicito
nell’ultimo turno. Non sono coinvolti modelli remoti.

## Verifiche eseguite

Prima delle correzioni, cinque regressioni mirate fallivano sui cinque
meccanismi identificati: **5 falliti, 29 esclusi dal filtro, 2,24 secondi**.
Questo riproduce il difetto, senza attribuirne gli effetti alla qualità del modello.

Dopo le correzioni sono passati prima 53 test pertinenti. Sono poi stati
aggiunti i casi limite della discussione a zero e due turni. Verifica finale:

- **419 test superati, uno escluso perché specifico di Windows, 29,22 secondi.**
- **Ruff superato** su sorgenti, script e test.
- **Build TypeScript/Vite superata.** Rimangono gli avvisi già noti sulla direttiva
  React Flow e sulla dimensione del bundle.
- Sette casi di regressione aggiunti: cinque test, uno dei quali su tre valori.
- Nessuna nuova richiesta OpenRouter, nessun benchmark pagato, nessuna domanda
  holdout usata per correggere o selezionare un progetto.

I test del protocollo usano il modello simulato confinato nella suite. Dimostrano
comportamenti del codice e dei pacchetti, non miglioramenti delle proposte reali.

Comandi dalla radice del progetto:

```sh
.venv/bin/python -m pytest -q tests/test_advisor.py tests/test_advisor_error_analysis.py --basetemp=/tmp/ai-studio-protocol-focused-module
.venv/bin/python -m pytest -q --basetemp=/tmp/ai-studio-protocol-suite
.venv/bin/ruff check src scripts tests
export PATH="$PWD/.tools/node-v24.11.0-darwin-arm64/bin:$PATH"
npm --prefix frontend run build
```

Usare `python -m pytest`: un tentativo con il solo eseguibile `pytest` non
riusciva a importare il package locale `scripts`. Anche il primo tentativo di
build senza Node nel `PATH` falliva prima della compilazione. I comandi sopra
sono quelli corretti usati per le verifiche riuscite. Non è stato necessario
cambiare lockfile o installare nuove dipendenze.

## Attivazione sul Mac, 9 novembre

Alla ripresa non era presente un listener sulla porta 8000. Il controllo in
sola lettura del repository locale del consulente trovava un solo job annullato,
nessun lavoro in corso. Avvio sullo stesso workspace:

```sh
RAG_WORKSPACE=.cache/macos-advisor-audit bash scripts/start-ui.sh --port 8000
```

PID osservato all’avvio: `48328`. Pagina locale HTTP 200, titolo
«AI Studio — Workspace Flowgraph». Il bundle servito contiene la nuova etichetta
della consegna. Il comando non avvia consulenze o richieste ai modelli.
Un primo tentativo con `--host` è stato rifiutato dal parser: il comando `serve`
espone `--port` e vincola già il server all’indirizzo locale.

Il blocco della revisione automatica per limite d’uso, incontrato nella sessione
precedente durante il controllo del processo, non impedisce più l’avvio.
La lettura HTTP locale ha richiesto l’accesso di rete dell’esecuzione ed è stata
poi verificata con successo. Non è una nuova QA browser né una run del consulente.

## Cosa rimane aperto

- Risposta e risoluzione strutturata dei messaggi, soprattutto quelli tardivi
  del supervisore. Il contatore di consegna da solo non chiude una richiesta.
- Controllo generale di allineamento degli hash dei report nelle revisioni
  selettive; le dipendenze di un destinatario riattivato non sostituiscono questo controllo.
- Riduzione del profilo completo nel percorso teorico sui corpus grandi.
- Affidabilità semantica del critico, controllo delle assunzioni e distinzione
  fra capacità mancanti e prove ancora da eseguire.
- Compilatore del progetto teorico, confronto di candidati BM25/GraphRAG validi
  e misura dell’utilità del loop agente/revisore rispetto a percorsi più semplici.

L’audit dell’8 novembre resta uno snapshot precedente alle correzioni. Conteggi,
payload e giudizi storici non sono stati riscritti come se descrivessero una
nuova esecuzione. Un nuovo benchmark richiederà stima e budget esplicito.

## Snapshot successivo alle correzioni

È disponibile uno [snapshot tecnico separato](rapporti/interazioni-agenti-2026-11-09-post-correzioni/README.md)
con prompt, contratti completi, proiezioni e hash dei sorgenti dopo le modifiche.
Gli esempi di run inclusi sono sempre gli archivi precedenti, non nuove prove.
L’estrattore ora registra la data scelta e rifiuta di sovrascrivere uno snapshot
esistente; questo protegge l’audit originale. Generazione eseguita con:

```sh
.venv/bin/python -m scripts.report_advisor_interactions --snapshot-date 2026-11-09 --output documentazione/rapporti/interazioni-agenti-2026-11-09-post-correzioni
```

Controllati gli hash del nuovo snapshot, gli schemi completi dei tool, le date
e i collegamenti aggiunti. Verificato anche il rifiuto di sovrascrivere la
cartella dell’audit precedente. Sono verifiche documentali; la suite del
prodotto già superata resta valida perché il suo codice non è cambiato.

## Successiva rivalutazione reale

Dopo il blocco offline è stata autorizzata ed eseguita una
[campagna dev separata](valutazioni/rivalutazione-protocollo-2026-11-09/README.md),
con massimo 0,30 USD. 58 tentativi API, 57 completati, un HTTP 429; subtotale
noto 0,020839782 USD e costo totale sconosciuto per una richiesta senza costo.
Il limite prudenziale di due milioni di token stimati ha fermato la memoria.
Nessuna correzione al prodotto durante la raccolta e nessun holdout.

La prova osserva i contratti completi nei payload e il verificatore senza
verdetti diretti, ma non chiude la qualità semantica: alternativa con embedding
locali approvata, critico con obiezioni non conformi allo schema, candidato
GraphRAG senza selezione KG e nuova porta Context/Evidence[] incompatibile.
Due output sono conservati e riprodotti in replay offline. Nessuna proposta
costruita per valutare le risposte; calcolo e astensione restano non misurati.

Il report principale è aggiornato al codice corrente e ai nuovi risultati;
lo [snapshot originale](rapporti/interazioni-agenti-2026-11-08-storico/report.md)
conserva l’audit precedente. La nuova priorità deterministica è allineare
validità strutturale, selezione delle risorse ed eseguibilità prima delle revisioni.
