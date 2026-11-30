# Correzioni del flusso di revisione — 10 novembre 2026

Intervento successivo agli [errori osservati nella run reale](valutazioni/consulente-specialisti-2026-11-10/attempt-5/RIPRESE.md). Il modello non è stato cambiato. Nessuna nuova chiamata OpenRouter è stata effettuata per questo intervento.

## Correzioni con checkpoint per ogni specialista

Il nodo `repair_design` ora prepara soltanto il piano di riparazione: salva il nuovo round, la revisione precedente, l'impronta del progetto e la coda dei responsabili. Il nuovo nodo `repair_specialist` esegue un ruolo per volta e pubblica subito il risultato nello stato LangGraph. Un passaggio successivo sceglie il prossimo ruolo oppure torna al progettista.

Se un ruolo fallisce, i report dei ruoli conclusi, la coda residua e lo storico della revisione rimangono nel checkpoint. Una ripresa torna al ruolo non concluso. Restano le protezioni esistenti per operazioni remote dall'esito incerto: la ripresa non le ripete silenziosamente.

L'ordine rispetta le dipendenze: un problema di Documenti riapre Chunking; un cambiamento del chunking riapre gli specialisti RAG e Contesto. Il ciclo usa la fase `design_repair`; `finished` compare solo quando il percorso di revisione è terminato o il limite di round è raggiunto. Non indica più conclusione mentre gli specialisti stanno ancora lavorando.

## Riattivazione per un problema o per dipendenza

Lo specialista riceve `previous_domain_report`, i propri problemi assegnati e `activation_reason`. Una riattivazione per dipendenza non significa che il suo report fosse sbagliato: deve controllare se la decisione precedente resta valida dopo i cambiamenti a monte e può confermarla. Il prompt elenca i candidati che appartengono al ruolo e vieta di copiare lo stato `proposed` da un altro dominio. `proposed` richiede ancora candidati del proprio dominio; `not_needed` e `blocked` richiedono motivazione.

Questo affronta il contesto insufficiente ricevuto da GraphRAG nella run precedente. Non dimostra che il modello reale rispetterà sempre il nuovo incarico: la verifica corrente riguarda il flusso e il contratto.

## Critiche confrontabili con il codice

Il critico riceve `verified_facts`, estratto deterministicamente dal progetto e dal catalogo dei nodi: dipendenze, input/output e parametri realmente configurabili. Questi dati sono fatti del progetto, non nuovi requisiti utente.

Ogni nuovo problema deve dichiarare `claim.kind`:

- `missing_dependency`: identifica la dipendenza che si ritiene mancante. Il backend rifiuta un problema che chiede un collegamento già presente, un componente inesistente o una dipendenza verso sé stesso.
- `parameter_change`: identifica tipo di nodo e parametro da modificare. Il backend rifiuta modifiche a parametri assenti dal contratto. Per esempio `generate.require_sources` non è un parametro configurabile del nodo attuale, mentre `generate.max_output_tokens` lo è.
- `semantic`: identifica un giudizio non verificabile con questi controlli meccanici, come adeguatezza di una policy o rappresentatività dei documenti.

Il rifiuto torna al critico prima che un problema contraddetto dal codice venga inoltrato agli specialisti. Gli schemi persistiti storici continuano a poter essere letti: la dichiarazione esplicita è richiesta dal runtime per i nuovi output. I riferimenti possono citare anche `verified_facts`.

Il controllo non interpreta infallibilmente il linguaggio naturale e non dimostra la correttezza dei giudizi semantici. Se il modello classifica erroneamente un'affermazione strutturale come semantica, questa protezione non basta a riconoscerla. La correttezza della classificazione e l'utilità delle critiche dovranno essere misurate su controlli positivi e negativi, senza usare l'holdout per scegliere il progetto.

## Ogni domanda ricevuta deve avere un esito

Nella modalità `design`, una risposta specialistica viene rifiutata se ignora una domanda nella propria inbox. Per ciascuna domanda serve un messaggio `kind=answer` con `reply_to` corretto e testo esplicito. Il nuovo `answer_status` distingue:

- `answered`: risposta fornita;
- `blocked`: mancano dati o capacità, con motivazione;
- `declined`: lo specialista non assume la decisione, con motivazione.

Domande bloccate o rifiutate rimangono fra le irrisolte e sono visibili a progettista e critico. Non vengono dichiarate risolte solo perché un agente ha risposto qualcosa. L'inbox limita a sei le domande di una singola chiamata, coerentemente con il massimo di sei messaggi del report; le domande non incluse rimangono pendenti, senza essere marcate consegnate. Le risposte storiche senza `answer_status` mantengono il significato di risposta fornita.

## Prove e limiti

Le prove offline verificano: rifiuto di una falsa critica sulla dipendenza prima della riattivazione degli specialisti; rifiuto di un parametro inesistente e accettazione di uno reale; domanda omessa rifiutata e blocco esplicito conservato come irrisolto; interruzione programmata durante una riparazione e ripresa dal solo ruolo fallito, senza rieseguire Documenti; conservazione di round, storico e report già conclusi; trasmissione del precedente report GraphRAG e del motivo di riattivazione.

La prova di ripresa usa un'interruzione programmata e un retry esplicito per un modello simulato. Non costituisce una prova di ripetizione sicura di una chiamata remota il cui esito fosse sconosciuto.

Comandi:

```sh
.venv/bin/ruff check src tests scripts
.venv/bin/python -m pytest -q -o addopts='--basetemp=.cache/pytest-flow-durable-repairs-full'
```

Esiti sul Mac: **Ruff superato**, **462 test superati e uno saltato** in 37,26 secondi. Gli stub sono confinati alle prove offline; non sono risultati di qualità del counselor reale.

Il passaggio automatico dall'intento “crea un RAG” a progetto, compilazione e bozza è un intervento distinto: queste modifiche correggono la revisione e la collaborazione all'interno del flusso attuale. I risultati della precedente run reale restano negativi e invariati; non vengono rivalutati come positivi in base ai test offline.
