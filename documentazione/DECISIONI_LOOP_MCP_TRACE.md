# Decision model, loop agentici, MCP e trace

Aggiornato il 31 ottobre 2026.

## Jev e Laya

Il nodo **Decision model · Jev / Laya** chiama un servizio System One: non usa un LLM generativo per simulare un classificatore. Espone scelta A/B (`choice`), probabilità sì/no (`noul`) e punteggio tra B=0 e A=1 (`score`). I criteri, la soglia, la confidenza minima e il percorso di riserva sono configurabili. L'uscita `decision` conserva risposta tipizzata, probabilità fornite dal servizio, modello, confidenza e percorso effettivo; le uscite domanda attivano solo il ramo scelto.

In **Collega Jev / Laya** si salva una connessione privata dell'account. La chiave viene cifrata; nel grafo rimane soltanto il suo ID. Jev usa normalmente `https://api.typesafe.ai/v1/systemone` e `jev-latest`. Laya usa il server dell'utente con la stessa API, per esempio `http://127.0.0.1:8001/v1/systemone`: l'app non scarica pesi e non avvia un modello senza configurazione. Preparare separatamente `laya[serve]` e avviarlo su una porta diversa da AI Studio, secondo la documentazione Laya.

Una connessione Jev non può essere usata come connessione Laya. Risposte malformate, decisioni fuori dalle opzioni e confidenze non valide interrompono il nodo. Una confidenza sotto soglia segue invece il percorso di riserva dichiarato. Le richieste consumano il budget della pipeline; un costo non restituito dal servizio rimane sconosciuto, anche per un server locale.

Fonti dei contratti: [TypeSafe System One](https://docs.typesafe.ai/api/system-one), [Choice](https://docs.typesafe.ai/primitives/choice), [Score](https://docs.typesafe.ai/primitives/score), [Laya e server compatibile Jev](https://huggingface.co/convaiinnovations/laya).

## Router facile / difficile e cambio del modello

Il template **Router facile / difficile · scelta modello** collega Domanda → Router → Agente e include una freccia separata **modello**. Il router può decidere tramite parole chiave, modello generativo, Jev o Laya. I modelli per richieste facili e difficili si modificano nell'ispettore.

Le uscite domanda invariata e modello possono alimentare un solo agente, oppure il modello può alimentare il nodo Risposta. Quando la porta modello è collegata, il valore ricevuto ha precedenza sul modello scritto nel nodo. In alternativa, le uscite facile/difficile alimentano due rami distinti, riunibili con Seleziona risposta. Un ramo non scelto non chiama i propri agenti o strumenti. Il report conserva il modello effettivo; i limiti di budget restano stime conservative su tutti i rami potenzialmente attivi.

## Loop agentico

Il template **Loop agentico · lavoro e verifica** contiene un nodo con un ciclo interno reale: agente con gli strumenti collegati → revisore → accettazione oppure nuova iterazione. Ogni nuova iterazione riceve risposta, evidenze e feedback della precedente. Si configurano prompt e modello del revisore, passi e chiamate strumenti per iterazione, numero massimo di iterazioni e comportamento al limite.

L'accettazione interrompe il ciclo in anticipo. Al limite, il nodo si astiene oppure restituisce l'ultima risposta, con `stop_reason=iteration_limit`; il report non la presenta come approvata. Anche la revisione consuma il budget globale. I cicli sono contenuti nel nodo e mostrati nella trace; le frecce esterne del canvas restano un DAG e non accettano cicli arbitrari tra nodi.

ReAct e Self-RAG condividono il contratto per essere componibili. **Self-RAG richiede un indice**, recupera fonti prima della bozza e applica una critica con eventuale nuova ricerca. **ReAct ha un indice opzionale** e sceglie quali strumenti chiamare; non esegue quel retrieval iniziale o una critica obbligatoria. L'ispettore spiega la differenza e le porte obbligatorie hanno un asterisco.

## Catalogo MCP e accesso

Nel nodo **Server MCP** sono disponibili Gmail, Notion, Linear e GitHub, oltre a un server HTTP personalizzato. Salvare una connessione la seleziona subito nel nodo. **Aggiorna connessioni** ricarica il registro, **Accedi al servizio** completa OAuth, **Verifica strumenti MCP** esegue la discovery e mostra gli strumenti effettivi. Il selettore segnala anche connessioni di altri account o non più presenti.

OAuth supporta scoperta dei metadati del server e dell'authorization server, Client ID preconfigurato oppure registrazione dinamica quando disponibile, PKCE S256, stato monouso con scadenza, cifratura dei token e rinnovo tramite refresh token. Il callback è `/api/mcp/oauth/callback` sull'origine dell'app; deve essere registrato nel servizio quando richiesto. I token dei connettori di Codex/ChatGPT non vengono trasferiti all'app.

Gmail è il server ufficiale Google Workspace in anteprima e richiede abilitazione del servizio nel progetto Google, consenso OAuth e Client ID/secret propri. Il catalogo inizializza il solo permesso `gmail.readonly`. Notion e Linear consentono la registrazione dinamica; Linear parte dall'endpoint di sola lettura. GitHub usa un token Bearer configurato dall'utente. Le connessioni restano configurazioni: l'accesso a un account reale deve essere completato dal proprietario e dipende dai permessi del servizio.

Il client negozia le versioni di sessione 2025-03-26, 2025-06-18 e 2025-11-25 e conserva il trasporto 2026-07-28 già supportato. Un server che seleziona una versione precedente compatibile non viene più rifiutato. Inizialmente sono esposti all'agente solo gli strumenti dichiarati `readOnlyHint=true`; modifiche e strumenti senza dichiarazione richiedono l'opzione esplicita del nodo. La lista può essere limitata ai singoli tool, anche a nessuno.

Riferimenti: [Gmail MCP ufficiale](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server), [Notion MCP](https://developers.notion.com/docs/mcp), [Linear MCP](https://linear.app/docs/mcp), [GitHub MCP](https://github.com/github/github-mcp-server), [MCP authorization](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization).

## Trace e log durante l'esecuzione

Il canvas avvia un'esecuzione tramite `POST /api/executions`, poi legge gli eventi incrementali con `GET /api/executions/{id}?after=N`. Il pannello **Trace e log** mostra avvio/fine dei nodi, richieste, strumenti, decisioni, iterazioni e feedback del revisore mentre il motore lavora. I nodi in corso sono evidenziati; durante una nuova esecuzione non vengono visualizzate le frecce di una run precedente.

**Interrompi** richiede un arresto cooperativo prima della prossima azione: non annulla una richiesta HTTP già inviata. Il registro JSONL si scarica anche dopo il riavvio del server, dal workspace dell'account. Il riferimento è salvato nella run: riaprendo un risultato, il pannello ricarica i suoi log. L'elenco dei job e il monitoraggio dal vivo sono in memoria e conservano le ultime 20 esecuzioni; dopo un riavvio si consultano run e log salvati. L'API sincrona `/api/query` e la CLI rimangono disponibili. Questo monitoraggio non è un worker persistente.

## Memoria

**Memoria e conversazione** è visibile sopra il canvas. Il pulsante **Memoria** apre le otto architetture esistenti; se non c'è una chat, ne crea una e apre le impostazioni. Si salva la politica con **Salva memoria**.

Gli agenti ora ricevono davvero la memoria selezionata della chat nel proprio input al modello. Nell'ispettore di ciascun agente, **Memoria dell'agente** permette un override della politica; `none` esclude i turni per quel nodo. Query Rewrite conserva il proprio override separato. Senza chat attiva non viene inclusa cronologia. La memoria non diventa una fonte citabile e non scavalca il corpus; selezione, budget e politica sono nel report dell'agente.

## Verifiche

I test offline verificano il contratto HTTP Jev/Laya per tutti e tre i tipi, fallback e credenziali cifrate, modello realmente selezionato dalla porta, iterazioni con feedback e arresto anticipato, comportamento al limite, memoria della chat e override, eventi disponibili prima del completamento, interruzione, download dei log e isolamento degli account. OAuth è verificato con un provider simulato, inclusi PKCE, callback monouso e rinnovo; la discovery pubblica è stata verificata anche sui server ufficiali Notion, Linear e Gmail. Non sono stati usati account esterni o modelli a pagamento per queste prove.
