# AI Studio — Esecuzione Locale Completa su FlowGraph & Auto-Tune Intelligente degli Iperparametri

Status: resolved

## Problem Statement

1. **Gap residui nell'esecuzione 100% locale su FlowGraph:** Sebbene l'esecuzione a runtime dei 25 tipi di nodo query supporti profili AI locali (es. Ollama o endpoint OpenAI-compatible), il percorso completo verso un setup completamente privo di OpenRouter presenta tre attriti reali:
   - La validazione dei grafi, il preflight delle esecuzioni, la pianificazione degli esperimenti, la pianificazione GraphRAG e il semantic chunking risolvono ancora la configurazione degli embedding dalle sole variabili d'ambiente invece che dal registro profili del workspace, facendo risultare non pronti gli indici vettoriali locali.
   - La valutazione tramite LLM-as-a-Judge dipende ancora esclusivamente dalla configurazione OpenRouter d'ambiente, bloccando in locale puro l'ottimizzazione sulle metriche giudicate (`faithfulness`, `answer_relevance`, `answer_correctness`).
   - L'abilitazione del pulsante di esecuzione nel workbench guarda solo al provider di default del workspace, bloccando grafi che dichiarano override locali sui singoli nodi.
2. **Motore esperimenti poco accessibile e lento in locale:** L'ottimizzatore esistente fa grid search cartesiana pura solo su una topologia fissa, richiede l'inserimento manuale di array JSON grezzi, non ha potatura né cache persistente tra esperimenti (rendendo uno sweep su Ollama locale lungo ore), ignora latenza e costi nella scelta del vincitore e resta nascosto in una scheda secondaria del dock inferiore.

## Solution

Portare FlowGraph alla piena parità **100% locale** ed evolvere il motore esperimenti in un sistema di **Auto-Tune intelligente**:

1. **Parità 100% locale su embedding, validazione, preflight e Judge:** Risoluzione coerente della configurazione embedding dal registro profili del workspace ovunque (inclusi validazione FlowGraph, preflight run, `graph_agent`, GraphRAG, esperimenti e semantic chunking), LLM-as-a-Judge agganciato al provider di generazione del workspace con override opzionale per l'esperimento e abilitazione Run guidata dall'effettiva eseguibilità del grafo calcolata nodo per nodo.
2. **Ricerca parametrica e strutturale unificata:** Affiancare agli assi parametrici sui nodi attivi due meccanismi strutturali complementari: toggle `ON/OFF` sui nodi opzionali pass-through (`hyde`, `multi_query`, `rerank`, `mmr`, `rewrite`) con ricablaggio automatico degli archi e skip degli assi figli quando il nodo è `OFF`, e una modalità dedicata al confronto diretto tra `2–5` grafi salvati sullo stesso Golden Dataset.
3. **Brute force smart a 2 fasi + cache persistente sequenziale:** Esecuzione sequenziale per non saturare GPU/RAM locali e mantenere latenze realistiche, accelerata da una cache persistente per workspace con firma completa dei provider/modelli risolti e da una potatura deterministica a 2 fasi sopra soglia (con opzione per forzare la brute force esaustiva al 100%).
4. **Qualità guidata da vincoli hard & frontiera di Pareto:** Selezione del vincitore basata su una metrica primaria filtrata da vincoli opzionali su latenza media, costo medio e tasso errori; quando nessuna variante rispetta i vincoli il vincitore resta assente (`best = None`), ma tutte le configurazioni restano ispezionabili con badge Pareto e applicabili manualmente sul canvas (con conferma leggera in caso di modifiche intercorse).
5. **Esperienza Auto-Tune guidata nella toolbar di FlowGraph:** Apertura diretta da un pulsante primario **Auto-Tune** con scelta di preset (`Veloce`, `Bilanciato`, `Approfondito`), controlli visuali per gli assi proposti in base alla composizione del grafo e mantenimento della configurazione manuale completa come modalità Avanzata.

## User Stories

### Track 1 — Esecuzione Locale Completa su FlowGraph & LLM-as-a-Judge

1. Come utente privacy-first, voglio che la validazione e il preflight di FlowGraph leggano il profilo Embedding configurato nelle Impostazioni del workspace, così da poter eseguire pipeline `dense`, `hybrid`, `mmr` e GraphRAG vettoriali al 100% offline con Ollama.
2. Come utente che usa GraphRAG o semantic chunking in locale, voglio che anche `graph_agent`, la preparazione vettoriale GraphRAG e il semantic chunking utilizzino il profilo Embedding del workspace, così da non incontrare errori o mismatch di dimensionalità rispetto all'indice semantico.
3. Come utente offline, voglio lanciare valutazioni LLM-as-a-Judge (`faithfulness`, `answer_relevance`, `answer_correctness`) usando automaticamente il profilo Chat/Generazione del workspace, così da valutare e ottimizzare la qualità delle risposte senza chiave OpenRouter.
4. Come sperimentatore che confronta più modelli LLM di generazione, voglio poter fissare `judge_provider_id` e `judge_model` a livello di esperimento, così da mantenere un giudice costante ed evitare bias di autovalutazione.
5. Come progettista di workflow ibridi, voglio che il pulsante Esegui di FlowGraph si basi sull'effettiva eseguibilità calcolata del grafo (`can_run`) anziché sul solo provider di default globale, così da eseguire grafi i cui nodi usano override locali specifici.
6. Come utente di tool locali, voglio che `python_tools` e server MCP `stdio` restino protetti da opt-in esplicito di piattaforma per sicurezza, ricevendo però nell'interfaccia un messaggio chiaro su come abilitarli quando servono.

### Track 2 — Varianti Strutturali, Rewiring & Confronto Multi-Grafo

7. Come progettista RAG, voglio includere nell'Auto-Tune l'accensione/spegnimento (`ON/OFF`) di stadi opzionali pass-through già presenti nel mio grafo (`hyde`, `multi_query`, `rerank`, `mmr`, `rewrite`), così da scoprire se uno stadio migliora davvero i risultati o aggiunge solo latenza.
8. Come utente che applica una variante in cui uno stadio opzionale è `OFF`, voglio che il grafo risultante rimuova il nodo disattivato e ricolleghi direttamente ingresso e uscita compatibili, così da ottenere un FlowGraph pulito ed eseguibile subito.
9. Come utente che ottimizza contemporaneamente struttura e parametri, voglio che gli assi relativi ai parametri interni di un nodo impostato su `OFF` vengano saltati automaticamente durante la generazione delle combinazioni, così da non sprecare varianti e tempo di calcolo in configurazioni duplicate.
10. Come architetto di pipeline, voglio una modalità **"Confronta grafi salvati"** per valutare da `2` a `5` grafi salvati diversi (es. RAG classico vs GraphRAG vs Agente ReAct) sullo stesso Golden Dataset e sullo stesso indice attivo, così da scegliere l'architettura migliore prima del fine-tuning.
11. Come utente senza Golden Dataset pronto, voglio vedere un avviso guidato chiaro con accesso diretto alla creazione o importazione di un Golden Dataset, così da capire subito cosa serve per sbloccare Auto-Tune.

### Track 3 — Potatura a 2 Fasi & Cache Persistente dei Trial

12. Come utente con modelli locali, voglio che gli esperimenti vengano eseguiti in modo sequenziale (un trial alla volta), così da non saturare VRAM/RAM della macchina locale e ottenere misure di latenza realistiche.
13. Come utente iterativo, voglio che il risultato di ogni singolo trial sia salvato in una cache persistente del workspace legata a hash semantico del grafo, indice, domanda, flag generazione e firma reale dei provider/modelli risolti, così da riutilizzare istantaneamente i trial già eseguiti in esperimenti successivi.
14. Come utente che ha cambiato modello locale dietro lo stesso profilo di default (es. su Ollama), voglio che la cache si invalidi automaticamente grazie alla firma effettiva di `provider_id`, `base_url` e `model`, così da non ottenere falsi cache-hit.
15. Come utente che vuole verificare modifiche sul runtime o sulle latenze reali, voglio un'opzione esplicita **"Ignora cache"** prima di avviare l'esperimento, così da forzare l'esecuzione pulita di tutti i trial.
16. Come utente che lancia ricerche ampie sopra la soglia, voglio che il sistema applichi automaticamente la potatura a 2 fasi (screening veloce su sottoinsieme deterministico del split `dev`, promozione di `baseline` e top-K finalisti su tutto `dev` e verifica su `test`), così da ridurre drasticamente i tempi di esecuzione.
17. Come utente che ottimizza solo nodi retrieval/chunking con obiettivo LLM-as-a-judge, voglio che la Fase 1 di screening usi gratuitamente `evidence_recall_at_5` sui candidati retrieval prima di promuovere i finalisti alla valutazione LLM completa, così da risparmiare chiamate al modello.
18. Come utente che desidera la massima garanzia statistica su griglie gestibili, voglio un'opzione esplicita **"Brute force esaustiva (100%)"** che disattiva la potatura a 2 fasi e valuta tutte le combinazioni sull'intero dataset `dev`.

### Track 4 — Vincoli Hard, Frontiera di Pareto & Applicazione Flessibile

19. Come team che ha requisiti operativi stringenti, voglio impostare vincoli opzionali su latenza media massima (`max_mean_ms`), costo massimo per esecuzione (`max_cost_usd`) ed error rate massimo, così da eleggere vincitore solo una configurazione compatibile con la produzione.
20. Come utente i cui vincoli hanno escluso tutte le varianti provate, voglio che il sistema non proponga alcun vincitore automatico (`best = None`) ma mostri chiaramente quale vincolo ha filtrato i candidati, così da poter rivedere i compromessi invece di applicare una soluzione fuori soglia.
21. Come decisore tecnico, voglio vedere nella classifica i badge **Pareto** sulle varianti non dominate lungo qualità, latenza e costo e avere su ogni riga completata il pulsante **"Applica questa variante"**, così da poter scegliere manualmente anche il miglior compromesso veloce.
22. Come utente che continua a rifinire il canvas mentre un esperimento lungo termina, voglio poter applicare qualsiasi variante completata al FlowGraph anche se la bozza locale è cambiata, ricevendo una conferma chiara prima di sovrascrivere la bozza corrente (in modo comunque annullabile con Undo).

### Track 5 — Esperienza Guidata Auto-Tune & Preset

23. Come utente del workbench, voglio un pulsante primario **Auto-Tune** nella toolbar di FlowGraph che apra il pannello di ottimizzazione sul grafo corrente, così da scoprire e lanciare facilmente la ricerca senza cercarla nei tab inferiori.
24. Come utente che non vuole scrivere JSON a mano, voglio tre preset chiari (`Veloce`, `Bilanciato`, `Approfondito`) con controlli visuali (chip, selettori, range numerici) generati automaticamente dai nodi del mio grafo — suggerendo `chunking.*` solo su grafi puramente BM25 e invece gli indici compatibili del corpus su grafi `dense`, `hybrid`, `mmr` o GraphRAG — restando libero di passare alla modalità **Avanzata** per controllo manuale completo.

## Implementation Decisions

1. **Risoluzione unificata dei provider locali nel backend:**
   - Ogni punto di validazione FlowGraph, preflight esecuzione, pianificazione esperimenti, planner GraphRAG, preparazione vettoriale GraphRAG e semantic chunking deve risolvere la configurazione di embedding tramite il resolver di store/workspace con fallback trasparente alle variabili d'ambiente quando il registro non definisce override.
   - Il sottosistema di giudizio LLM deve risolvere il profilo `generation` del workspace come default, accettando opzionalmente una coppia `judge_provider_id` / `judge_model` passata dalla richiesta dell'esperimento. Le risposte di giudizio persistono anche i riferimenti del giudice effettivo utilizzato.
   - Il controllo di eseguibilità nell'interfaccia FlowGraph deve autorizzare l'avvio della run quando il piano calcolato dal backend (`can_run`) è positivo, anche se il provider globale predefinito non è configurato ma i singoli nodi hanno override locali validi. L'esecuzione di sottoprocessi locali (Python tool e MCP stdio) rimane dietro flag di opt-in di piattaforma con messaggio esplicativo dedicato.

2. **Contratto esteso per varianti strutturali e multi-grafo:**
   - Il modello di richiesta degli esperimenti supporta due modalità esplicite e mutuamente chiare:
     - **Ottimizzazione su grafo singolo**: mantiene gli assi parametrici su dot-path dei nodi attivi, estesi con una lista opzionale di **toggle strutturali pass-through** sui nodi opzionali compatibili presenti nel grafo (`hyde`, `multi_query`, `rerank`, `mmr`, `rewrite`).
     - **Confronto multi-grafo**: accetta da `2` a `5` grafi salvati (con identificativo/nome e struttura `Graph` completa), utilizzando il primo come baseline e valutandoli così come sono senza applicare assi incrociati tra topologie eterogenee.
   - Durante l'espansione del prodotto cartesiano su grafo singolo:
     - La variante `OFF` di un nodo pass-through rimuove quel nodo e ricollega gli archi compatibili di ingresso/uscita; i toggle disattivati saltano automaticamente qualsiasi asse parametrico puntato su quel `node_id` prima della deduplicazione tramite hash semantico del grafo.
     - Tutte le varianti generate mantengono la validazione stretta sullo schema del grafo e delle configurazioni nodo esistenti; `GenerateConfig` resta invariato senza nuovi campi di generazione.

3. **Algoritmo di esecuzione sequenziale, cache persistente e potatura a 2 fasi:**
   - L'esecuzione degli esperimenti resta strettamente sequenziale (un trial per volta) per preservare l'affidabilità delle metriche di latenza `mean_ms` ed evitare saturazione di GPU/RAM locali.
   - Viene introdotta una **cache persistente per workspace** per i risultati di singolo trial (retrieval, risposta generata, giudizio, latenza e costo) indicizzata dall'impronta deterministica di: `graph_semantic_hash`, `index_id`, `question_id`, flag `generate`, obiettivo/rubrica e **firma effettiva dei provider/modelli risolti** (coppia `provider_id`, `base_url`, `model` per generazione, embedding e judge). Una richiesta può passare un flag `ignore_cache` (default `false`) per saltare la lettura dalla cache pur aggiornandola al termine.
   - Politica di esecuzione a 2 fasi:
     - Attivazione automatica quando la modalità non è forzata a brute force esaustiva (`exhaustive: false`) e il numero di varianti supera la soglia (`> 12` varianti o `> 120` run stimate su dev pieno), con disattivazione esplicita tramite toggle `exhaustive: true`.
     - **Fase 1 (Screening)**: seleziona un sottoinsieme deterministico e riproducibile dello split `dev` (~30% delle domande, minimo `5`, massimo `10`). Quando l'obiettivo richiede LLM-as-a-judge ma le varianti differiscono solo per parametri di retrieval/chunking/struttura pre-generazione (senza cambiare generazione o judge), la Fase 1 valuta `evidence_recall_at_5` senza generare né invocare il giudice.
     - **Fase 2 (Finalisti)**: promuove sempre la `baseline` più i top-K migliori dallo screening (`K = 5` in `Bilanciato`, `K = 8` in `Approfondito`, o valore configurabile nel contratto) sull'intero split `dev` con l'obiettivo scelto, quindi valida vincitore e baseline sull'eventuale split `test` holdout.

4. **Suggerimento automatico assi & Preset Auto-Tune:**
   - Un endpoint/pianificatore dedicato di suggerimento ispeziona il grafo corrente, il tipo di retrieval prevalente e gli indici disponibili sul medesimo corpus per proporre i parametri modificabili e i preset senza JSON manuale:
     - Preset **Veloce**: budget massimo `12` varianti, soli parametri core (`top_k`, `mode`/pesi ibridi, `rerank.top_k`, `context_tokens`), nessun toggle strutturale, valutazione diretta (no potatura).
     - Preset **Bilanciato** *(default)*: budget massimo `36` varianti, parametri core + toggle `ON/OFF` dei nodi pass-through presenti nel grafo, potatura a 2 fasi (Fase 1 ~30% `dev` min 5 max 10 → Fase 2 baseline + top-5).
     - Preset **Approfondito**: budget massimo `96` varianti, griglia estesa su nodi attivi (inclusi parametri di `graph_retrieve` e nodi agente ove presenti) + toggle strutturali, potatura a 2 fasi (Fase 2 baseline + top-8), con opzione esplicita per forzare brute force al 100%.
   - La generazione di suggerimenti propone assi `chunking.*` **esclusivamente** se la pipeline usa solo retrieval lessicale (`bm25`); in presenza di `dense`, `hybrid`, `mmr` o `graph_retrieve`, propone invece di variare `index_ref.index_id` tra gli indici compatibili già costruiti sullo stesso corpus.

5. **Vincoli hard, Frontiera di Pareto & Applicazione Flessibile:**
   - La richiesta dell'esperimento accetta vincoli opzionali di qualità/produzione: `max_mean_ms` (latenza media massima in ms), `max_cost_usd` (costo massimo stimato per run/esperimento secondo la stessa unità di riepilogo) e `max_error_rate` (default `0.0`).
   - Il ranking valuta prima l'ammissibilità rispetto a tutti i vincoli impostati e all'integrità di completamento: se nessuna variante soddisfa i vincoli, il risultato imposta `best = None` ed espone in modo esplicito il riepilogo delle esclusioni per ciascun vincolo.
   - Tutte le varianti complete vengono annotate con un flag di non-dominanza sulla **frontiera di Pareto** rispetto a `(score desc, mean_ms asc, cost_usd asc)`.
   - L'endpoint di applicazione della raccomandazione viene generalizzato per accettare un `variant_id` opzionale (default: `best` se presente); restituisce comunque il grafo risultante (preservando il `layout` del grafo di partenza o quello del grafo scelto nel confronto multi-grafo) insieme a un indicatore se il grafo corrente del canvas differisce dall'originale dell'esperimento, così da consentire al frontend una conferma leggera invece di bloccare con HTTP `409`.

6. **Superficie UI & Accessibilità Auto-Tune:**
   - La toolbar principale di FlowGraph espone un pulsante primario **Auto-Tune** (tradotto `IT / EN` secondo le preferenze UI).
   - Il pannello **Auto-Tune** offre due viste chiare: **Guidata** (scelta modalità Ottimizza grafo vs Confronta grafi salvati, selettore Golden Dataset o CTA guidata se assente, obiettivo, preset Veloce/Bilanciato/Approfondito, vincoli opzionali, editor visuale a chip/slider dei parametri proposti e stima varianti/cache/tempo) e **Avanzata** (controllo completo sugli assi e valori custom).
   - I risultati evidenziano il vincitore o la motivazione dell'assenza di vincitore per vincoli, i risparmi da cache e potatura, i badge **Pareto** in tabella e il pulsante **"Applica questa variante"** su ogni riga completata (oltre ad **"Apri run"** per ispezionare singoli trial nel Playground).

## Testing Decisions

- **Qualità dei test:** Tutti i test devono verificare esclusivamente il comportamento osservabile dall'esterno (risposte HTTP, stato persistito dei grafi/esperimenti, risultati di esecuzione, cache hit/miss effettivi, comportamento UI e grafo applicato sul canvas), evitando assertion su helper privati interni o dettagli di implementazione.
- **Seam 1 — Backend HTTP API (`TestClient` FastAPI + `provider_transport` locale simulato):**
  - Eseguire l'intero flusso con `OPENROUTER_API_KEY` assente dall'ambiente e profili AI locali (Ollama-like) configurati via API dei profili provider + `httpx.MockTransport` collegato allo stato dell'app.
  - Verificare: indicizzazione semantica locale → validazione FlowGraph e `can_run` positiva su nodi `dense`/`hybrid`/`mmr`/`graph_retrieve` e override per nodo → esecuzione reale FlowGraph e persistenza run/artefatti → giudizio LLM-as-a-judge locale con e senza override `judge_provider_id`/`judge_model`.
  - Verificare il motore Auto-Tune attraverso gli endpoint pianificazione, avvio, polling dettaglio e applicazione variante: rewiring pass-through `ON/OFF` e skip assi figli, confronto multi-grafo, riduzione run e promozione top-K nella potatura a 2 fasi vs modalità esaustiva, hit di cache persistente e invalidazione automatica al cambio modello/provider o con `ignore_cache`, esclusione varianti fuori vincoli hard (`best = None`), calcolo badge Pareto e applicazione manuale di qualunque variante completata.
  - *Prior art nel codebase:* le suite di integrazione HTTP già presenti per provider AI locali, FlowGraph composable, GraphRAG ed esperimenti usano questo esatto schema con `TestClient` e `app.state.provider_transport`.
- **Seam 2 — Frontend Unit (Vitest) + End-to-End Browser (Playwright):**
  - **Vitest:** verificare la logica client-side di costruzione richieste preset Auto-Tune (`Veloce`/`Bilanciato`/`Approfondito`), controlli visuali, gestione conferma drift su canvas modificato e stato `best = None`.
  - **Playwright E2E:** estendere la suite workbench reale con browser headless e backend locale per aprire **Auto-Tune** dalla toolbar di FlowGraph, lanciare uno sweep su dataset/indice locali (incluso un secondo lancio che verifica i cache hit), verificare la tabella con badge **Pareto**, applicare una variante sul canvas verificandone il caricamento, mantenendo `0` errori console/pagina e `0` chiamate esterne verso OpenRouter.
  - *Prior art nel codebase:* i test Vitest per navigation/technicalExport/uiPreferences e lo script end-to-end Playwright del workbench.

## Out of Scope

- **Unified Project CLI:** Sottocomandi da terminale completi per esperimenti, FlowGraph ed ecosistema completo del progetto (tracciato in `ROADMAP.md` e nella Milestone GitHub #1).
- **Generazione automatica di Golden Dataset sintetici via LLM:** Rimandata a una specifica dedicata con workflow esplicito di revisione umana.
- **Estensione dello schema `GenerateConfig`:** Aggiunta di nuovi campi come `temperature` o `system_prompt` custom sul nodo di generazione.
- **Rebuild live di parsing, vettori densi o GraphRAG dentro uno sweep:** Gli esperimenti confrontano parametri runtime, chunking lessicale (`bm25`) e indici pre-costruiti compatibili senza ricostruire automaticamente pipeline pesanti di indicizzazione.
- **Esecuzione parallela dei trial di esperimento:** Esecuzione mantenuta rigorosamente sequenziale per stabilità delle risorse locali e misurazione pulita delle latenze.
- **Modifiche al sottosistema Advisor:** Resta interamente isolato e invariato.

## Further Notes

- Le iniziative future deliberate durante il design (CLI unificata di progetto, dataset sintetici, estensione `GenerateConfig`, sweep su build/parsing) sono documentate nella roadmap di progetto e collegate alla Milestone GitHub #1.
- Nessuna modifica va apportata ai moduli del sottosistema Advisor.
