# Valutazione del consulente su dati sintetici

7 novembre 2026. Modello reale: `qwen/qwen3.7-flash` tramite OpenRouter. La [versione HTML](valutazioni/consulente-sintetico-v2/rapporto.html) si apre con un doppio clic; [risultati aggregati](valutazioni/consulente-sintetico-v2/assessment.json), [dataset e istruzioni](../data/synthetic-advisor-v1/README.md).

Il consulente costruisce una pipeline semplice funzionante e una pipeline conversazionale con memoria funzionante sulle prove contestuali. La proposta GraphRAG non supera la costruzione del grafo. La proposta conversazionale fallisce su un caso senza risposta e sul calcolo puro. La disponibilità degli esperti e dei controlli automatici non garantisce che le scelte degli agenti siano corrette o convenienti.

## Dataset e protocollo

Il corpus Novera contiene **16 Markdown fittizi**, **64 domande** e due conversazioni a due turni. Split: **32 dev / 32 test**, con 30 domande rispondibili e due non rispondibili per split. Le 60 domande rispondibili hanno riferimenti letterali univoci al testo canonico; otto richiedono due fonti. Gli hash dei file, i riferimenti e l'oracolo supplementare sono versionati. Nessun dato privato è stato utilizzato.

Sono presenti runbook, parametri, codice, tabelle, ownership, dipendenze, policy correnti e archiviate, un glossario e un contenuto di test con istruzioni non affidabili. L'importazione usa le API reali di Golden dataset. Gli indici sperimentali restano in workspace isolati sotto `.cache/advisor-evaluation-v1` e `v2`.

Tre scenari:

1. **Creazione:** pipeline stateless con risposte citate e astensione. Il budget viene prima esaurito intenzionalmente a otto richieste; una nuova istanza dell'API riprende il lavoro dal checkpoint.
2. **Miglioramento:** pipeline iniziale con top-k 1 e contesto 128 token. Richiesto il confronto fra miglioramento lessicale e GraphRAG, con un knowledge graph locale disponibile. Il grafo di prova usa co-occorrenze, che non rappresentano relazioni semanticamente validate.
3. **Memoria e strumenti:** mantenere il servizio menzionato nel turno precedente, isolare le sessioni e utilizzare ricerca e calcolatrice incorporate.

Il percorso esegue API → LangGraph → esperti → assemblatore → critica/verifica → preparazione/costruzione → salvataggio/rilettura → query reali. Le prove aggiuntive controllano input non validi, annullamento mentre il lavoro è in coda, isolamento di lavori/esportazioni fra account, invariabilità dell'indice attivo e corrispondenza del grafo salvato. Il browser è stato verificato su desktop e mobile, inclusi i nuovi limiti per domanda/prova, esportazione, apertura del grafo e persistenza.

Il golden dato ai progettisti contiene soltanto esempi dev. La verifica registra **zero passaggi delle domande test ai progettisti**. I confronti interni usano fino a otto domande per split. All'esterno del ciclo di progettazione sono stati misurati 32 casi di retrieval per configurazione nello scenario semplice e otto risposte per configurazione nei due scenari eseguibili. Le quattro risposte conversazionali e il calcolo sono prove aggiuntive.

## Risultati e giudizio sulle proposte

| Scenario | Costruzione finale | Baseline: risposte concluse | Proposta: risposte concluse | Giudizio |
| --- | --- | --- | --- | --- |
| Creazione semplice | Superata | 7/8 | 8/8 | Promossa per semplicità; nessun miglioramento del retrieval dimostrato |
| Miglioramento / GraphRAG | Non superata | Non confrontabile con la proposta | Grafo non valido | Bocciata nella prova |
| Agente con memoria | Superata dopo aumento esplicito del budget e correzione della prova funzionale | 8/8 | 7/8 | Promossa per la memoria, incompleta per astensione e calcolo |

**Pipeline semplice.** La proposta mantiene `query → retrieve BM25 → context → generate`, con indice collegato, top-k 5 e contesto di 2.400 token. Evidence Recall@5 e copertura delle evidenze nel contesto sono **1,00 sui 30 test rispondibili**, per la proposta e per la baseline. MRR è 0,80 e nDCG 0,8607, sempre alla pari. Le due domande senza risposta non entrano nel recall. Le otto risposte della proposta rispettano i riferimenti attesi; il caso senza risposta produce astensione. La baseline ha un errore di JSON/citazioni proprio sul caso senza risposta. È un episodio di una singola replica, non una dimostrazione di superiorità: l'architettura è quasi la stessa e il recupero è identico. La scelta di conservare una soluzione semplice è appropriata.

**GraphRAG.** L'assemblatore propone una combinazione `graph_agent`, `graph_retrieve`, BM25 e fusione. Nei quattro tentativi restano parametri o collegamenti non validi, per esempio `seed_mode` e `traversal` applicati al pianificatore invece delle sue politiche ammesse, oppure un binding della risorsa base al nodo GraphRAG. I controlli impediscono di costruire il grafo. Non è stata prodotta una proposta BM25 migliorata e valida da confrontare con quella GraphRAG. La soluzione non soddisfa l'obiettivo; non si può attribuirle un beneficio misurato. La presenza di entità e dipendenze nel corpus ha orientato troppo la scelta prima di un confronto eseguibile.

**Memoria e strumenti.** La proposta usa `agent_loop`, ricerca e calcolatrice, con memoria `window`. Passano **4/4 turni**, inclusi i riferimenti «quel servizio» e due sessioni separate Aster/Boreal. I sette quesiti fattuali del campione ricevono risposte corrette con citazioni valide. Il quesito non rispondibile viene rifiutato con errore, invece di concludersi con astensione; anche `173 + 289` non restituisce una risposta accettata. L'errore è «Questa risposta dell'agente richiede citazioni del corpus»: `require_sources=True` è globale, mentre una risposta aritmetica non richiede una fonte documentale. La traccia del loop fallito non consente di concludere dal solo elenco finale dei tool se il worker abbia completato la chiamata alla calcolatrice.

Il tempo medio osservato della proposta con memoria è **4.130 ms** contro **1.373 ms** della baseline nello stesso campione, circa tre volte. La maggiore complessità ha utilità per i riferimenti conversazionali verificati, ma non migliora le domande fattuali; il loop agente/revisore andrebbe giustificato rispetto a un ReAct o a rewrite + retrieval più semplici. La soluzione è parziale, pur avendo superato critico e verificatore interni.

### Come leggere i punteggi

Le risposte sono controllate con riferimenti e citazioni, verifiche lessicali conservative e un giudice LLM invocato separatamente. Il generatore e il giudice appartengono alla stessa famiglia: esiste un possibile bias condiviso. I punteggi LLM non sostituiscono il controllo degli errori.

La media di correttezza LLM sui punteggi disponibili è 1,00, ma **non equivale a 100% su tutti i tentativi**: gli errori di generazione non hanno un voto. Inoltre il giudice ha restituito `null` per una corretta astensione della baseline nello scenario memoria. Il rapporto conserva i valori originali, espone la copertura del giudice e conta tutti gli otto tentativi nella tabella. `correctness_all_attempts` nell'aggregazione è una misura conservativa con voti mancanti trattati come zero; `reference_checks_all_attempts` è il controllo supplementare sui riferimenti, comprese le astensioni. I due valori non sono intercambiabili.

## Problemi trovati e correzioni apportate

- L'assemblatore inventava parametri come `system_prompt` nel nodo `generate`. I nomi ammessi sono ora espliciti e il grafo è validato già nella risposta strutturata dell'assemblatore. I binding vengono controllati prima di accettare quella risposta.
- Il critico confondeva il nodo Contesto con una seconda ricerca e ignorava le istruzioni fisse di grounding/astensione del generatore. Questi comportamenti del motore sono ora espliciti nel contesto dei revisori.
- Gli errori di risposta erano visibili soltanto come «limite di passi raggiunto». Il log espone ora la risposta da correggere e conserva l'ultimo errore utile.
- L'ordine di cinque tipi di agente nel catalogo dipendeva dal processo Python: una ripresa poteva vedere un falso «Catalogo modificato». L'impronta è ora canonica; le vecchie impronte sono accettate solo se differiscono per la permutazione di quelle esatte voci, con contenuti invariati. Una modifica reale del contratto resta bloccante.
- I limiti per singola query/prova non erano modificabili dal pannello o in ripresa. Ora sono esposti e possono soltanto aumentare durante una ripresa; il piano di costruzione usa lo stesso limite della prova funzionale.
- Una domanda generica poco recuperabile poteva far fallire la prova funzionale di un agente. Quando c'è un golden dataset, il controllo usa un quesito **dev rispondibile**, senza leggere il test.
- Lo script di valutazione iniziale usava la risposta pubblica dell'API, che omette il contesto completo. La valutazione legge ora la run effettivamente persistita. Questo errore dello strumento di prova è distinto dagli errori delle proposte.

La **prima serie**, conservata in [v1](valutazioni/consulente-sintetico-v1/summary.json), ha tre proposte non completate. La **seconda serie**, con correzioni, conserva le due costruzioni riuscite e la proposta GraphRAG non valida. Le riprese dopo le correzioni di infrastruttura riutilizzano proposte e operazioni salvate. Non sono sei repliche statistiche indipendenti del codice finale e non vengono presentate come una percentuale di affidabilità generale.

## Evidenze, costi e limiti

**365 test automatici superati**, più tre verifiche mirate finali su prova funzionale, risorse e isolamento dev/test. Build TypeScript/Vite e Ruff superati. QA browser desktop/mobile superata senza errori JavaScript. I modelli simulati sono confinati ai test automatici e alla QA browser; le serie di valutazione descritte usano il provider reale.

Complessivamente **257 richieste reali** e **0,061733106 USD riportati**, comprese prima serie, riprese, risposte e giudizi. Le credenziali non compaiono negli artefatti. Gli endpoint personalizzati e gli MCP operativi non sono stati invocati.

Il dataset è piccolo, artificiale e non revisionato da esperti umani. Le domande condividono i documenti fra split; non misura la generalizzazione a un corpus nuovo. Alcuni dati tabellari compaiono anche in prosa: la categoria non è una prova isolata dell'interpretazione delle tabelle. Questa campagna non misura OCR, scansioni o immagini, qualità di estrazione semantica del knowledge graph, endpoint personalizzati o MCP operativi. Le probabilità di utilità degli esperti restano non calibrate. I tempi sono osservazioni locali di singole prove, con cache e riprese, non un benchmark prestazionale.

Le priorità che ricavo dalla prova sono: costruzione assistita da template e contratti più vincolanti per i grafi complessi; confronto eseguibile BM25/GraphRAG prima della scelta; scenari di astensione e calcolo nel controllo del progetto; configurazioni di citazione coerenti con i diversi tipi di risposta; valutazione della necessità del loop prima di aggiungerlo. Queste sono indicazioni successive, non correzioni già implementate dell'intera qualità agentica.

Riproduzione e artefatti:

```powershell
.venv\Scripts\python.exe scripts\build_advisor_dataset.py
.venv\Scripts\python.exe scripts\evaluate_advisor.py
.venv\Scripts\python.exe scripts\evaluate_advisor.py --live --workspace .cache\mia-replica --output documentazione\valutazioni\mia-replica
.venv\Scripts\python.exe scripts\report_advisor_evaluation.py
```

Per ogni scenario sono conservati `consultation.json`, `result.json`, grafi costruiti dove disponibili e `model-proposals.json`, che comprende i tentativi rifiutati. `provider-calls.json` conserva consumi e identificativi degli input senza le credenziali. `--reuse-jobs` riutilizza le consulenze per completare le misurazioni; non trasforma un progetto GraphRAG non valido in una proposta approvata.
