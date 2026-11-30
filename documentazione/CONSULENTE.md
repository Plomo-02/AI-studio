# Consulente di progetto

Nuovo default per tutti i ruoli: [GLM 5.3 Flash con ragionamento low e contratto del nodo generate](GLM_COUNSELOR_RUNTIME.md). La configurazione viene salvata per job; le richieste storiche senza policy mantengono i loro modelli originali.

Aggiornamento del flusso di revisione: [checkpoint per specialista, critiche verificabili e risposta alle domande](CORREZIONI_FLUSSO_REVISIONE.md). Nessun cambio di modello o nuova valutazione a pagamento in questo intervento.

Aggiornamento del 10 novembre: [requisiti con provenienza, messaggi collegati e revisioni del progetto](CORREZIONI_COLLABORAZIONE_CONSULENTE.md). Questa guida integra i comportamenti storici descritti sotto; la modalità teorica ora prevede ritorni limitati a specialisti e progettista.

Implementazione del 3 novembre 2026. Il [registro delle decisioni](DECISIONI_AGENTE_SUGGERITORE.md) conserva requisiti, orientamenti e diagrammi; questa guida descrive il comportamento disponibile nel codice.

Aggiornamento Mac dell'8 novembre: [campagna dev e fallimenti riproducibili](VALUTAZIONE_MACOS_DEV.md),
[trace Langfuse locali](LANGFUSE_LOCALE.md). L'assemblatore riceve template
validati e schemi completi pertinenti; gli errori delle porte identificano
arco e ingressi consentiti. Questi vincoli migliorano il feedback, senza
garantire che il modello produca sempre un progetto costruibile.

L'[audit dettagliato delle interazioni fra agenti](rapporti/interazioni-agenti-2026-11-08/report.md)
documenta i 16 ruoli, input/output, tool, prompt completi, revisioni e passaggi
reali delle run dev. È disponibile anche in [HTML consultabile](rapporti/interazioni-agenti-2026-11-08/report.html).
L'audit distingue il percorso teorico a tre ruoli da quello di costruzione.
Il report corrente include codice corretto e nuova rivalutazione; lo
[snapshot storico](rapporti/interazioni-agenti-2026-11-08-storico/report.md) rimane separato.
Il [consuntivo delle correzioni](CORREZIONI_PROTOCOLLO_CONSULENTE.md) e il
[registro della campagna dev](valutazioni/rivalutazione-protocollo-2026-11-09/README.md)
distinguono prove offline, nuove chiamate reali e problemi ancora aperti.

Lo [studio completo delle capacità e dei parametri](studi/capacita-specialisti-2026-11-09/README.md)
propone ownership, prompt e tool per ogni dominio. Parte del piano è ora disponibile: [contratti specialisti e compilazione](CONTRATTI_SPECIALISTI_FLOWGRAPH.md). La copertura completa di tutti i parametri resta da implementare. L'esecuzione dei modelli resta quella corrente. Il requisito di raccomandare modelli locali è distinto
dall'implementazione di un adapter locale.

## Progettare prima di costruire

La modalità iniziale **Progetta la pipeline · solo schema teorico** produce
un progetto JSON separato dal Flowgraph eseguibile. Analista, progettista e
revisore esaminano obiettivi, percorso completo dei dati, politiche delle fonti,
necessità dei componenti, alternative e piano di verifica. La revisione teorica
non certifica prestazioni o costruibilità. Il progetto si legge ed esporta
prima di introdurre il compilatore. Questa modalità non prepara risorse,
non esegue benchmark e non abilita la costruzione automatica.

**Flowgraph** è il workflow visuale del frontend; **GraphRAG** è il metodo di
recupero su un grafo di conoscenza. Formati, contratto JSON, criteri e limiti:
[PROGETTO_TEORICO_FLOWGRAPH.md](PROGETTO_TEORICO_FLOWGRAPH.md).
I passaggi seguenti descrivono anche le modalità end-to-end precedenti.

Primo [audit e pilota reale](ANALISI_ERRORI_CONSULENTE.md): le nuove revisioni
teoriche versione 2 richiedono riferimenti a campi realmente presenti; i log
conservano motivo di conclusione, tentativo e impronta del contratto. L'analista
teorico non riceve i nodi del Flowgraph come dati del brief. La qualità semantica
del revisore resta da misurare; l'esistenza dei riferimenti non la certifica.

## Utilizzo

1. Aprire **Consulente** nella barra laterale del workspace Flowgraph.
2. Scegliere **Progetta la pipeline · solo schema teorico** per valutare prima la proposta, oppure una modalità precedente: **Migliora il Flowgraph attuale**, **Crea una pipeline da zero**, **Analizza e spiega il progetto**.
3. Descrivere attività, utenti, risultato atteso e vincoli. Il corpus selezionato e il grafo corrente vengono fotografati nella consulenza.
4. Facoltativamente selezionare un golden dataset e abilitare il confronto delle proposte. Senza confronto, la qualità rimane da verificare.
5. Impostare eventualmente modelli per ruolo e limiti. Avviare la consulenza con il provider già configurato nell'account.
6. Leggere report, scambi tra esperti, critica, verifica e anteprime. Rispondere a eventuali chiarimenti dell'analista.
7. Per una proposta verificata, usare **Crea bozza nel grafo** o **Prepara risorse e crea bozza**, quindi **Apri nel canvas**. Il passaggio conserva la possibilità di annullare la modifica e non attiva automaticamente un nuovo indice.

Le consulenze e i report sono privati dell'account, persistono su disco e si possono scaricare in JSON. Le probabilità di utilità sono stime soggettive **non calibrate**; le metriche sperimentali compaiono separatamente.

## Motore e ruoli

Il coordinamento usa LangGraph Python, con un grafo principale e sottografi di consultazione privati. Le dipendenze sono bloccate in `uv.lock`. Il motore RAG esistente esegue i candidati: il consulente non sostituisce il runtime del canvas.

- L'**analista** definisce gli obiettivi e chiede chiarimenti solo quando necessari.
- Il **coordinatore** assegna incarichi e organizza il lavoro entro vincoli applicati dal codice.
- L'esperto **documenti** riceve statistiche e passaggi con provenienza e può ispezionare il piano di parsing del file originale.
- L'esperto **chunking** produce alternative e può generarne anteprime reali senza attivare un indice.
- Gli esperti **GraphRAG** e **lessicale/vettoriale** partono dopo il chunking, sullo stesso profilo e sullo stesso report. Il supervisore RAG ne integra i risultati.
- Query, risultati/contesto, architetture, prompt/modelli, tool/MCP e memoria sono competenze selezionabili dal coordinatore. Le necessità di memoria e tool rilevate dall'analista ne assicurano l'inclusione.
- L'**assemblatore** produce grafi completi e piani di preparazione tipizzati. **Critico** e **verificatore** hanno invocazioni e contesti separati.

Le analisi iniziali sono proposte provvisorie. Un turno di confronto distribuisce messaggi mirati e riepiloghi dei contributi; il turno successivo permette di aggiornarli. Se serve correggere un candidato, vengono riattivate le competenze indicate dalla revisione e le dipendenze: documenti → chunking → entrambi i RAG/contesto, memoria → query/contesto. L'analista non viene ripetuto per ogni revisione tecnica.

Durante una discussione disponibile vengono aggiunti anche gli esperti destinatari
di messaggi del round corrente che il piano iniziale non aveva assegnato.
La inbox conserva gli ultimi dodici messaggi dello stesso round e profilo, in
ordine di pubblicazione SQLite. Gli eventi di consegna riportano gli ID inclusi
nella chiamata al modello. Non attestano che la domanda sia stata risolta; i
messaggi tardivi del supervisore non avviano automaticamente un nuovo giro.

Il verificatore non riceve direttamente i giudizi dei revisori nel feedback
di revisione. Conserva candidato, validazione e misure disponibili. La separazione
non esclude influenze indirette attraverso i report e il candidato corretto.

La gerarchia documentale aggiuntiva con un supervisore e due sottoagenti separati resta un possibile sviluppo: l'implementazione attuale distingue direttamente documenti e chunking sotto il coordinatore.

## Strumenti e profilo del corpus

Le allowlist sono applicate in `advisor/tools.py`; una richiesta fuori ruolo viene rifiutata prima dell'esecuzione. I contratti validano argomenti, documenti e risorse dell'account. Nessun esperto riceve un tool generico per chiamare URL o eseguire codice arbitrario.

Gli schemi degli argomenti dei tool sono trasmessi integralmente, senza preview
testuali troncate. Il quarto e ultimo turno della consultazione deve concludere:
un'ulteriore richiesta tool viene rifiutata dal backend prima dell'esecuzione.

Il profilo distingue conteggi sul corpus, euristiche e campione semantico. Considera formati, lunghezza, gerarchie, codice, identificativi, tabelle/immagini osservabili e informazioni del parsing. Le entità iniziali sono candidati regex sul campione, non entità semanticamente validate. La precisione OCR resta non disponibile senza una misura. Ogni estratto mantiene documento, versione e intervallo canonico.

Il campione è limitato a otto documenti, con passaggi distribuiti nel testo e fino a 24.000 caratteri. I contesti dei singoli ruoli ricevono proiezioni più piccole; gli approfondimenti avvengono attraverso i tool pertinenti. La copertura è esposta, evitando di presentare il campione come lettura integrale.

Gli strumenti comprendono lettura di passaggi, piani di parsing, anteprime chunking, query classiche/GraphRAG, ispezione dei grafi, prove GraphRAG limitate e configurazioni di memoria. Le definizioni di endpoint e connessioni MCP sono metadati pubblici dell'account, privi di credenziali: gli esperti non invocano quei tool operativi.

Le prove di memoria usano il motore esistente in sessioni separate, con turni sintetici e aspettative dichiarate. Sono controlli funzionali, non punteggi di qualità su un golden dataset conversazionale. Le chat reali non vengono modificate.

## Valutazione

Il confronto opzionale esegue baseline e candidati sulle stesse domande dev con la metrica selezionata: retrieval, copertura nel contesto oppure rubriche del giudice LLM. Il servizio conserva run, score, tempi e costi disponibili. I limiti includono anche preparazioni, embedding, tool di prova, agenti e giudici.

La selezione considera le misure complete e gli eventuali limiti di latenza, costo per domanda e miglioramento minimo impostati nel pannello. Quando un vincolo sperimentale è richiesto, l'assenza di prove o il suo mancato rispetto impediscono di costruire la proposta come verificata. L'effetto rispetto alla baseline viene riportato senza trasformarlo in una garanzia generale. Il limite di domande per split è esplicito; insiemi piccoli producono evidenza limitata.

Il test separato non è incluso nei contesti di analista, coordinatore, esperti, assemblatore, critico o verificatore. La verifica finale del candidato viene svolta dopo la scelta sui dev; il suo esito non rientra automaticamente nel ciclo di progettazione. Il report può mostrare anche un peggioramento.

I benchmark con MCP o endpoint personalizzati operativi sono esclusi: richiedono servizi di prova e una politica specifica. Una nuova operazione di parsing può cambiare gli identificativi dei documenti e invalidare le annotazioni; il confronto viene rifiutato anziché riusare fonti non valide.

## Costruzione deterministica

Il JSON esportato contiene richiesta, obiettivi, profilo, report, messaggi, specifica dei candidati, validazioni e risultati. La specifica tipizzata `Bundle` contiene grafi, risorse e binding; gli altri elementi sono conservati nel rapporto della consulenza.

Il costruttore può preparare nuove versioni di parsing/chunking, embedding e knowledge graph nell'ordine dichiarato. Risolve i riferimenti simbolici, valida parametri e porte, verifica il piano e salva una nuova versione del grafo con layout automatico. Le risorse sperimentali non cambiano l'indice attivo né attivano il knowledge graph. Anche i workspace precedenti, che selezionavano implicitamente l'ultimo indice, conservano la selezione iniziale.

La bozza viene riletta e confrontata con la configurazione compilata. Una prova funzionale senza generazione della risposta verifica il percorso quando non coinvolge tool operativi esterni; l'esito e la run sono nel campo `functional_check`. Per quei tool il controllo strutturale resta disponibile e la prova funzionale è segnata come non eseguita. Questa prova non misura la qualità delle risposte.

Documenti, catalogo, dataset e configurazione degli embedding sono verificati rispetto allo snapshot prima della costruzione. Una capacità assente è dichiarata nel candidato e ne impedisce la costruzione come proposta completa. Il codice non inventa implementazioni o sostituisce silenziosamente parametri.

## Persistenza, arresto e ripresa

Per account vengono creati `advisor.sqlite3` e `advisor-checkpoints.sqlite3` nel workspace privato. Contengono lavori, eventi, budget atomici, risultati delle operazioni e checkpoint. Le credenziali restano nel runtime dell'account, fuori da questi dati.

**Arresta** è cooperativo: impedisce il passaggio alle azioni successive; una richiesta remota già inviata può completarsi. Dopo un riavvio, un lavoro in corso viene indicato come interrotto e si riprende esplicitamente dal pannello, con le impostazioni dell'account corrente. Non è un servizio esterno che avvia da solo il server.

Le operazioni completate sono riutilizzate. Se il processo si ferma dopo l'invio ma prima del salvataggio del risultato, l'esito resta incerto: una ripetizione richiede l'opzione esplicita in **Riprendi consulenza** e può essere conteggiata nuovamente dal provider. I budget prenotati non vengono azzerati. In ripresa i limiti possono essere aumentati.

Nei limiti della consulenza sono configurabili anche **Richieste per domanda o prova** e **Token per domanda o prova**. Valgono per le query di valutazione e per il controllo funzionale della bozza. In ripresa possono soltanto aumentare. Il piano deve rispettare lo stesso limite della prova; aumentarlo è una scelta esplicita, dentro il budget complessivo. Quando è selezionato un golden dataset, la prova funzionale usa un quesito dev rispondibile e conserva il test separato.

L'impronta del catalogo è stabile fra processi; una ripresa non confonde l'ordine interno dei tipi di agente con una modifica dei contratti. Le risposte dell'assemblatore sono controllate su parametri, porte e binding prima di essere accettate. Il log espone gli output da correggere e il motivo dell'ultimo errore.

## API

| Metodo | Percorso | Funzione |
| --- | --- | --- |
| GET | `/api/advisor/catalog` | Ruoli e strumenti assegnati |
| GET / POST | `/api/advisor/jobs` | Storico / avvio |
| GET | `/api/advisor/jobs/{id}?after=0` | Stato, report ed eventi incrementali |
| POST | `/api/advisor/jobs/{id}/cancel` | Arresto cooperativo |
| POST | `/api/advisor/jobs/{id}/resume` | Chiarimento o ripresa dal checkpoint |
| POST | `/api/advisor/jobs/{id}/build` | Costruzione del candidato verificato |
| GET | `/api/advisor/jobs/{id}/export` | Esportazione JSON privata |

Default iniziali: 64 richieste, 1.500.000 token stimati, 64 chiamate agli strumenti, due round e due candidati. Confronti e preparazioni sono opzionali. Le richieste simultanee prenotano il budget in una transazione SQLite; i token sono stime conservative, non un tetto esatto in euro.

## Verifiche ripetibili

`tests/test_advisor.py` copre il flusso LangGraph, dipendenza chunking→RAG, messaggi, checkpoint con chiarimenti, budget concorrenti, ripresa, permessi, isolamento account/dev/test, memoria di prova, preparazioni senza attivazione, recupero da risposte non conformi e vincoli sperimentali. I modelli simulati sono confinati ai test. La produzione usa il provider configurato.

Prova con il provider reale il 3 novembre 2026, su due brevi documenti pubblici/sintetici: `qwen/qwen3.7-flash`, dieci richieste, 0,00255402 USD riportati. Analisi, progetto, critica e verifica completati; nuova bozza compilata, salvata e riletta con prova funzionale superata. Nessun embedding, knowledge graph o tool operativo esterno richiesto. È una verifica di integrazione, non un benchmark della qualità su documenti dell'utente.

La verifica browser copre desktop/mobile, golden dataset, report, creazione e riapertura nel canvas, undo, persistenza e download. I dettagli dell'ultima suite completa sono in [STATO.md](STATO.md).

La [valutazione su Novera sintetico del 7 novembre](VALUTAZIONE_CONSULENTE_SINTETICA.md) comprende dati, due serie reali di tre scenari, prove aggiuntive e giudizio sulle soluzioni. Non tutte le proposte hanno superato la prova: i risultati negativi restano consultabili.
