# Errori del counselor: primo blocco eseguito

8 novembre 2026. Eseguiti il registro offline, le regressioni, la preparazione
dei controlli teorici e **un solo pilota reale**, dopo autorizzazione esplicita
di massimo 0,03 USD. Il compilatore dal progetto teorico al Flowgraph non è
stato implementato in questo blocco.

## Registro delle run precedenti

[Registro leggibile](valutazioni/analisi-errori-dev-v1/README.md),
[dati con riferimenti e impronte](valutazioni/analisi-errori-dev-v1/register.json),
[13 fixture storiche riproducibili](valutazioni/analisi-errori-dev-v1/replay-fixtures.json).

143 richieste archiviate censite: 82 risposte del consulente completate,
quattro vecchi errori di autenticazione e 57 chiamate applicative/giudici.
Tutti gli eventi di chiamata del consulente sono associati senza ambiguità;
i replay da cache non vengono contati come nuove richieste al provider.

| Ruolo | Risposte completate | Output/tool rifiutati | Seguiti da conclusione valida della fase | Non recuperati |
| --- | ---: | ---: | ---: | ---: |
| Assemblatore | 12 | 8 | 4 | 4 |
| Chunking | 6 | 1 | 1 | 0 |
| GraphRAG | 11 | 2 | 2 | 0 |
| Prompt | 8 | 2 | 2 | 0 |

Il denominatore è quello del singolo ruolo, su queste run. “Recuperato” significa
che il ruolo ha infine restituito un risultato formalmente valido nella stessa
fase: non prova che ogni tool inizialmente rifiutato sia stato poi eseguito o
che il contenuto sia corretto. Critico e verificatore non hanno errori di schema
qui; le loro affermazioni richiedono un controllo distinto.

Le 13 fixture riproducono otto errori dell'assemblatore, quattro errori di
report/argomenti e un JSON non valido. I replay applicano i validatori correnti;
non preparano risorse, non eseguono tool e non invocano modelli.

Quattro constatazioni sui report, con riferimenti verificati alle fonti:

- Il critico tratta GraphRAG locale come operazione esterna vietata e richiede
  un router non necessario al template.
- Il critico richiede pesi BM25 non previsti dal brief o dai parametri disponibili.
- Il verificatore cita un boosting assente. Questo rende infondata quella
  motivazione; non dimostra da solo che approvare il candidato BM25 fosse errato.
- L'assemblatore inserisce la mancanza di benchmark nei `capability_gaps`, che
  fanno escludere il candidato dal confronto. Rimane anche una risorsa da
  preparare: gli impedimenti non vanno confusi.

I quattro audit non sono una percentuale aggregata di giudizi errati.
Il registro mantiene separati costo storico noto 0,03406806 USD e quattro
costi sconosciuti. Non li trasforma in un totale certo.

## Controlli teorici preparati

[Dataset dei controlli](../data/advisor-design-controls-v1/README.md): sei brief
dev, ciascuno con un progetto compatibile e una variante con difetto deliberato.
Tutti e dodici rispettano lo schema JSON. Il difetto riguarda requisiti,
politiche o affermazioni, non la sintassi.

Il valutatore separa approvazioni errate, rifiuti errati, informazioni
insufficienti e revisioni non valide. Verifica anche l'impronta del progetto,
per impedire di attribuire un giudizio alla versione sbagliata.

**Le dodici revisioni non sono state raccolte.** Il file
[design-reviews-pending.json](valutazioni/analisi-errori-dev-v1/design-reviews-pending.json)
riporta zero revisioni fornite, dodici pending e punteggio `null`.
I test del valutatore usano risposte simulate e non sono punteggi del counselor.
Le aspettative dei controlli sono scritte esplicitamente, senza validazione
umana indipendente; non costituiscono un gold standard universale di architettura.

## Pilota reale: costruzione dello schema riuscita, contenuto da rivedere

Brief: risposte documentali senza memoria, con fonti, modelli solo OpenRouter
e nessun tool operativo esterno. Solo corpus sintetico Novera, nessun golden
dataset nel contesto dei ruoli e nessuna domanda holdout.

- [Protocollo originale congelato](valutazioni/analisi-errori-dev-v1/pilot-protocol.json):
  `5e921868805aab4a048b5cad73c7cc5d4785c8ea776912d5cdd831079f13d388`.
- Modello `qwen/qwen3.7-flash`, reasoning disabilitato.
- Tre chiamate completate senza riparazioni; costo totale riportato
  **0,00131814 USD**, nessun costo sconosciuto in questo pilota.
- Circa 45 secondi per la consulenza, non latenza di una risposta RAG.
- JSON del progetto valido; revisione versione 2 con 15 riferimenti risolvibili.
- Il revisore restituisce `coherent`, sei pass e nessuna issue.
- Nessun Flowgraph costruito o eseguito, nessuna misura di retrieval/risposte.

[Risultato e log](valutazioni/analisi-errori-dev-v1/pilot-result.json),
[ledger delle tre chiamate](valutazioni/analisi-errori-dev-v1/pilot-provider-calls.json),
[riepilogo costi](valutazioni/analisi-errori-dev-v1/pilot-summary.json),
[valutazione tecnica successiva](valutazioni/analisi-errori-dev-v1/pilot-assessment.json).

La verifica tecnica successiva dell'assistente richiede **revisione**, per
questi problemi concreti:

1. **Analista:** trasforma i tipi di nodo del Flowgraph osservato in requisito
   obbligatorio. Il brief non richiedeva quei nomi. Il contesto gli passava
   `project.node_types`: fonte individuata della contaminazione della fase teorica.
2. **Analista:** richiede inferenza locale, pur imponendo OpenRouter e usando
   un modello remoto nel progetto. Calcolo/orchestrazione locali e inferenza
   del modello non sono la stessa operazione.
3. **Progettista:** propone embedding calcolati localmente come alternativa,
   senza dichiararne l'incompatibilità con il vincolo sui modelli. La proposta
   principale rimane BM25: l'errore è nell'alternativa.
4. **Progettista:** chiama “Precisione delle citazioni (precision@k)” una metrica
   che nel prodotto misura il recupero dei chunk. Validità dei riferimenti e
   supporto delle affermazioni sono controlli diversi.
5. **Critico:** approva senza segnalare queste contraddizioni, pur citando campi
   esistenti. Il controllo dei riferimenti funziona; non certifica il contenuto.

Anche preparazione dei documenti e riuso/ricostruzione dell'indice meritano
chiarimento. La soglia del 90% proposta è un obiettivo futuro, non un risultato
ottenuto. La parola “test” nel testo non prova accesso all'holdout: nessuna sua
domanda era fornita. Questa è una verifica tecnica di un singolo progetto,
non una misura generale di correttezza del revisore o un'annotazione umana.

## Correzioni implementate e limiti

- Motivo di fine risposta e limite output conservati anche su risposta
  incompleta. Non vengono registrati campi arbitrari dell'upstream o reasoning.
- Eventi di ruolo con tentativo, impronta del contratto, modello/provider,
  consumo e costo disponibile. Errori di trasporto distinti dal rifiuto del JSON;
  nessun retry automatico aggiunto.
- `DesignReview` versione 2: ogni criterio deve citare campi realmente esistenti.
  Indici fuori intervallo e parametri inventati vengono rifiutati; una richiesta
  di revisione deve indicare un problema, informazioni insufficienti un criterio ignoto.
- Rimosso `project.node_types` dall'ingresso teorico dell'analista. La ripresa
  dopo un chiarimento preserva richiesta, vincoli e separazione dal Flowgraph.
- Regole metodologiche condivise fra analista, progettista e revisore: origine
  dei requisiti, OpenRouter anche per i modelli delle alternative, distinzione
  delle metriche. Sono correzioni del contesto, non prove di un nuovo comportamento.
- L'adattatore di valutazione riconosce ora `PipelineDesign` e rispetta il
  limite 6144 previsto dal runtime. Nel pilota aveva usato 2500 per il
  progettista: tutte le chiamate sono comunque terminate con `stop`, senza
  evidenza di troncamento. Il pilota originale resta immutato.
- I protocolli futuri registrano più impronte dei sorgenti, inclusi workflow,
  regole, trasporto e adattatore. Il protocollo già eseguito non è riscritto;
  prompt/input effettivi e output sono conservati nei suoi artefatti.

La versione 2 riguarda le nuove revisioni; i report precedenti rimangono leggibili
come dati archiviati, senza migrazione o riscrittura. I riferimenti a goal e
profilo si risolvono nel contesto completo del lavoro esportato.

**Le correzioni successive al pilota sono verificate localmente, non con una
seconda proposta LLM.** E06, il compilatore e il confronto delle architetture
restano aperti. I dodici controlli semantici attendono ancora le revisioni reali.

## Verifica e riproduzione

Suite finale isolata: **412 superati, uno escluso Windows, 49,67 s**;
Ruff superato. Log `.cache/error-block-final-verification.log`.
79 controlli mirati precedenti superati. Una verifica mirata avviata mentre
un'altra suite usava la stessa cartella temporanea ha avuto un errore di setup
`FileExistsError`; la verifica finale è stata ripetuta in sequenza con una
cartella dedicata. Non è stata modificata l'applicazione per quel problema.

```bash
.venv/bin/python -m scripts.analyze_advisor_errors --output .cache/analisi-errori-replay
.venv/bin/python -m scripts.build_advisor_design_controls
.venv/bin/python -m scripts.evaluate_advisor_design_reviews --output .cache/design-reviews-pending.json
.venv/bin/python -m pytest -q --basetemp .cache/pytest-error-block-final
.venv/bin/ruff check src tests scripts
```

Le directory/file di output dei report devono essere nuovi: gli script rifiutano
la sovrascrittura dei tentativi. L'analisi non istanzia provider o esegue tool.
I test bloccano le richieste HTTP durante il replay e controllano gli errori
storici, i riferimenti del revisore, i costi sconosciuti, i limiti e la mancata
esecuzione del pilota in modalità preparazione.

La preparazione del pilota non legge chiavi né chiama modelli. Il comando live
eseguito **solo dopo il budget esplicito** è stato:

```bash
.venv/bin/python -m scripts.run_advisor_design_pilot \
  --output documentazione/valutazioni/analisi-errori-dev-v1 --live --budget-usd 0.03
```

Non ripetere questo comando per “aggiornare” il risultato: il ledger esistente
ne impedisce il riavvio. Una nuova prova richiede un nuovo protocollo e la
relativa decisione di budget.

La stima conservativa autorizzata era 0,03 USD: massimo 200.000 token stimati,
valutati tutti al tetto 0,15 USD/milione, e otto richieste massime. I prezzi
standard verificati erano 0,03 USD/milione input e 0,13 output, con endpoint
alternativo fino a 0,1495 output. Il modello dichiara JSON output senza
enforcement dello schema: la validazione nel backend resta necessaria.
[Fonte ufficiale OpenRouter](https://openrouter.ai/qwen/qwen3.7-flash).

Trace locale verificata via API osservazioni v2 e browser:
`4f5bd7fc08586b92bbf2dd05c052330a`. Albero con tre ruoli e tre generazioni;
apertura dei figli per leggere input/output. Il nodo radice non restituisce il
progetto come output: il JSON è nei figli e nel report del lavoro.
Screenshot `.cache/advisor-design-pilot-trace.jpg`.
