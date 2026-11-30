# Dal canvas all'esecuzione reale

Il workflow visuale ed eseguibile del canvas si chiama **Flowgraph**. Il nuovo
progetto teorico del consulente usa un JSON distinto e non è ancora un
Flowgraph: la conversione deve essere controllata separatamente.
Guida: [PROGETTO_TEORICO_FLOWGRAPH.md](PROGETTO_TEORICO_FLOWGRAPH.md).

Il JSON del canvas è il grafo eseguito dal motore Python: gli archi stabiliscono le dipendenze e i valori passati agli ingressi. La posizione dei nodi serve al layout; non determina l'ordine. La validazione costruisce l'ordine topologico e limita il lavoro ai predecessori del **Risultato della pipeline**.

## Previsto e realmente eseguito

Prima della run il canvas mostra il **Percorso previsto**. Comprende tutti i rami possibili del Router; budget e disponibilità delle risorse vengono controllati prima di avviare modelli o tool. Il piano non è la trace di una run già avvenuta.

Dopo la run il canvas usa `flow` e gli eventi prodotti dal motore, mostrando ID della run e domanda effettivamente eseguita. I numeri sui nodi corrispondono alla sequenza della trace, inclusi i passaggi valutati e saltati.

| Stato | Significato |
| --- | --- |
| Eseguito | Il gestore del nodo ha elaborato i suoi ingressi |
| Ramo inattivo | Uno degli ingressi collegati non ha prodotto un valore; il gestore non è stato chiamato |
| Solo recupero | Il nodo Risposta è stato attraversato senza generazione; il contesto resta disponibile nel risultato |
| Fuori percorso | Il nodo non è predecessore del risultato selezionato |
| Non raggiunto | Il nodo era previsto ma l'esecuzione si è fermata prima, per esempio per un errore |
| Errore | Il nodo è stato tentato e ha fallito; i nodi successivi non risultano completati |

Una freccia piena indica dati passati al nodo collegato. Le frecce inattive/escluse sono attenuate e tratteggiate. **Seleziona risposta** segnala anche un ingresso disponibile che non ha scelto: il suo comportamento è scegliere A, oppure B se A non è disponibile. Non sintetizza insieme due risposte.

Selezionare una freccia apre il dettaglio del trasferimento. **Ispeziona dati ricevuti** apre l'input reale del nodo destinazione. Ogni evento conserva `input_bindings` con origine, porta, presenza del valore e riferimento all'artefatto dell'uscita sorgente. I test confrontano il valore dell'uscita sorgente con quello dell'ingresso destinazione, oltre a verificare il risultato finale.

La vista della run viene nascosta quando cambiano struttura, parametri, versione effettiva dell'indice o modalità di generazione. La domanda della run rimane esplicita quando si prepara una domanda successiva.

Le run precedenti all'introduzione dei trasferimenti verificati restano consultabili nei risultati, ma non vengono usate per colorare le frecce del canvas: per ottenere la nuova vista occorre eseguire di nuovo il grafo. Il report registra la versione del motore e del formato del flusso.

## Query, contesto e Router

Generazione e reranking usano **soltanto la query ricevuta dalla propria porta**. Un Query Rewrite presente su un altro ramo non modifica la loro domanda. Per usare la query riscritta, collegare la sua uscita domanda a ciascun nodo interessato. Il template conversazionale e l'inserimento automatico del rewrite creano queste frecce esplicite. Nei grafi salvati precedentemente, una freccia proveniente da Domanda continua a significare domanda originale: va ricollegata se si vuole usare Rewrite.

Il Router produce una query sulla sola uscita scelta. L'altra uscita non contiene un valore. Questa assenza si propaga lungo tutto il ramo, compresi Contesto, Risposta e gli ingressi opzionali effettivamente collegati a un agente. Una lista vuota di evidenze è invece un valore valido: significa che la ricerca è stata eseguita senza risultati, non che il ramo fosse inattivo. Con zero fonti, il nodo Risposta produce un'astensione locale senza chiamare il modello.

I nodi di unione possono ricevere un ramo inattivo e continuare con l'altro. **Seleziona risposta** usa A, poi B; **Unisci risultati** concatena A e B, deduplica e applica top-k; **Unisci strumenti** combina i gruppi collegati. Il contesto e le metriche finali provengono dal ramo selezionato, anche in modalità solo recupero. Se il nodo risultato si trova su un ramo non scelto, la run termina con `no_result`, senza inventare una risposta da un altro ramo.

## Indici, MMR, agenti e tool

Ogni Retrieval usa l'Indice collegato alla propria porta. Filtri e documenti nell'ispettore seguono quell'indice. MMR usa i vettori degli indici da cui arrivano le sue evidenze; non richiede quelli di un ramo indipendente. L'algoritmo MMR lavora sui punteggi e vettori dei candidati: non ha un ingresso domanda. I vecchi archi domanda → MMR vengono rimossi nel caricamento del grafo, senza cambiare i risultati dell'algoritmo. Le run già salvate restano immutate.

**Scambia MMR e reranking** interviene solo sulla coppia consecutiva del ramo selezionato; non ricostruisce le altre diramazioni. Se lo scambio sarebbe ambiguo, il comando è disabilitato.

Il nodo Agent Graph produce un piano per il GraphRAG collegato; per destinazioni con impostazioni differenti occorre duplicare il pianificatore. Parametri effettivi, query e indice usati dal retrieval sono nei dettagli runtime del nodo. I parametri manuali di GraphRAG non devono essere confusi con quelli scelti dal piano.

Le porte strumenti/MCP trasmettono gruppi di tool all'agente. La registrazione dei tool è distinta dalla loro chiamata: le chiamate HTTP, MCP o locali avvengono dentro il nodo agente, che registra lista effettivamente disponibile, azioni, argomenti e risultati. Un agente successivo non eredita strumenti tramite una freccia risposta o domanda; vanno collegati alle sue porte strumenti/MCP. La discovery dello stesso server MCP collegato più volte viene riusata all'interno dello stesso agente.

L'uscita **domanda invariata** di un agente conserva la query ricevuta; la risposta generata esce dalla porta risposta. I cicli ReAct e la revisione Self-RAG sono operazioni interne del nodo, visibili nella trace dell'agente. Non corrispondono a cicli tra nodi del canvas.

**Esegui nodi Risposta** controlla i nodi classici Risposta. Gli agenti collegati continuano a funzionare e le loro risposte vengono conservate anche con questa opzione disattivata. Un nodo successivo che dipende dalla risposta di un nodo classico disattivato non può riceverla e viene saltato.

## Verifiche

`tests/test_flow_truth.py` copre entrambi i rami Router, propagazione dell'inattività, liste vuote, query originali/riscritte, contesto selezionato, indici e MMR indipendenti, ordine del JSON, output obbligatori, errori e tool effettivamente collegati. `node scripts/check_graph_helpers.mjs` verifica riscrittura esplicita delle frecce, migrazione MMR e scambi locali che preservano gli altri rami. La verifica browser confronta i nodi e le frecce visualizzati con gli eventi reali, ispeziona gli input e prova rimozione/annullamento, senza usare modelli remoti.

## Decisioni e cicli osservabili

Router facile/difficile può trasferire una scelta di modello tramite una freccia ModelRef ad Agente o Risposta. Il modello ricevuto prevale sul parametro locale e compare nei dettagli effettivi della run. Jev/Laya producono decisioni tipizzate e attivano un solo ramo. Loop agentico ripete agente e revisore internamente, con feedback, limite e motivo di arresto nella trace. Gli eventi in diretta provengono dallo stesso motore: durante la nuova run il canvas nasconde le frecce della precedente. Dettagli e limiti: [DECISIONI_LOOP_MCP_TRACE.md](DECISIONI_LOOP_MCP_TRACE.md).
