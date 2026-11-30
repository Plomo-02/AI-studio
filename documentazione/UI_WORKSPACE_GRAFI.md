# Workspace Flowgraph — redesign Figma

Dall'8 novembre il workflow visuale del frontend si chiama **Flowgraph**.
GraphRAG conserva il nome del metodo di recupero su un grafo di conoscenza.
Il redesign esistente è conservato; cambiano le etichette del workspace e delle
azioni. [Progetto teorico e Flowgraph](PROGETTO_TEORICO_FLOWGRAPH.md).

Design: [AI Studio — Graph workspace](https://www.figma.com/design/dqmpTRHBl9tfQkzDGSXeUm?node-id=2-178).

Il file contiene schermate native modificabili, componenti dei nodi, variabili colore e tre viste: workspace (`2:178`), impostazioni complete (`2:326`) e chunking espanso (`3:79`). Documenta il redesign iniziale. La successiva composizione con agenti e chunking nell'Indice è descritta in [Agenti e pipeline componibili](AGENTI_COMPOSIZIONE.md).

## Interazione

- Flowgraph è il workspace iniziale e rimane montato durante l'apertura degli strumenti.
- Un clic seleziona e ingrandisce il nodo, mostrando i parametri principali. La rotellina apre l'ispettore completo. Un clic sul canvas richiude la selezione.
- La libreria inserisce tutti i tipi di nodi, anche più volte; template, annullamento, disposizione automatica, versioni, import/export, collegamenti tipizzati e fullscreen rimangono disponibili.
- La libreria raggruppa i nodi in sei categorie richiudibili, con ricerca per nome/descrizione e conteggio dei nodi presenti. Strumenti locali include tool personalizzati POST JSON con prova e gestione degli endpoint; guida [Tool personalizzati](TOOL_PERSONALIZZATI.md).
- Il grafo iniziale non contiene un nodo Chunking. **Indice → Modifica chunking** apre anteprima e preparazione con tutte le strategie e i budget esistenti.
- Il nodo **Indice** mostra documenti, chunk e configurazione della propria versione. Il suo ispettore sceglie una versione esistente oppure ne prepara una nuova per quel nodo, senza modificare gli altri indici della pipeline. Cambiare una bozza non cambia lo snapshot.
- Il chunking prepara il corpus e non viene eseguito implicitamente durante una domanda. Il contratto Graph aggiunge il risultato selezionato e i riferimenti alle versioni degli indici, mantenendo leggibili i grafi precedenti.
- Documenti, risultati/test, conoscenza GraphRAG e configurazione sono pannelli contestuali. Conversazione e memoria sono accessibili sopra il canvas; la cronologia è nel pannello risultati.
- Su mobile il canvas mantiene uno zoom leggibile centrato sul retrieval; trascinamento, zoom e minimappa permettono di esplorarlo.

## Implementazione e controlli

`frontend/src/workspace.css` applica i token Figma e il nuovo layout usando React, React Flow e Lucide già presenti. Non sono state introdotte dipendenze frontend.

Verifica browser su un laboratorio isolato: selezione/espansione, sincronizzazione parametri rapidi e avanzati, anteprima e applicazione chunking, esecuzione BM25 locale, aggiunta/rimozione MMR, import/export, salvataggio, riapertura dei pannelli, persistenza della pipeline e viewport mobile. Nessuna chiamata di inferenza remota nei controlli.

La build TypeScript/Vite passa. Restano gli avvisi di build della dipendenza React Flow (`use client`) e della dimensione del bundle.

## Anteprime e ripristino della connessione

L'anteprima riporta strategia, configurazione e documento della risposta del server. Viene visualizzata soltanto quando corrisponde alla richiesta corrente; ogni nuova anteprima elimina il risultato precedente. Per Parent–child mostra il numero di child e parent e segnala quando una sezione breve coincide con il child. Test API confrontano i chunk di anteprima con quelli applicati per tutte e dieci le strategie.

In caso di server non raggiungibile, Chunking offre **Aggiorna stato** e GraphRAG offre **Ricalcola piano**. Accanto a **Crea grafo** compare il motivo dell'eventuale disabilitazione: connessione, parametri, budget, credenziali o un'operazione in corso. **Usa nel canvas** ricarica la pipeline nel workspace già aperto.

`scripts/start-ui.cmd` avvia il server in background tramite `start-ui.ps1`, verifica che risponda e apre il browser. Chiudere la finestra del comando non ferma il server. I log sono conservati in `.cache/ui-server/`.
