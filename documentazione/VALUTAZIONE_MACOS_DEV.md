# Consulente e RAG: campagna dev sul Mac

8 novembre 2026. Prove reali via OpenRouter, modello `qwen/qwen3.7-flash`,
reasoning disabilitato. Budget autorizzato dall'utente: massimo 1 USD condiviso
fra tentativi e scenari. Nessun quesito test/holdout eseguito o impiegato nella
progettazione/selezione. I risultati storici del PC restano separati.

## Protocollo e baseline

Il [protocollo congelato](valutazioni/macos-dev-v3/protocol.json) precede le
chiamate: SHA-256 `4904f479feba7038f9e9c29ef1195464ba396cb70d8e27fefcb25f6f31f60ea0`.
Una sola replica, campione esplorativo; il giudice usa la stessa famiglia del
modello che risponde. Non è una classifica ufficiale né una prova di generalizzazione.

Sono distinti quattro livelli:

1. **Validità strutturale**: parametri, porte, tipi e binding delle risorse.
2. **Costruzione**: preparazione, salvataggio/rilettura e prova funzionale.
3. **Retrieval**: frazione delle evidenze annotate ritrovate nei primi cinque
   risultati e nel contesto realmente inviabile dopo espansione e budget.
4. **Risposte**: errori sul totale dei tentativi, citazioni, astensione,
   controllo lessicale e giudizio LLM. Un giudizio favorevole degli esperti
   del consulente non sostituisce questi controlli.

La baseline Novera di controllo è il grafo fisso
`query → retrieve BM25 → context → generate`, con riferimento all'indice,
top-k 5 e contesto 1.800 token. Il controllo BM25 ampliato usa top-k 10 e 2.400
token. Il controllo GraphRAG usa un template validato, grafo locale da
co-occorrenze, sintesi estrattive e fusione con BM25, top-k 10: nessuna estrazione
semantica LLM del grafo. È un controllo costruito dal ricercatore, distinto dalla
proposta del consulente. La query di controllo è eseguita senza generazione.

Lo scenario progettuale **improve** parte invece intenzionalmente da una
baseline debole top-k 1/contesto 128: il suo punteggio non va confrontato
direttamente con il controllo top-k 5/1.800. Questo scenario misura la capacità
di riparare una configurazione carente, non la superiorità sul BM25 ben configurato.

## Novera: perché il recupero semplice non basta a distinguere i sistemi

16 Markdown sintetici, 24 chunk E5 256/32. Il dataset importato per questa
campagna contiene solo 32 dev: 30 rispondibili e due senza risposta.

| Controllo reale senza generazione | Evidence Recall@5 | Copertura nel contesto | Tempo medio locale |
| --- | ---: | ---: | ---: |
| BM25 baseline | 1,000 | 1,000 | 11,1 ms |
| BM25 ampliato | 1,000 | 1,000 | 20,0 ms |
| GraphRAG valido da co-occorrenze | 1,000 | 1,000 | 30,0 ms |

Medie su 30 domande rispondibili; tempi sui 32 tentativi. Le due domande senza
risposta non hanno un gold di retrieval e non misurano astensione in questa
prova senza generazione. La copertura è già al massimo: non emerge un vantaggio
qualitativo GraphRAG. Differenze minime di ranking o tempi di una singola
esecuzione non dimostrano superiorità.

### Tre scenari del consulente

**Crea pipeline semplice: fallito.** Quattro proposte non valide. Il nodo con
ID `generate` viene dichiarato di tipo `agent`, conservando l'arco
`context.context → generate.context`; `agent` riceve evidenze e non possiede
quell'ingresso. Il validatore rifiuta correttamente il grafo, ma il feedback
generico «Porta sconosciuta» non permette al modello di correggere il medesimo
errore in quattro tentativi. [Proposte originali](valutazioni/macos-dev-v3/novera/create/model-proposals.json).

**Migliora con GraphRAG: incompleto.** La proposta è strutturalmente valida,
ma dichiara come `capability_gap` l'assenza del confronto sperimentale. I candidati
con gap sono esclusi dal benchmark: il candidato resta quindi privo proprio
della misura che gli viene richiesta. Il solo confronto eseguito misura la
baseline debole, copertura 0,125. Restano una risorsa da preparare e obiezioni del
critico che classificano erroneamente GraphRAG locale/Agent Graph come azione
operativa esterna. Non esiste un vincitore BM25/GraphRAG prodotto dal consulente.

**Memoria: progetto approvato, costruzione fallita.** Il limite del test era
10 richieste per query, contro un massimo pianificato di 12. Nessuna bozza
costruita/riletta con successo. Lo script conserva esplicitamente lo scope
`unbuilt_candidate_only_after_failed_functional_probe`: le misure seguenti
eseguono il candidato in memoria, non un progetto salvato validato.

- Sei dev con generazione: baseline 5/6 tentativi riusciti/corretti; candidato
  6/6, compresa una singola astensione. La baseline rifiuta il JSON/citazioni
  della domanda sul prezzo non documentato. Il voto medio sui soli cinque
  successi baseline era 1,0: sul totale è 5/6.
- Quattro turni contestuali in due sessioni separate: 4/4 riusciti.
- Tempo medio dei sei tentativi: baseline 1,22 s, candidato 4,48 s. Nessun
  confronto controllato con ReAct o rewrite+retrieval: utilità del loop non provata.
- Calcolo fallito: il tool riceve `173 + 289` e restituisce `462`; il worker
  risponde `462`, senza citazioni e senza `answer_kind`. Il runtime rifiuta
  quella finale, pur con politica `corpus_or_calculator`. L'audit conserva ora
  risposta pubblica e tool anche sul fallimento.

[Risultato memoria completo](valutazioni/macos-dev-v3/novera/memory/campaign-result.json).
Run calcolo `7ba0608a06a6421a97aa3658286e694d`, trace Langfuse
`d461475895e1ed110bbb97fddcaedf48`. Nel browser locale è stato verificato il
dettaglio con errore, albero dei nodi, due generazioni OpenRouter e strumento.

## MultiHop-RAG: corpus più difficile

Fonte originale [MultiHop-RAG](https://github.com/yixuantt/MultiHop-RAG/), copia
[Hugging Face fissata](https://huggingface.co/datasets/yixuantt/MultiHopRAG/tree/71ac0d0bd1f951d2d6b70311f7d2ae404e1ffa82),
licenza ODC-BY-1.0. 609 articoli, 2.556 domande originali: 816 inference,
856 comparison, 301 null e 583 temporal. Sono articoli testuali con metadati,
non una prova di parsing PDF, grafici o OCR.

L'adattatore mantiene tutti i 609 articoli come distrattori: 7.382 chunk E5
256/32. Partizione deterministica dall'hash della domanda prima di osservare
punteggi, sei dev per categoria: 24 quesiti, 18 rispondibili e sei null.
Holdout separato registrato solo tramite hash, mai interrogato. Una citazione
ambigua esclusa durante la validazione, prima delle misure; nessun offset inventato.
Manifesto con hash, esclusione e ID: [manifest.json](valutazioni/macos-dev-v3/multihop/manifest.json).
È uno split locale su corpus condiviso, non lo split di una leaderboard.

| Controllo su 24 dev | Recall@5 su 18 rispondibili | Copertura nel contesto | Tempo medio locale |
| --- | ---: | ---: | ---: |
| BM25 top-k 5, contesto 2.400 | 0,3935 | 0,3935 | 646 ms |
| BM25 top-k 10, contesto 2.400 | 0,3935 | 0,4954 | 626 ms |

Recall@5 mantiene lo stesso cutoff; il contesto della seconda configurazione
può includere dieci risultati. Il miglioramento di copertura può quindi
dipendere dall'allargamento, non da un ranking migliore. MRR/nDCG nei JSON
dipendono dall'insieme recuperato: non confrontarli come cutoff costante.
Tempi di una sola replica; nessuna conclusione di velocità. Le sei null non
sono valutate come risposte in queste esecuzioni retrieval-only.

Il consulente confronta due grafi validi su otto dev rispondibili interni:
BM25 standard 0,53125, multi-query BM25 0,51042, baseline 0,53125. Questi sono
quesiti di progettazione, non una validazione indipendente sui restanti dev.
Non emerge vantaggio multi-query. Il verificatore approva; il critico blocca
il completamento richiedendo pesi sui campi/filtri data non presenti nei
contratti e trattando multi-query come azione esterna vietata, benché ammessa
esplicitamente dal protocollo. Nessuna costruzione finale o valutazione delle
risposte MultiHop eseguita. Nessun confronto GraphRAG MultiHop ancora svolto.

## Costo, log e tentativi precedenti

[Riepilogo](valutazioni/macos-dev-v3/summary.json),
[registro richieste](valutazioni/macos-dev-v3/provider-calls.json),
prompt/input e output pubblici in `provider-payloads/`; nessuna chiave o reasoning.

- 139 nuove chiamate completate con la nuova chiave, più quattro precedenti
  tentativi HTTP 401 ripresi nello stesso registro: 143 righe cumulative.
- Subtotale dei costi riportati: **0,03406806 USD**. Quattro costi sconosciuti;
  totale mantenuto `null`, senza convertire errori o assenze in costo zero.
- 3.561.818 token stimati riservati cumulativi, entro il limite di sei milioni;
  il contatore è una riserva conservativa UTF-8, non token fatturati reali.
  Limite 300 richieste e 1 USD; nessuna nuova campagna avviata dopo le correzioni.
- `macos-dev-v1`: preflight fermato per `mode=hybrid` non valido nel controllo
  GraphRAG; zero chiamate. Corretto in `mode=graph`, `search_mode=hybrid`.
- `macos-dev-v2`: vecchia chiave rifiutata. Il riepilogo originario indicava
  zero sommando assenze: quel totale non è attestato. Il riepilogo v3 conserva
  i quattro costi sconosciuti correttamente. Artefatti precedenti conservati.

La nuova chiave è stata prima verificata con `GET /api/v1/key` HTTP 200, senza
inferenza; la campagna ha poi verificato le chiamate effettive. È salvata
nell'account locale, non recuperata dal PC.

## Correzioni circoscritte e prova locale

- Schemi completi dei nodi pertinenti e template validati forniti direttamente
  all'assemblatore. Dopo i log: aggiunti anche `agent`, `context`, `generate` e
  regola esplicita per collegare le evidenze a `agent.evidence`.
- Errori strutturali indicano arco, tipi e porte consentite; regressione
  riproduce lo scambio `generate`/`agent` visto nelle quattro proposte.
- Profilo distingue capacità locali, tool esterni e misure ancora mancanti;
  pesi BM25/filtri data non esistenti non diventano requisiti inventati.
  Sono correzioni al contesto fornito ai ruoli, non garanzie sul loro comportamento.
- Politica opt-in `corpus_or_calculator`, selezionabile nell'inspector.
  La sola risposta numerica deve coincidere esattamente con l'ultima chiamata
  calcolatrice conclusa. Ora è accettata anche senza il flag `answer_kind`.
  Numeri diversi, testo fattuale aggiunto o politica predefinita `corpus`
  conservano l'obbligo di fonti. Nessuna esenzione aritmetica per Self-RAG.
- Audit del loop conservato anche se il worker fallisce; risposte pubbliche,
  risultato del tool ed errore restano visibili, reasoning escluso.
- Budget per query nel solo harness portato a 20; il limite economico globale
  resta invariato. La prova di costruzione deve essere ripetuta per attestare il fix.
- Etichetta UI cambiata in «Chiave OpenRouter salvata»: la presenza della chiave
  non certifica da sola autenticazione o disponibilità del modello.

I test con provider simulato verificano contratti e regressioni; non sono
nuovi punteggi di qualità. Il replay locale dell'audit del calcolo verifica
solo la decisione del validatore, senza una nuova risposta del modello.
Le ultime modifiche a porte, profilo, calcolo e budget **non sono state
rivalutate in una nuova campagna LLM**.

Verifica dello stato finale: `.venv/bin/python -m pytest -q`, **378 superati e
uno escluso Windows, 31,21 s**; `.venv/bin/ruff check src tests scripts`,
sintassi dei quattro script shell e `bash scripts/build-ui.sh` superati.
Restano gli avvisi Vite su bundle e React Flow. Replay locale del worker reale
del calcolo: finale `462` accettata dal nuovo validatore, zero nuove richieste.
Log completi e comandi nel [registro Mac](SETUP_MACOS.md).

## Prossimo passo

1. Far compilare all'assemblatore una scelta vincolata di template e parametri,
   riducendo la generazione libera di archi; conservare il rifiuto dei grafi invalidi.
2. Distinguere deterministicamente risorsa assente, capacità non implementata
   e misura non ancora eseguita; ottenere BM25 e GraphRAG entrambi costruiti
   e misurati sui dev prima della selezione.
3. Ripetere i soli casi dev falliti dopo il riavvio; a seguire confronto con
   ReAct/rewrite+retrieval, prima di giustificare il costo del loop/revisori.

Non avviare contemporaneamente PDF, nuovi modelli e nuove architetture.
Il budget residuo autorizzato non è una richiesta di spenderlo automaticamente.
Metodo Caveman applicato a indagine, patch e verifica; nessun runtime/CLI
Caveman disponibile in questa sessione, nessun risparmio attribuito al plugin.

## Limite operativo finale

Langfuse locale è attivo e ha ricevuto le trace della campagna. Il riavvio del
server AI Studio sulla porta 8000 e il pinning delle immagini Docker tramite
digest non sono stati eseguiti: la revisione automatica dell'approvazione si
è interrotta per limite di utilizzo Codex. Il comando è stato rifiutato prima
di partire. Il processo UI precedente rimane attivo; non attestare che abbia
caricato l'ultima strumentazione. I file e la build aggiornata sono pronti.


Aggiornamento operativo successivo dell'8 novembre: il limite temporaneo della
revisione automatica è rientrato e il server AI Studio sulla porta 8000 è stato
avviato con le modifiche. Aggiunto successivamente il percorso di
[progetto teorico separato dal Flowgraph](PROGETTO_TEORICO_FLOWGRAPH.md), senza
nuove chiamate LLM; i risultati della campagna sopra rimangono invariati.
