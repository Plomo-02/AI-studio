# Progetto teorico della pipeline e Flowgraph

Programma dei prossimi interventi: [analisi e correzione degli errori del
counselor](PIANO_CORREZIONE_CONSULENTE.md), con cause da verificare, ordine delle
correzioni e prove di accettazione. Il programma è distinto dall'implementazione
descritta qui.

Primo blocco e pilota reale successivamente eseguiti:
[ANALISI_ERRORI_CONSULENTE.md](ANALISI_ERRORI_CONSULENTE.md). JSON formalmente
valido non equivale a progetto corretto: il primo revisore reale ha approvato
anche contraddizioni che richiedono revisione.

8 novembre 2026. Prima implementazione della separazione richiesta: progettare
e valutare la pipeline prima di tradurla nella struttura eseguibile.

Aggiornamento del 10 novembre 2026: il percorso corrente comprende specialisti, consultazioni di sola lettura e un compilatore limitato a tre template. La descrizione della prima implementazione sotto resta storica; per comportamento attuale e limiti vedere [Contratti specialisti e compilazione](CONTRATTI_SPECIALISTI_FLOWGRAPH.md).

## Terminologia

- **Progetto teorico della pipeline**: specifica delle responsabilità, delle
  dipendenze logiche e delle decisioni da verificare. Formato JSON versionato,
  contratto `PipelineDesign`, tipo `pipeline_design`.
- **Flowgraph**: workflow eseguibile rappresentato dal canvas del frontend.
  Contiene nodi, porte, collegamenti, parametri e binding reali. L'esecuzione e
  la trace devono corrispondere a questa struttura.
- **GraphRAG**: famiglia di metodi di recupero che usa un grafo di conoscenza.
  Può essere un componente di una pipeline rappresentata in un Flowgraph.

Il nome Flowgraph è applicato a workspace, editor, versioni, import/export,
consulente e azioni della UI. I nomi tecnici `Graph`, chiavi JSON `graph`,
route `/api/graphs`, ID di nodi e file salvati restano compatibili. Le etichette
dei grafi di conoscenza/GraphRAG conservano il loro significato.

“Ideale” significa adatto all'obiettivo e ai vincoli, con complessità motivata.
Non significa includere GraphRAG, agenti, memoria e tutti gli strumenti per forza.
Una proposta può includere capacità da aggiungere: vanno dichiarate come ipotesi
o note di implementazione, senza fingere che siano già disponibili.

## Percorso disponibile

In **Consulente**, la modalità iniziale è **Progetta la pipeline · solo schema
teorico**. Esegue tre ruoli, con storie private e budget condiviso già esistenti:

1. L'analista chiarisce obiettivi, requisiti e vincoli. Può chiedere un chiarimento
   e riprendere dal checkpoint.
2. Il progettista produce un `PipelineDesign` completo, considerando il profilo
   del corpus, dall'ingestion alla valutazione. Non riceve il contratto dei nodi
   del Flowgraph come formato di output.
3. Il revisore esamina la proposta, il brief originale, i vincoli e lo stesso
   profilo del corpus. Produce una revisione teorica su sei criteri.

Il percorso si ferma qui. Non esegue l'assemblatore dei grafi, benchmark, holdout,
prove di memoria/tool o preparazioni di risorse. Gli strumenti sono disabilitati
anche dal backend, non soltanto nascosti nel prompt. Le richieste API con
`mode=design` e `evaluate=true` o `prepare_resources=true` vengono rifiutate.
Le tre invocazioni ai modelli, quando avviate, usano comunque OpenRouter e sono
a pagamento; tentativi di correzione del JSON o chiarimenti possono aggiungere chiamate.

Le modalità precedenti create/improve/explain rimangono disponibili. Il loro
percorso end-to-end non è presentato come il nuovo compilatore del progetto teorico.

## Contenuto del JSON

Il contratto è in `src/raglab/advisor/design.py`:

| Campo | Significato |
| --- | --- |
| `schema_version`, `artifact_type` | Versione e identità dell'artefatto teorico |
| `title`, `summary` | Scopo e soluzione proposta |
| `components` | Nome, fase, responsabilità, approccio, motivazione, input/output concettuali e dipendenze |
| `requirements_coverage` | Requisiti, componenti responsabili e verifica prevista |
| `policies` | Fonti documentali, calcolo verificato, astensione, contenuti non affidabili |
| `alternatives` | Alternative, compromessi e prova che potrebbe cambiare la scelta |
| `evaluation` | Baseline, casi dev, metriche e criteri di accettazione da verificare |
| `assumptions`, `open_questions` | Ipotesi e informazioni ancora mancanti |
| `implementation_notes` | Fattibilità e capacità da verificare separatamente |

Input e output sono concetti, ad esempio “passaggi citabili”; non nomi di porte.
Gli ID dei componenti sono locali alla specifica. Le dipendenze non possono
riferirsi a componenti inesistenti, avere ID duplicati o cicli. I feedback loop
agentici si descrivono nell'approccio del componente; `depends_on` esprime
prerequisiti, non tutti i trasferimenti dinamici di una futura esecuzione.
Anche la copertura dei requisiti deve riferirsi a componenti presenti.
Questi controlli attestano consistenza del documento, non correttezza semantica.

Il progetto è persistito separatamente in `report.pipeline_design`, con
`design_hash`, e la revisione in `report.design_review`. **Scarica JSON teorico**
usa `GET /api/advisor/jobs/{id}/design`, che restituisce progetto, impronta e
revisione. L'export complessivo del lavoro rimane disponibile.

[Esempio del contratto](esempi/progetto-pipeline-v1.json): scritto a mano per
verificare formato e UI. Non è una proposta prodotta dal modello né una soluzione
validata. Nell'anteprima QA tutti i criteri sono esplicitamente “da chiarire”.

## Valutazione teorica

Sei criteri obbligatori, con spiegazione e stato `pass`, `issue` o `unknown`:

1. Copertura degli obiettivi.
2. Percorso completo dei dati.
3. Politiche per fonti, calcolo e astensione.
4. Necessità della complessità proposta.
5. Piano di verifica con baseline e criteri misurabili.
6. Ipotesi e incertezze esplicite.

Esiti: `coherent`, `revise`, `insufficient_information`. Un esito `coherent`
con criteri ignoti, problemi o issue esplicite viene rifiutato dal contratto.

Le nuove revisioni usano `DesignReview` **versione 2**. Ogni criterio ha almeno
un riferimento `references` con sorgente `goal`, `pipeline_design` o
`corpus_profile` e percorso a un campo esistente. Il backend rifiuta riferimenti
inventati e indici fuori intervallo. `revise` richiede un criterio con problema;
`insufficient_information` almeno un criterio ignoto. La presenza del campo
citato non prova il supporto semantico della conclusione. I vecchi report
archiviati non vengono riscritti o reinterpretati come versione 2.

Il contesto teorico dell'analista non contiene più i tipi di nodo del Flowgraph
corrente. Richiesta e vincoli sono preservati anche nei chiarimenti. Analista,
progettista e revisore ricevono le stesse regole su origine dei requisiti,
modelli via OpenRouter anche nelle alternative e significato delle metriche.
Il giudizio resta quello di un modello: non dimostra qualità empirica,
disponibilità di funzionalità o superiorità sulla baseline. Le soglie proposte
sono obiettivi da misurare, non risultati già ottenuti.

La consegna di progetto/revisione porta il lavoro allo stato `completed`, anche
se il revisore richiede modifiche: significa artefatto disponibile. La UI mostra
l'esito della revisione separatamente. `ready` rimane sempre falso. L'endpoint
di costruzione rifiuta esplicitamente i lavori teorici anche se il revisore è favorevole.

## Conversione da implementare dopo la valutazione del progetto

Il compilatore dovrà consumare esattamente la versione/impronta valutata e
produrre una bozza Flowgraph con un rapporto di copertura:

- Preparazione documenti/indici come piano delle risorse; percorso query come
  nodi e collegamenti; politiche/memoria come configurazioni pertinenti.
- Componenti supportati con mapping esplicito e validazione di porte, tipi,
  parametri e binding.
- Componenti non supportati come impedimenti dichiarati. Nessuna eliminazione,
  sostituzione o modifica del progetto teorico silenziosa.
- Prove indipendenti dal modello su fixture JSON, incluse specifiche non
  implementabili. Poi costruzione, salvataggio/rilettura e verifica del flusso reale.

Soltanto dopo servono esperimenti dev su qualità/citazioni/astensione/costo/tempo.
L’holdout resta fuori dal ciclo di progettazione e selezione. Compilatore nuovo,
confronti aggregati della nuova modalità e qualità delle proposte teoriche non
sono ancora attestati. È stato ispezionato un solo pilota reale, con risultato
tecnico e limiti descritti nel consuntivo; il compilatore resta da implementare.

## Verifiche iniziali sul Mac, prima del pilota

- `.venv/bin/python -m pytest -q`: **388 superati, uno escluso Windows, 27,03 s**
  sullo stato finale. Log `.cache/design-full-tests.log`.
- Ruff e build TypeScript/Vite superati; stessi avvisi React Flow/bundle.
- Test con risposte simulate verificano l'intero percorso LangGraph/API,
  persistenza/export, esito favorevole e revisione negativa, blocco costruzione,
  richieste tool vietate, riferimenti incoerenti e ripresa dopo chiarimento.
- Browser reale su anteprima isolata `.cache/design-ui-preview-v1`, porta 8001,
  corpus sintetico e JSON scritto a mano: nome Flowgraph, modalità teorica
  predefinita, assenza dei controlli benchmark, lettura dei componenti e revisione
  distinta. Zero chiamate LLM. Screenshot `.cache/design-flowgraph-qa.jpg`.
- Il workspace Mac reale è avviato sulla porta 8000 con il nuovo codice. L'anteprima
  isolata non contiene la chiave dell'account o dati privati. Nessun nuovo benchmark
  a pagamento avviato; le fixture non misurano la qualità del counselor.
