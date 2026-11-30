# Agente suggeritore: registro delle decisioni

Aggiornato il **7 novembre 2026**. Fonte: confronto con l'utente nella chat di progettazione di AI Studio.

Questo è il riferimento corrente per le decisioni sull'agente suggeritore. La [proposta iniziale](PROPOSTA_AGENTE_SUGGERITORE.md) conserva il primo progetto; le evoluzioni successive sono raccolte qui. Il **3 novembre 2026** l'utente ha autorizzato l'implementazione: il consulente è disponibile nel workspace, con LangGraph, esperti, report e costruzione deterministica. La [guida del consulente](CONSULENTE.md) distingue il comportamento implementato dalle ulteriori evoluzioni. Anche la sezione [Golden dataset](GOLDEN_DATASET.md) è disponibile.

## Come leggere e aggiornare il registro

- **Concordato:** requisito espresso o confermato dall'utente.
- **Orientamento di lavoro:** direzione discussa su cui costruire il progetto; i dettagli restano modificabili.
- **Proposto / da definire:** dettaglio suggerito, non ancora confermato.

Le nuove decisioni vanno aggiunte con data, stato e motivazione. Se cambiano una scelta precedente, si indica quale scelta sostituiscono. I valori numerici e i contratti di esempio non diventano requisiti soltanto perché sono comparsi in una proposta.

## Rappresentazione a nodi

Le tre viste rappresentano **l'architettura di riferimento**. Le suddivisioni ancora proposte sono indicate nel testo; per il flusso effettivamente disponibile fa fede la [guida del consulente](CONSULENTE.md). Separano gerarchia, confronto RAG e costruzione per mantenere leggibili ruoli e collegamenti. Ogni vista include un'immagine SVG ingrandibile e il codice Mermaid modificabile, consultabili anche su GitHub. Cliccare sull'immagine per aprirla a piena dimensione.

Legenda: viola = ruoli agentici; azzurro = coordinamento; turchese = operazioni in codice deterministico; grigio = input e artefatti; ambra = decisioni o suddivisioni da confermare. I colori identificano la funzione, non lo stato di approvazione: per quello fanno fede D01–D14. Ogni esperto ha soltanto i tool del proprio dominio, con controlli applicati dal backend.

### 1. Analista, coordinatore, supervisori e sottoagenti

Il passaggio iniziale Analista → Specifica degli obiettivi → Coordinatore separa la comprensione del progetto dalla gestione del lavoro. Le frecce dal coordinatore rappresentano l'assegnazione delle responsabilità. Tutti gli esperti coinvolti scambiano domande, vincoli e report attraverso la bacheca coordinata prima delle decisioni finali. Sono attivati soltanto i ruoli necessari; la granularità delle competenze trasversali rimane aperta.

[![Gerarchia del coordinatore, dei supervisori e dei sottoagenti](diagrammi/agente-suggeritore-01-gerarchia.svg)](diagrammi/agente-suggeritore-01-gerarchia.svg)

<details>
<summary>Codice Mermaid modificabile della gerarchia</summary>

```mermaid
flowchart LR
    analyst["Analista del progetto"]
    goalSpec["Specifica degli obiettivi"]
    coordinator["Coordinatore operativo"]
    documentLead["Supervisore documenti proposto"]
    parsingExpert["Parsing, OCR e immagini"]
    chunkingExpert["Chunking e indici"]
    ragLead["Supervisore ricerca RAG"]
    graphExpert["Esperto GraphRAG"]
    classicExpert["Esperto lessicale e vettoriale"]
    queryExpert["Query Rewrite, Multi-query e HyDE"]
    contextExpert["Risultati e contesto"]
    architectureExpert["Architetture agentiche e loop"]
    promptExpert["Prompt, modelli e routing"]
    toolsExpert["Tool locali, endpoint e MCP"]
    memoryExpert["Esperto memoria della pipeline"]
    assembler["Architetto assemblatore"]
    critic["Critico trasversale"]
    verifier["Verificatore indipendente"]

    analyst --> goalSpec
    goalSpec --> coordinator
    coordinator -.-> documentLead
    documentLead -.-> parsingExpert
    documentLead -.-> chunkingExpert
    coordinator --> ragLead
    ragLead --> graphExpert
    ragLead --> classicExpert
    coordinator --> queryExpert
    coordinator --> contextExpert
    coordinator --> architectureExpert
    coordinator --> promptExpert
    coordinator --> toolsExpert
    coordinator --> memoryExpert
    coordinator --> assembler
    coordinator --> critic
    coordinator --> verifier

    classDef coordination fill:#C2E5FF,stroke:#007AD2,color:#17324D
    classDef agent fill:#DCCCFF,stroke:#874FFF,color:#28144F
    classDef artifact fill:#ECEFF4,stroke:#8895A7,color:#243247
    classDef proposed fill:#FFECBD,stroke:#D49B00,color:#493600
    class coordinator,ragLead coordination
    class analyst,graphExpert,classicExpert,queryExpert,contextExpert,architectureExpert,promptExpert,toolsExpert,memoryExpert,assembler,critic,verifier agent
    class goalSpec artifact
    class documentLead,parsingExpert,chunkingExpert proposed
```

</details>

La divisione documentale in supervisore e due sottoagenti è mostrata con frecce tratteggiate perché resta da confermare (D05). Non limita il perimetro: tabelle e struttura del testo rientrano nella competenza di parsing. La costruzione finale non è un altro agente: compare come servizio deterministico nella terza vista.

La separazione fra analista e coordinatore è l'orientamento aggiornato di D02, in sostituzione del nodo unico iniziale. L'esperto di memoria era già previsto fra le competenze; il suo incarico è ora dettagliato in D14.

### 2. Profilo comune e report RAG in parallelo

Gli specialisti ricevono lo stesso profilo versionato **e il report dell'esperto di chunking**, insieme a obiettivo, vincoli e domande dev. Le analisi RAG definitive partono in parallelo quando questi input sono disponibili e coerenti. Il supervisore integra i contributi e può richiedere confronto o prove prima della scelta.

[![Profilo documentale comune e valutazioni RAG parallele](diagrammi/agente-suggeritore-02-report-rag.svg)](diagrammi/agente-suggeritore-02-report-rag.svg)

<details>
<summary>Codice Mermaid modificabile dei report RAG</summary>

```mermaid
flowchart TD
    projectInput["Corpus, obiettivi e domande dev"]
    documentAnalysis["Analisi documentale"]
    sharedProfile["Profilo comune versionato"]
    chunkingExpert["Esperto chunking e indici"]
    chunkingReport["Report chunking versionato"]
    inputCheck["Controllo versioni e completezza"]
    discussion["Bacheca: domande e vincoli"]
    graphExpert["Esperto GraphRAG"]
    classicExpert["Esperto lessicale e vettoriale"]
    graphReport["Report GraphRAG: utilita e confidenza"]
    classicReport["Report classico: utilita e confidenza"]
    ragLead["Supervisore ricerca RAG"]
    ragProposal["Strategia RAG e prove richieste"]

    projectInput --> documentAnalysis
    documentAnalysis --> sharedProfile
    sharedProfile --> chunkingExpert
    chunkingExpert --> chunkingReport
    sharedProfile --> inputCheck
    chunkingReport --> inputCheck
    inputCheck --> discussion
    discussion -->|"Stesso snapshot"| graphExpert
    discussion -->|"Stesso snapshot"| classicExpert
    graphExpert --> graphReport
    classicExpert --> classicReport
    graphReport --> ragLead
    classicReport --> ragLead
    ragLead --> ragProposal

    classDef coordination fill:#C2E5FF,stroke:#007AD2,color:#17324D
    classDef agent fill:#DCCCFF,stroke:#874FFF,color:#28144F
    classDef deterministic fill:#C6FAF6,stroke:#26A69A,color:#103F3A
    classDef artifact fill:#ECEFF4,stroke:#8895A7,color:#243247
    class discussion,ragLead coordination
    class documentAnalysis,chunkingExpert,graphExpert,classicExpert agent
    class inputCheck deterministic
    class projectInput,sharedProfile,chunkingReport,graphReport,classicReport,ragProposal artifact
```

</details>

Il profilo include struttura di paragrafi e sottoparagrafi, tecnicità, entità e relazioni con fonti, tabelle, immagini e indizi di scansione/OCR. Il report distingue osservazioni, probabilità di utilità proposta, confidenza motivata, prerequisiti, costi e misure reali. Nessuna percentuale di utilità è già stata misurata o calibrata; il supervisore non decide automaticamente dal punteggio più alto (D08).

Il report chunking include configurazioni candidate, dimensioni e overlap, struttura parent/child o finestre, gestione di sezioni/tabelle/immagini, intervalli fonte, anteprime e risultati già misurati. Gli esperti ricevono le stesse alternative, non soltanto una scelta già definitiva. Il controllo degli input impedisce di usare report appartenenti a versioni diverse del corpus/parsing. Un aggiornamento del chunking rende da ricontrollare le analisi RAG dipendenti.

### 3. Confronto, cicli e costruzione del grafo applicativo

Questa vista mostra il passaggio dalle proposte alla bozza effettiva di AI Studio. I controlli strutturali vengono eseguiti dal codice; il verificatore indipendente valuta anche requisiti e risultati. I ritorni agli esperti sono mirati e limitati da round e budget.

[![Esperti, verifiche, esperimenti e costruzione deterministica del grafo](diagrammi/agente-suggeritore-03-costruzione.svg)](diagrammi/agente-suggeritore-03-costruzione.svg)

<details>
<summary>Codice Mermaid modificabile del ciclo di costruzione</summary>

```mermaid
flowchart TD
    analyst["Analista del progetto"]
    goalSpec["Specifica degli obiettivi"]
    coordinator["Coordinatore operativo"]
    orchestration["Orchestrazione LangGraph e controlli"]
    experts["Esperti selezionati"]
    assembler["Architetto assemblatore"]
    critic["Critico trasversale"]
    bundle["DesignBundle JSON versionato"]
    verifier["Verificatore indipendente"]
    projectCheck{"Progetto verificato?"}
    preparation["Preparazione risorse di prova"]
    devTests["Esperimenti dev e metriche"]
    candidateCheck{"Candidato adeguato?"}
    builder["Costruttore deterministico"]
    postCheck["Verifica configurazione e prova funzionale"]
    conformityCheck{"Conforme alla specifica?"}
    holdout["Valutazione test separato"]
    finalReport["Esito indipendente e report"]
    draft["Nuova bozza nel canvas"]
    feedback["Problemi e correzioni mirate"]

    analyst --> goalSpec
    goalSpec --> coordinator
    coordinator --> orchestration
    orchestration --> experts
    experts --> assembler
    assembler --> critic
    critic --> bundle
    critic -.->|"Obiezioni"| feedback
    bundle --> verifier
    verifier --> projectCheck
    projectCheck -->|"Si"| preparation
    projectCheck -->|"No"| feedback
    preparation --> devTests
    devTests --> candidateCheck
    candidateCheck -->|"Si"| builder
    candidateCheck -->|"No"| feedback
    builder --> postCheck
    postCheck --> conformityCheck
    conformityCheck -->|"Si"| holdout
    conformityCheck -->|"No"| feedback
    feedback -.->|"Entro limiti"| coordinator
    holdout --> finalReport
    finalReport --> draft

    classDef coordination fill:#C2E5FF,stroke:#007AD2,color:#17324D
    classDef agent fill:#DCCCFF,stroke:#874FFF,color:#28144F
    classDef deterministic fill:#C6FAF6,stroke:#26A69A,color:#103F3A
    classDef artifact fill:#ECEFF4,stroke:#8895A7,color:#243247
    classDef decision fill:#FFECBD,stroke:#D49B00,color:#493600
    class coordinator coordination
    class analyst,experts,assembler,critic,verifier agent
    class orchestration,preparation,devTests,builder,postCheck,holdout deterministic
    class goalSpec,bundle,finalReport,draft,feedback artifact
    class projectCheck,candidateCheck,conformityCheck decision
```

</details>

- **Prima della costruzione:** i candidati devono essere compilabili e validati anche per poterli eseguire negli esperimenti; il costruttore finale materializza e salva la configurazione selezionata. Le risorse sperimentali riutilizzabili possono essere risolte senza ricostruirle.
- **Costruttore:** prepara le risorse ancora necessarie, risolve gli ID, compila nodi/parametri/porte/frecce/risultato/layout e salva una nuova bozza, come da D11.
- **Errori operativi:** preparazione e costruzione registrano gli esiti; un errore che richiede una nuova scelta torna al coordinatore prima di proseguire, come previsto da D11–D13.
- **Verifica successiva:** confronta il prodotto reale con la specifica, controlla risorse e piano e rilegge il grafo salvato, come da D12. Lo stesso ruolo indipendente valuta il rapporto finale; non vede in anticipo le risposte test.
- **Test finale:** il risultato viene riportato senza rimandare automaticamente gli errori test agli esperti. Un esito negativo resta visibile nel report e nello stato della bozza; non diventa un miglioramento dichiarato.
- **Dataset assente:** le prove che richiedono annotazioni sono indicate come non disponibili e la proposta resta da verificare. Non viene inventato un punteggio per attraversare una decisione del diagramma.
- **Limiti raggiunti:** il ciclo termina con il miglior candidato verificato o con una relazione incompleta; numero di round e soglie restano da definire. La nuova bozza non attiva automaticamente risorse o pipeline.
- **Separazione dei compiti:** l'analista produce gli obiettivi iniziali e viene richiamato se i requisiti cambiano o restano ambigui. I normali ritorni dagli esperimenti passano al coordinatore; il codice LangGraph applica transizioni, versioni, permessi e budget.

## D01 — Scopo, input e risultato

**Stato: concordato.**

Un consulente interno separato, attivato su richiesta, deve aiutare a spiegare, migliorare o progettare da zero una pipeline di AI Studio. Considera:

- Corpus e caratteristiche dei documenti.
- Indicazioni dell'utente, scopo del progetto e risultato atteso.
- Grafo esistente, agenti, prompt, memoria, modelli e tool già configurati.
- Risorse effettivamente disponibili e vincoli del prodotto.
- Golden dataset e risultati sperimentali, quando presenti.

Il risultato deve arrivare a un **grafo applicativo reale di AI Studio**, accompagnato da motivazioni e verifiche. La richiesta iniziale di sola progettazione è stata superata dall'autorizzazione esplicita a implementare del 3 novembre 2026.

## D02 — Esperti, coordinamento e revisione

**Stato: orientamento di lavoro proposto dall'utente e sviluppato nel confronto.**

Il sistema comprende:

1. Analista del progetto: comprende lo scopo e produce una specifica degli obiettivi.
2. Coordinatore operativo: pianifica e gestisce il lavoro degli esperti.
3. Esperti di dominio, inclusa la memoria: analizzano le scelte, propongono alternative e richiedono prove.
4. Architetto assemblatore: integra i contributi in candidati coerenti.
5. Critico: mette in discussione proposte e combinazioni, indicando problemi verificabili.
6. Verificatore indipendente: controlla requisiti, progetto e risultati.
7. Servizi deterministici per orchestrazione, esperimenti, validazione strutturale e costruzione.

Gli esperti devono coordinare le proprie decisioni. Un miglioramento locale va verificato nella pipeline completa, perché chunking, retrieval, contesto e generazione si influenzano reciprocamente. I ruoli non implicano necessariamente modelli differenti o processi sempre attivi.

### Responsabilità dell'analista e del coordinatore

**Orientamento rivisto il 1 novembre 2026, implementato il 3 novembre 2026:** analista e coordinatore sono **due agenti con contesti, output e tool distinti**. La scelta sostituisce l'impostazione precedente di un nodo unico con due funzioni; l'utente ha evidenziato il rischio di sovraccaricare l'analista. La separazione non costituisce una garanzia di migliori prestazioni.

- **Analista del progetto:** traduce la richiesta in requisiti espliciti. Raccoglie scopo, utenti, compiti, formato della risposta, obblighi di citazione, necessità di conversazione e operazioni esterne, funzioni da conservare e vincoli di qualità/costo/tempo. Legge riepiloghi dello stato del grafo e delle risorse, identifica informazioni mancanti e concorda i criteri di successo e le ipotesi. Output di lavoro: `GoalSpec` versionata, requisiti obbligatori/facoltativi, informazioni mancanti e fotografia iniziale del progetto. Usa strumenti di lettura del brief e dei riepiloghi; non esegue i benchmark e non sceglie le configurazioni degli esperti. Viene richiamato per chiarimenti o modifiche ai requisiti, non a ogni revisione tecnica.
- **Coordinatore del lavoro:** assegna incarichi e input agli esperti, stabilisce le dipendenze, distribuisce domande e risposte e controlla l'avanzamento. Per il RAG verifica che profilo documentale e report chunking siano coerenti prima di attivare le analisi definitive. Organizza confronti e prove, riapre soltanto le decisioni dipendenti da nuove informazioni, passa le proposte all'assemblatore e fa rispettare il processo di critica e verifica. Output di lavoro: piano degli incarichi, decisioni e stato della consulenza.

Le configurazioni tecniche restano agli esperti: documenti e OCR, chunking, RAG, prompt, memoria, tool e architetture. L'analista definisce i bisogni; per esempio può rilevare che servono domande di seguito, mentre l'esperto di memoria confronta le strategie per sostenerle.

I controlli di permessi, budget, completezza e versioni sono applicati dal codice dell'orchestrazione LangGraph. Il coordinatore agentico propone la ripartizione e interpreta gli esiti entro quei limiti; non può ampliarsi i permessi o inventare risultati. Riceve riepiloghi e riferimenti alle evidenze e rinvia le questioni tecniche ai relativi esperti, evitando di accumulare tutti i documenti e tutte le trace nel proprio contesto.

Il coordinatore globale riguarda l'intera pipeline; il supervisore RAG riguarda le scelte di ricerca. L'assemblatore traduce i contributi in una specifica del grafo, il critico la mette in discussione e il verificatore indipendente ne controlla gli esiti. Il costruttore deterministico la materializza. Questi confini non assegnano al coordinatore globale tutti i tool degli esperti.

## D03 — LangGraph

**Stato: orientamento di lavoro; tecnologia proposta dall'utente.**

LangGraph Python è la scelta di lavoro per orchestrare il consulente: grafo principale, sottografi degli esperti, stato, transizioni, confronto e cicli. Il motore applicativo attuale resta il riferimento per eseguire e misurare i grafi prodotti.

Proposti: `StateGraph`, attivazione selettiva tramite `Send`, output tipizzati, adattatori verso il provider esistente e persistenza dei checkpoint. Versioni, dipendenze e dettagli del worker sono da definire in implementazione.

## D04 — Competenze da coprire

**Stato: perimetro discusso; suddivisione finale degli esperti da definire.**

Le aree individuate sono:

- Documenti, parsing, OCR, tabelle e immagini.
- Chunking, embedding e organizzazione degli indici.
- Preparazione ed espansione delle query.
- Retrieval lessicale, vettoriale, ibrido e GraphRAG.
- Reranking, MMR, fusione e selezione dei risultati.
- Costruzione del contesto, espansione delle fonti e budget.
- Architetture degli agenti e loop.
- Prompt, modelli, decisioni e routing.
- Tool locali, endpoint personalizzati e MCP.
- Memoria conversazionale.
- Composizione, collegamenti e risultato del grafo.

Un esperto può coprire più aree correlate. Il coordinatore attiva quelle necessarie al progetto; il numero definitivo non è fissato. L'ipotesi di un primo incremento con chunking, ricerca, contesto e prompt rimane una proposta di sviluppo.

## D05 — Gerarchia della ricerca e competenza sui documenti

**Stato: orientamento di lavoro proposto dall'utente.**

Un supervisore della ricerca coordina almeno due specialisti:

- **GraphRAG:** applicabilità al compito, entità e relazioni estraibili, costruzione del knowledge graph, comunità, strategie di ricerca e costi di preparazione/aggiornamento.
- **Lessicale/vettoriale/ibrido:** BM25, embedding, ricerca densa, fusione ibrida, filtri, soglie e candidati.

L'analisi documentale alimenta entrambi. È stato proposto di tenerla come competenza trasversale autonoma. L'eventuale ulteriore divisione fra specialista parsing/OCR e specialista chunking/indici è da confermare.

Il supervisore può scegliere una sola famiglia, una combinazione o candidati da confrontare. Tipo di documento, obiettivo e domande attese concorrono alla scelta; nessuno specialista deve dimostrare a priori che il proprio dominio sia necessario.

## D06 — Tool assegnati per competenza

**Stato: concordato, requisito esplicito dell'utente.**

Ogni esperto dispone esclusivamente degli strumenti pertinenti al proprio incarico. La restrizione va applicata dal backend, oltre che descritta nelle istruzioni.

Ogni chiamata verifica ruolo, account, risorsa, parametri e budget. Il contesto contiene soltanto le informazioni necessarie. Una richiesta fuori competenza passa al coordinatore, che la assegna al ruolo autorizzato; l'inoltro non amplia i permessi del mittente.

Proposta di ripartizione:

| Ruolo | Famiglie di operazioni consentite |
| --- | --- |
| Analista | Lettura brief, requisiti e riepiloghi di pipeline/risorse, richieste di chiarimento |
| Coordinatore | Lettura degli stati e dei report, assegnazione incarichi, messaggi e richieste di prove entro le politiche |
| Documenti/parsing | Ispezione file e pagine, estratti, anteprime e prove di parsing/OCR |
| Chunking | Testo canonico, anteprime di segmentazione, richiesta di preparazioni sperimentali |
| Retrieval classico | Ispezione indici/vettori, query di prova, confronti pertinenti |
| GraphRAG | Ispezione entità/relazioni, estrazione campione, preparazioni limitate e query di prova |
| Supervisore RAG | Lettura report, richiesta confronti congiunti e proposta della strategia |
| Memoria | Ispezione configurazioni di memoria, lettura di scenari conversazionali pertinenti e prove in sessioni isolate |
| Verificatore | Lettura della specifica, validazione e prove indipendenti |
| Costruttore | Operazioni previste dalla specifica verificata |

I tool operativi destinati alla pipeline progettata sono distinti dai tool analitici del consulente. Progettare un'integrazione Gmail non comporta accesso alla posta da parte degli esperti. La politica di eventuali prove con effetti esterni va definita separatamente.

## D07 — Comunicazione prima delle decisioni

**Stato: orientamento di lavoro discusso e accolto come base per l'integrazione LangGraph.**

Bacheca condivisa e messaggi mirati, con turni coordinati:

1. Pubblicare bisogni, vincoli, informazioni mancanti e dipendenze.
2. Scambiare domande e risposte fra gli esperti pertinenti.
3. Formulare alternative provvisorie.
4. Rivedere le alternative e sollevare obiezioni verificabili.
5. Richiedere prove per risolvere i disaccordi.
6. Registrare le decisioni e le condizioni che richiedono di riaprirle.

Tipi di messaggio proposti: domanda, vincolo, proposta, obiezione, risultato e decisione. Ogni messaggio ha ID, mittente, destinatario/argomento, versione degli input e collegamento all'elemento a cui risponde.

I contributi paralleli vengono raccolti senza sovrascrivere quelli altrui. Le revisioni di input invalidano le decisioni dipendenti. Il silenzio non equivale ad approvazione; il consenso non sostituisce una verifica.

## D08 — Profilo documentale comune e valutazioni RAG parallele

**Stato: nuova proposta dell'utente del 1 novembre 2026, recepita come direzione di lavoro. Il contratto dei punteggi è da definire.**

Un'analisi iniziale produce informazioni condivise, poi gli specialisti RAG le ricevono **in parallelo sullo stesso snapshot** e valutano l'utilità del proprio dominio. Si evitano estrazioni duplicate non necessarie; uno specialista può richiedere approfondimenti mirati entro i propri permessi.

**Requisito concordato, aggiunto il 1 novembre 2026:** agli esperti GraphRAG e lessicale/vettoriale deve arrivare anche il **resoconto dell'esperto di chunking**. Il profilo descrive i documenti; il resoconto descrive come si propone di segmentarli e organizzarli per la ricerca. L'input condiviso contiene entrambi.

Le analisi definitive dei due specialisti attendono questi artefatti, con versioni di corpus e parsing coerenti; eventuali analisi anticipate restano preliminari. Il report chunking conserva alternative, parametri, struttura delle fonti, misure disponibili e prerequisiti: una proposta non preparata non viene presentata come indice già disponibile. Se la segmentazione cambia, il coordinatore riapre le valutazioni RAG interessate. Questa dipendenza precisa e aggiorna la distribuzione iniziale del solo profilo comune.

Il profilo comprende, quando osservabili:

- Formato, pagine, lunghezza, lingua e distribuzione per tipo di documento.
- Titoli, paragrafi, sottoparagrafi e profondità della gerarchia.
- Codice, formule, identificativi, termini tecnici e classificazione della tecnicità.
- Numero e caratteristiche di immagini, diagrammi e tabelle.
- Disponibilità di testo estratto, indizi di scansione e necessità di OCR per pagina.
- Entità candidate, ricorrenze, alias e relazioni sostenute da passaggi fonte.
- Stato di indici, vettori, chunking e knowledge graph già presenti.

Ogni campo specifica metodo, unità/denominatore, fonte, copertura e versione. Conteggi effettivi, classificazioni euristiche e interpretazioni semantiche rimangono distinti. Una metrica non disponibile resta assente con il motivo: non si inventano qualità OCR, relazioni o statistiche globali da un piccolo campione.

Oltre al profilo, gli specialisti ricevono scopo del progetto, vincoli e domande dev disponibili. Il corpus da solo non definisce l'utilità di una strategia.

Ogni specialista produce un report con:

- Dominio e snapshot analizzato.
- Fatti rilevanti e copertura dell'analisi.
- Applicabilità, configurazioni consigliate e condizioni di utilizzo.
- Beneficio atteso rispetto a una baseline dichiarata.
- Probabilità di utilità proposta e livello di confidenza, con motivazioni.
- Prerequisiti, costi di preparazione/aggiornamento e consumi attesi, distinguendo stime e misure.
- Incertezze, dati mancanti e prove suggerite.

Il supervisore RAG integra i report e decide se proporre una strategia, combinarne più di una, richiedere ulteriori informazioni o avviare confronti. I report sono indipendenti nella prima fase; la discussione incrociata segue la raccolta iniziale.

### Probabilità e confidenza: proposta operativa da confermare

La probabilità dovrebbe riferirsi a un evento esplicito, per esempio: «questa configurazione supera la baseline di almeno il miglioramento richiesto sulla metrica scelta, rispettando i limiti». Baseline, metrica, miglioramento minimo e vincoli vanno definiti per il progetto.

La confidenza descriverebbe quanto è sostenuta tale stima: copertura del campione, qualità delle fonti, disponibilità di esempi e risultati. Non va confusa con la probabilità di utilità o con un intervallo statistico calcolato.

Prima di una calibrazione empirica, il numero eventualmente espresso dal modello è una **stima soggettiva non calibrata**, con metodo dichiarato, e può essere non disponibile se mancano elementi. I risultati sperimentali sono riportati separatamente. Il supervisore non prende una decisione definitiva soltanto dal numero più alto e non moltiplica automaticamente probabilità e confidenza.

La scelta di questa cautela è sostenuta da studi sui limiti delle confidenze verbalizzate: [Overconfidence is Key](https://aclanthology.org/2024.trustnlp-1.13/). Soglie, scala della confidenza e procedura di calibrazione restano aperte; non sono state fissate probabilità numeriche o prestazioni per i documenti dell'utente.

## D09 — Esperimenti per blocco, integrazione e loop

**Stato: orientamento di lavoro proposto dall'utente.**

Ogni esperto può richiedere prove pertinenti. Un servizio deterministico esegue le configurazioni, calcola le metriche e conserva input, versioni, risultati e consumi.

Servono prove locali a parità degli altri componenti, prove congiunte sulle scelte dipendenti e prove della pipeline completa. I loop rimandano i problemi agli esperti interessati, mantenendo la migliore configurazione verificata e registrando le regressioni.

Già disponibili: metriche di retrieval, copertura delle evidenze nel contesto, giudizi sulla risposta, trace, tempi e consumi. Per routing, memoria, tool e successo del compito servono scenari dedicati; la trace da sola non dimostra correttezza. Il confronto fra topologie richiede un coordinatore aggiuntivo rispetto all'attuale ricerca di parametri di un grafo.

Le domande dev guidano le scelte; il test separato resta fuori dal contesto di progettisti e critici, anche attraverso lo storico delle run. Se usato ripetutamente per correggere il progetto, diventa materiale di sviluppo e serve una nuova verifica indipendente.

Numero di round, chiamate, candidati, token e condizioni di arresto sono da dimensionare sul numero di esperti e sulle prove. I default della proposta iniziale, incluso il limite di otto chiamate, **non sono decisioni confermate** per l'architettura multi-esperto.

## D10 — Specifica strutturata per la costruzione

**Stato: orientamento di lavoro proposto dall'utente; nome e schema da definire.**

L'assemblatore produce un JSON/file versionato contenente moduli e impostazioni. Nome di lavoro: `DesignBundle`.

Contenuti proposti: obiettivi e vincoli, snapshot, profili documentali, piano di preparazione, specifica della pipeline, dipendenze, riferimenti simbolici alle risorse future, valutazioni e motivazioni delle decisioni.

Si distinguono:

- **Preparazione:** parsing/OCR, chunking, indici, vettori e knowledge graph.
- **Grafo applicativo:** nodi, parametri, prompt, porte, collegamenti, risultato e layout nel formato supportato da AI Studio.

Il progetto usa capacità presenti nel catalogo. Una capacità assente viene dichiarata come estensione richiesta, senza inventare nodi o tool. I riferimenti simbolici vengono risolti nelle risorse reali prima della validazione finale del grafo.

## D11 — Costruttore in codice deterministico

**Stato: concordato esplicitamente dall'utente il 1 novembre 2026.**

Il costruttore è codice deterministico, non un ulteriore agente generativo incaricato di scegliere impostazioni.

Esegue il piano verificato: controlla specifica e dipendenze, prepara le risorse nell'ordine richiesto, registra gli ID prodotti, risolve i riferimenti, compila il grafo, applica i controlli e salva una nuova bozza. Il layout può essere assegnato automaticamente.

Le configurazioni semantiche derivano dal piano verificato. Le operazioni hanno identificativi stabili, registro dei risultati e gestione delle riprese. Un problema che richiede una scelta nuova torna al coordinatore; il costruttore non sostituisce silenziosamente algoritmi, modelli o parametri.

La validazione effettua confronti sulla configurazione e sui riferimenti risultanti; non si promette identità dei byte degli artefatti prodotti da chiamate remote non deterministiche.

## D12 — Verifica prima e dopo la costruzione

**Stato: concordato esplicitamente dall'utente il 1 novembre 2026.**

La verifica precedente controlla il progetto. Dopo la costruzione si controlla anche ciò che è stato realmente prodotto:

- Configurazioni e risorse corrispondono alla specifica verificata.
- Nodi, tipi delle porte, collegamenti e risultato sono validi.
- Risorse e connessioni appartengono all'account e sono disponibili.
- Il piano di esecuzione corrisponde al comportamento atteso.
- Le prove funzionali e sperimentali previste hanno esiti registrati.
- La bozza salvata e riletta corrisponde al grafo verificato.

Flusso concordato della costruzione: esperti → assemblatore → specifica strutturata → verifica del progetto → preparazione e compilazione deterministiche → verifica del risultato → nuova bozza nel canvas.

Il grafo attuale si conserva. Apertura della bozza, attivazione di risorse ed esecuzione della nuova pipeline sono azioni esplicite, con stato e prerequisiti visibili.

## D13 — Persistenza, osservabilità e controlli del processo

**Stato: implementato il 3 novembre 2026; worker esterno e ripresa automatica restano evoluzioni.**

Checkpoint LangGraph e dati separati per account, identificativo persistente della consulenza, registro messaggi/decisioni, avanzamento, arresto cooperativo, ripresa esplicita e budget condivisi. SQLite conserva lavori, risultati delle operazioni e checkpoint. Il gestore locale serializza i lavori; dopo un riavvio richiede una ripresa esplicita. Il checkpoint non avvia da solo il server.

Il budget viene prenotato atomicamente anche fra esperti concorrenti e resta consumato durante le riprese. I risultati completati sono riutilizzati; le chiamate con esito incerto non vengono ripetute senza scelta esplicita. Credenziali fuori dai messaggi e dai checkpoint; corpus trattato come dati, non come istruzioni. Gli output ricevono lo schema effettivo e sono validati dal codice, con un massimo di quattro risposte per consultazione privata.

L'interfaccia **Consulente** mostra esperti, domande, proposte, obiezioni, prove, decisioni, log e grafi candidati. Presenta separatamente validità strutturale, risorse pronte, beneficio ipotizzato e qualità misurata. Guida operativa: [CONSULENTE.md](CONSULENTE.md).

## D14 — Esperto di memoria della pipeline

**Stato: competenza già prevista in D04; responsabilità approfondite su proposta dell'utente del 1 novembre 2026. Dettagli da confermare.**

Un esperto dedicato valuta la memoria della **pipeline applicativa destinata all'utente**. È distinta dallo stato del consulente: bacheca, report e checkpoint della consulenza appartengono all'orchestrazione di D13.

Riceve `GoalSpec`, configurazioni correnti, ruoli degli agenti coinvolti e scenari conversazionali pertinenti. Decide se la memoria serve e propone alternative per:

- Informazioni necessarie fra turni e durata del loro utilizzo.
- Strategia supportata: nessuna, buffer, finestra di turni, finestra a token, sintesi, sintesi più finestra, recupero o ibrida.
- Budget dello storico, finestra, regole di recupero e riassunto, filtri temporali e override per nodo.
- Coordinamento con Query Rewrite, prompt, contesto e architettura agentica.
- Separazione fra chat/account e fra storico conversazionale e fonti documentali citabili.

Il report di lavoro `MemorySpec` contiene bisogni coperti, configurazioni candidate, ambito delle impostazioni, dipendenze, ipotesi, prove e risultati misurati, consumi disponibili e capacità mancanti. È consegnato all'assemblatore e agli esperti le cui scelte ne dipendono, tramite il coordinatore.

Gli strumenti sono limitati all'ispezione pertinente e alla richiesta di prove in sessioni isolate; non modifica le conversazioni reali durante gli esperimenti. I desiderata che richiedono memorie fra chat, profili globali o nuove politiche non già supportate vengono dichiarati come estensioni necessarie.

La valutazione richiede scenari su più turni: risoluzione di riferimenti, mantenimento dei vincoli, correzioni esplicite dell'utente, eliminazione del contesto irrilevante e isolamento fra sessioni. Le metriche specifiche devono essere definite con risultati attesi; token, tempi e consumi sono riportati separatamente. Queste prove del consulente non sono già implementate dalla sola disponibilità della memoria nel prodotto.

## D15 — Valutazione del processo e delle proposte

**Stato: valutazione richiesta dall'utente, eseguita il 7 novembre 2026.**

Dataset Novera interamente sintetico: 16 documenti, 64 domande, split 32 dev / 32 test, risposte attese e citazioni canoniche. Le prove attraversano API, consulente LangGraph, costruzione e interrogazione dei grafi; includono ripresa, budget, isolamento, memoria e calcolo. Il [rapporto](VALUTAZIONE_CONSULENTE_SINTETICA.md) conserva risultati e tentativi rifiutati.

Si distinguono correttezza dei controlli, validità della struttura e qualità misurata della proposta. La pipeline semplice è funzionante ma alla pari con la baseline nel recupero; la memoria passa le prove contestuali ma non tutti i casi di astensione/calcolo; la proposta GraphRAG non è eseguibile nella prova. Il giudizio favorevole dei revisori interni non equivale a validazione sperimentale completa.

Sono stati corretti feedback sui parametri non validi, semantica dei nodi fornita ai revisori, impronta del catalogo fra processi e controllo dei budget per le prove. Le priorità qualitative indicate nel rapporto restano sviluppi successivi e non sono presentate come già implementate. I benchmark con endpoint/MCP operativi e la calibrazione delle probabilità restano aperti.

## Questioni ancora aperte

1. Granularità e numero definitivo degli esperti; eventuale supervisore documentale con due specialisti.
2. Schema esatto del profilo e copertura minima per le analisi.
3. Definizione dell'utilità, baseline, soglie, confidenza e calibrazione dei report.
4. Modelli da assegnare ai ruoli, limiti e budget della consulenza e dei benchmark.
5. Formato definitivo del `DesignBundle`, strumenti e contratti delle preparazioni.
6. Scenari e criteri per tool, routing, memoria e compiti agentici; contratto definitivo di `MemorySpec`.
7. Persistenza, worker, concorrenza e recupero dopo errori.
8. Evoluzioni oltre il consulente implementato: supervisore documentale aggiuntivo, benchmark operativi con servizi di prova e calibrazione empirica delle probabilità.

## Cronologia

- **31 ottobre 2026:** prima proposta architetturale conservata nel documento iniziale; Golden dataset implementato separatamente.
- **1 novembre 2026:** consolidati il confronto su esperti, comunicazione, LangGraph, gerarchia RAG, strumenti per ruolo e costruzione del grafo. Aggiunta la proposta del profilo comune e dei report paralleli di utilità/confidenza. Confermati esplicitamente costruttore deterministico e verifica successiva alla costruzione.
- **1 novembre 2026:** aggiunte le rappresentazioni a nodi di gerarchia, report RAG paralleli e ciclo di verifica/costruzione. Verificato che i sorgenti applicativi locali erano già inclusi in `main` pubblicato, senza modifiche o file applicativi non tracciati.
- **1 novembre 2026:** confermato che entrambi gli specialisti RAG ricevono il report chunking, oltre al profilo documentale. Aggiornata la seconda vista con questa dipendenza e chiarite le due funzioni del nodo analista/coordinatore.
- **1 novembre 2026:** rivisto l'orientamento del nodo unico: proposta la separazione fra analista dei requisiti e coordinatore operativo, mantenendo i controlli del flusso in codice. Dettagliato l'esperto di memoria già previsto e distinta la memoria applicativa dallo stato del consulente. Aggiornate la gerarchia e la vista del ciclo.
- **3 novembre 2026:** autorizzata e realizzata l'implementazione LangGraph nel workspace: analista/coordinatore separati, tool per ruolo, dipendenza chunking→RAG, report e confronto, critica/verifica, checkpoint e costruzione deterministica. Aggiunta la [guida d'uso e dei limiti effettivi](CONSULENTE.md). Le proposte numeriche precedenti non diventano soglie di qualità: i default implementati sono configurabili e documentati.
- **7 novembre 2026:** eseguita la valutazione con dati sintetici e provider reale. Versionati dataset, script, prove, esiti negativi e giudizio sulle soluzioni; correzioni circoscritte ai problemi osservati dei contratti, della ripresa e dei limiti. La qualità degli agenti non viene dichiarata ottimale dai soli test automatici.
