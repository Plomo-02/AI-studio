# Agent Graph: scelta dinamica della ricerca

Agent Graph è un pianificatore GraphRAG a singola decisione. Riceve la domanda originale e un catalogo limitato della struttura del grafo, sceglie una configurazione e la passa al nodo GraphRAG. Una domanda specifica può quindi usare ricerca locale, mentre una domanda generale può usare le comunità senza modificare la pipeline salvata.

È una scelta proposta da un modello e verificata dal backend, non una garanzia di strategia ottimale. In questa versione non osserva i risultati per ripianificare e non esegue tentativi ripetuti.

## Uso dal frontend

Nella scheda **GraphRAG**, attivare **Agent Graph · scegli la ricerca per ogni domanda**. Impostare le scelte consentite e i limiti, poi eseguire la domanda. **Genera risposta** controlla soltanto l'ultimo nodo: anche lasciandolo disattivato l'agente può effettuare la sua chiamata e la ricerca può richiedere embedding.

Nel canvas **Grafi** si può scegliere il template **Agent Graph · GraphRAG adattivo**, oppure inserire **Agent Graph** dalla palette. L'inserimento trasforma il retrieval classico in GraphRAG, mantenendo i collegamenti. La rimozione dell'agente ripristina il percorso manuale; ripristinare il retrieval classico rimuove anche l'agente.

```mermaid
flowchart LR
    Q[Domanda] --> A[Agent Graph]
    I[Indice] --> A
    A -->|Query| R[GraphRAG]
    A -->|Piano| R
    I --> R
    R --> C[Contesto]
    C --> G[Risposta]
    Q --> G
```

Multi-query e HyDE, se presenti, precedono l'agente. L'agente decide una volta sull'originale; il piano viene applicato a tutte le varianti, preservando i loro eventuali testi HyDE. Reranking e MMR rimangono postprocessori espliciti del canvas.

## Cosa vede il modello

Il catalogo contiene ID della versione, metodo di costruzione, conteggi di nodi/archi, tipi di nodi, entità e relazioni, livelli e conteggi delle comunità. Il campione privilegia corrispondenze lessicali alla domanda e vicini; include etichette, gradi, alcuni archi e brevi estratti delle sintesi delle comunità. I filtri delle fonti e i vincoli già impostati sono rispettati nella costruzione del catalogo.

Il modello vede inoltre le capacità effettivamente disponibili, i limiti della politica e la configurazione manuale da cui partire. Non riceve l'intero corpus o tutti i nodi. Il campione può omettere informazioni utili: aumentarlo amplia il contesto ma aumenta input e costo. Il limite byte riduce prima gli archi campionati, poi le comunità, infine i nodi fino a un minimo di due quando disponibili. Se le statistiche e il campione minimo non rientrano, la preparazione del catalogo fallisce senza chiamare il modello.

Etichette, sintesi e domanda sono trattate come dati nei prompt. La difesa operativa è la validazione dei parametri: l'output non contiene codice, strumenti o azioni arbitrarie eseguibili.

## Parametri della politica

| Parametro | Default | Effetto |
| --- | --- | --- |
| Modello Agent Graph | Modello backend | Override del modello, sempre attraverso OpenRouter |
| Ricerche consentite | Locale, comunità, combinata, percorsi | Strategie fra cui può scegliere |
| Seed consentiti | Lessicali, densi, ibridi | Modi per trovare gli ingressi |
| Traversate consentite | BFS, DFS, pesata, PageRank | Algoritmi selezionabili |
| Ricerca chunk consentita | Nessuna, BM25, densa, ibrida | Fusione facoltativa con ranking dei chunk |
| Top-k massimo | 20 | Limite dei chunk richiesti dal piano automatico |
| Candidati massimi | 40 | Limite del pool; deve essere almeno il massimo top-k |
| Seed massimi | 8 | Massimo degli ingressi richiesti |
| Hop massimi | 3 | Profondità massima consentita |
| Nodi massimi | 120 | Cap della visita |
| Archi massimi | 500 | Cap degli archi esaminati |
| Vicini massimi | 20 | Cap dei vicini per nodo |
| Comunità massime | 4 | Massimo dei gruppi selezionati |
| Percorsi massimi | 3 | Massimo dei percorsi restituiti |
| Stati massimi percorsi | 1.500 | Budget di esplorazione dei percorsi |
| Nodi nel catalogo | 12 | Massimo dei nodi campionati per il modello |
| Archi nel catalogo | 20 | Massimo dei collegamenti campionati |
| Comunità nel catalogo | 4 | Massimo delle brevi descrizioni dei gruppi |
| Byte massimi catalogo | 5.000 | Limite UTF-8 del catalogo; può ridurre i campioni richiesti |
| Token output agente | 1.024 | Limite della risposta JSON del pianificatore |
| Se la decisione fallisce | Interrompi | Comportamento esplicito di fronte a errori API o decisioni non valide |
| Indicazioni | Vuote | Preferenze aggiuntive, subordinate ai vincoli del backend |

I limiti della visita valgono anche sui parametri ereditati nel piano automatico: se il valore manuale supera il cap, viene contenuto prima di applicare la proposta. Se il modello propone esplicitamente un valore oltre il cap, la decisione viene rifiutata. La configurazione manuale salvata rimane invariata. Un eventuale fallback manuale usa quella configurazione e i suoi limiti, non quelli del piano automatico.

Ogni elenco di scelte deve essere non vuoto e senza duplicati. I limiti globali di richieste, token e input del generatore restano validi: aumentare il catalogo non aumenta automaticamente il budget del modello.

## Cosa può cambiare

La proposta JSON contiene una breve motivazione operativa e i parametri. Ricerca, seed e traversata devono essere espliciti. Può inoltre modificare direzione, top-k, candidati, numero seed, hop e cap della visita; livello/numero/peso delle comunità e permanenza nei gruppi; estremi e limiti dei percorsi; fusione sui chunk e pesi di rilevanza.

Il modello non può cambiare la versione del grafo, l'indice, i filtri documento/sezione, i tipi attraversabili o i filtri su entità e relazioni, il perimetro della ricerca classica sui chunk o il budget del contesto. Non può costruire nuovi grafi, preparare embedding o aggiungere nodi alla pipeline. Queste rimangono scelte dell'utente.

Le configurazioni passano dallo stesso validatore GraphRAG del percorso manuale. Gli estremi dei percorsi devono essere due ID distinti realmente presenti nel campione inviato; i livelli delle comunità devono esistere nella versione. I campi non autorizzati e gli interi non validi vengono rifiutati. L'output è un insieme di parametri, mai codice eseguito.

## Disponibilità, errori e costo

I seed densi/ibridi vengono esclusi dalle possibilità se manca la matrice del grafo. La ricerca densa/ibrida sui chunk viene esclusa se manca la relativa matrice. Con HyDE vengono esclusi i seed lessicali. Se non rimane una scelta valida in ciascun gruppo, il piano viene bloccato prima della chiamata. I percorsi vengono esclusi quando non ci sono almeno due nodi attraversabili, collegamenti disponibili o un hop consentito.

Una ricerca senza fonti o nodi ammissibili salta la decisione e registra `skipped`, senza chiamata. L'agente non prepara mai automaticamente vettori mancanti.

In caso di decisione errata il default è fermarsi. L'alternativa esplicita **Usa la configurazione manuale e segnala** registra `manual_fallback`, l'errore e la proposta disponibile, poi usa il retrieval manuale. La configurazione di fallback deve avere i propri requisiti pronti. Errori di configurazione o esaurimento del budget globale non attivano un tentativo nascosto. Non ci sono retry automatici, né cache delle decisioni del pianificatore.

Il massimo delle chiamate viene controllato prima dell'esecuzione: una chiamata agente, eventuali nodi multi-query/HyDE/reranking, generazione finale ed embedding delle query nel caso più costoso tra le possibilità disponibili. Ogni richiesta verifica il budget token cumulativo. Cache degli embedding, scelte meno costose e contesto vuoto possono ridurre le richieste effettive.

## Osservabilità e riproducibilità

Ogni run conserva grafo statico e politica, versione esatta del grafo di conoscenza, catalogo realmente inviato e hash, opzioni disponibili, output/proposta, configurazione applicata, differenze rispetto al manuale, motivazione, consumi e costi. Anche gli errori mantengono il catalogo e i consumi disponibili. La scelta è mostrata nel pannello GraphRAG, nel risultato del canvas e nel Playground; input, piano e chiamate sono ispezionabili dal nodo.

L'hash della pipeline non cambia fra due domande con scelte differenti: identifica la stessa politica. La configurazione effettiva è registrata in `agent_decision.configuration` e `retrieval.configuration`, mentre le fonti restano quelle dei chunk recuperati. Una motivazione del modello è una spiegazione operativa, non una misura di correttezza o un confronto sperimentale fra strategie.

## Verifiche

```cmd
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe scripts\check_graph_agent.py
.venv\Scripts\python.exe scripts\check_graph_agent.py --remote
```

I test usano modelli simulati soltanto nella suite: coprono scelte dipendenti dalla domanda, configurazione realmente eseguita, parametri e ID non consentiti, capacità mancanti, limiti, fallback esplicito, budget, fonti, porte, API, multi-query e HyDE.

La QA browser normale verifica attivazione, impostazioni trasferite, ordine nel canvas, porte query/piano, inserimento/rimozione, versioni, persistenza e mobile senza inferenza. `--remote` aggiunge due domande reali con seed lessicali, sola ricerca sul grafo e risposta finale disattivata.

Prima prova OpenRouter: `fa4ea2405d184d9ca278ed8f6e37bb30` ha scelto locale/BFS per una domanda su `BackgroundTasks.add_task`, costo 0,00013441 USD; `0ef697d722694edc90a0b2eae4eb8dce` ha scelto comunità/BFS per una domanda sui temi, costo 0,00012984 USD. Due richieste complessive, 0,00026425 USD riportati. Sono prove di funzionamento, non una valutazione aggregata della qualità delle scelte.
