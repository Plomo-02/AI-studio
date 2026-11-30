# Tool personalizzati tramite endpoint

Le funzioni Python e gli altri servizi HTTP si possono registrare nella lista **Strumenti locali** e collegare agli agenti. Il server del tool riceve i parametri con una richiesta POST JSON. Nome, descrizione e JSON Schema permettono al modello di scegliere il tool e costruire gli argomenti.

## Prova con le funzioni Python incluse

Nella cartella del progetto aprire un terminale e avviare:

```powershell
.venv\Scripts\python.exe examples\custom_tools.py
```

Lasciare il terminale aperto. Il servizio espone `http://127.0.0.1:8766/somma` e `http://127.0.0.1:8766/normalizza_testo`. Si può cambiare porta con `--port 8767`. Le funzioni sono normali funzioni Python, richiamate dagli endpoint FastAPI. Per esporre una propria funzione, aggiungere un modello dei parametri e un handler POST nello stesso modo. La [guida FastAPI sui corpi delle richieste](https://fastapi.tiangolo.com/tutorial/body/) descrive questo contratto.

Nel workspace:

1. Aprire **Libreria nodi → Strumenti e integrazioni → Strumenti locali**.
2. Aprire la rotellina del nodo e premere **Nuovo tool**.
3. Inserire nome `somma`, descrizione `Somma due numeri a e b`, endpoint `http://127.0.0.1:8766/somma`. Il JSON Schema precompilato contiene già i parametri numerici `a` e `b`.
4. Premere **Salva tool**. Il nuovo tool è selezionato automaticamente per quel nodo. Gli altri tool si possono selezionare separatamente.
5. Aprire **Prova endpoint**, inserire `{"a":2,"b":5}` e premere **Esegui prova somma**. Il risultato è `{"risultato":7.0}`. Questa azione chiama davvero il servizio, senza coinvolgere il modello.
6. Aggiungere un agente, ad esempio **Tipi di agenti → ReAct**. Collegare Domanda alla sua porta domanda e l'uscita di Strumenti locali alla porta strumenti dell'agente.
7. Scegliere ReAct in **Risultato della pipeline**, scrivere `Quanto fa 2 + 5?` ed eseguire. Serve un modello OpenRouter configurato per l'agente; la funzione Python non ne richiede uno.

Nella run, l'output dell'agente contiene nome del tool, argomenti, risultato e definizione dell'endpoint usata. La sezione chiamate API distingue `endpoint_tool` dalle richieste al modello. Modificare o validare il grafo non chiama gli endpoint.

Per `normalizza_testo`, usare nome `normalizza_testo`, descrizione della funzione e questo schema:

```json
{
  "type": "object",
  "properties": {
    "testo": {"type": "string", "maxLength": 10000}
  },
  "required": ["testo"],
  "additionalProperties": false
}
```

## Contratto dell'endpoint

Il corpo POST coincide con l'oggetto `arguments` scelto dall'agente: non viene aggiunto un involucro. La risposta può essere JSON (oggetto, lista o valore) oppure testo UTF-8. Il risultato viene fornito all'agente come osservazione; non diventa automaticamente una citazione del corpus.

I nomi accettano lettere, numeri e underscore, iniziano con una lettera e sono lunghi al massimo 64 caratteri. Devono essere univoci nell'account. I nomi `search`, `read_document`, `calculator` e il prefisso `mcp_` sono riservati ai tool integrati/MCP.

I parametri vengono validati **prima** della richiesta con JSON Schema draft 2020-12: tipi, campi obbligatori, limiti e proprietà aggiuntive. Lo schema deve avere `type: object`, essere entro 16 KiB e usare solo riferimenti locali come `#/$defs/...`. Le annotazioni `format` sono descrittive: non viene applicato un controllo aggiuntivo di email/URI.

Il corpo dei parametri è limitato a 64 KiB e la risposta a 256 KiB. L'agente legge al massimo 24.000 caratteri dell'osservazione; la run conserva il risultato ricevuto entro il limite di risposta. Timeout configurabile da 1 a 60 secondi, inizialmente 15. Nessun redirect o retry automatico. Endpoint spenti, risposte HTTP non riuscite, JSON non valido e limiti superati producono errori visibili.

Ogni chiamata dal grafo partecipa al limite API globale e al limite strumenti del nodo agente; le richieste tentate vengono contate anche in caso di errore. La stima del piano include le possibili chiamate HTTP. Il costo esposto dal progetto misura OpenRouter; l'eventuale tariffa del servizio personalizzato non viene misurata.

## Account, selezione e modifiche

I tool salvati appartengono all'account corrente. Un tool compare nella lista offerta al modello soltanto se è selezionato in un nodo Strumenti locali effettivamente collegato all'agente. Si possono collegare gruppi diversi a più agenti o riunirli con **Unisci strumenti**.

Il token Bearer facoltativo viene cifrato nel workspace e aggiunto dal backend all'header `Authorization`. Il modello, il grafo e l'export non ricevono il token. Durante una modifica, un campo token vuoto mantiene quello salvato; **Rimuovi token salvato** lo elimina esplicitamente.

**Modifica** aggiorna la definizione condivisa dai nodi che usano quel tool. **Elimina** rimuove il tool dal registro; gli altri nodi che lo referenziano segnalano il riferimento mancante e non eseguono l'agente finché non viene corretto. Un grafo esportato contiene gli ID dei tool: importandolo in un altro account occorre registrare e ricollegare gli endpoint di quell'account. Una run conserva la definizione senza token usata durante l'esecuzione.

Le API del registro, tutte isolate per account, sono:

| Metodo e percorso | Operazione |
| --- | --- |
| `GET /api/tools/endpoints` | Elenca le definizioni pubbliche e `has_token` |
| `POST /api/tools/endpoints` | Registra nome, descrizione, URL, `input_schema`, timeout e token facoltativo |
| `POST /api/tools/endpoints/{id}` | Modifica la definizione; token omesso mantiene quello salvato |
| `POST /api/tools/endpoints/{id}/delete` | Elimina la definizione |
| `POST /api/tools/endpoints/{id}/test` | Chiama il tool con corpo `{"arguments": {...}}` |

## Libreria dei nodi

Le categorie richiudibili separano **Tipi di RAG e ricerca**, **Espansione e miglioramento query**, **Selezione dei risultati**, **Tipi di agenti**, **Strumenti e integrazioni**, **Dati e composizione**. Ogni tipo compare una volta. Self-RAG si trova nella categoria RAG; ReAct e gli agenti generici nella categoria agenti. La ricerca filtra nomi, descrizioni e categorie e apre i gruppi con risultati. Le schede indicano quanti nodi di quel tipo sono già presenti nel grafo.
