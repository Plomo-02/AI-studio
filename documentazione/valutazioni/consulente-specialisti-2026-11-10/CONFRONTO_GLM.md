# Prova GLM 5.3 Flash sul critico — 10 novembre 2026

L'utente ha chiesto di provare GLM. Prova reale, limitata al critico sul progetto sintetico Novera già prodotto: non è una run completa del counselor né un benchmark delle risposte RAG. Gli altri agenti e il modello predefinito dell'app non sono stati cambiati.

## Confronto controllato degli input

La baseline è la revisione Qwen del [tentativo 5, ripresa 4](attempt-5/resume-4/README.md). Ogni prova verifica prima della chiamata che il system prompt e l'intero payload iniziale siano equivalenti a quelli della prima chiamata della baseline. Tutti i file `input-comparison.json` registrano `same_system=true` e `same_payload=true`.

Questo comprende progetto, report degli specialisti, precedente revisione Qwen, schemi, tool e fatti estratti dal codice. L'uguaglianza riguarda il contenuto dei messaggi; modello, provider, ragionamento e limite di output sono parametri esterni ai messaggi e sono registrati nei protocolli separati. Nessun holdout viene inviato; il controllo locale registra zero contaminazioni.

## Provider e configurazioni

Modello `z-ai/glm-5.3-flash`. Provider ufficiale Z.AI, endpoint FP8: [catalogo pubblico OpenRouter](https://openrouter.ai/api/v1/models/z-ai/glm-5.3-flash/endpoints). Tariffa verificata: **0,15 USD/M input e 0,50 USD/M output**, senza assumere cache. Sono prezzi diversi dal minimo della pagina del modello, che può appartenere ad altri provider e ad altre configurazioni.

Il runner economico ora accetta tariffe esplicite per il modello: la prenotazione GLM non usa più i prezzi Qwen. Questa modifica è stata verificata con 21 test di analisi errori superati, incluso il rifiuto prima dell'invio quando la prenotazione al prezzo GLM supera il budget. Ruff superato. Il trasporto diagnostico conserva solo messaggi HTTP redatti; chiavi e intestazioni di autenticazione non vengono esportate.

| Prova | Configurazione | Esito | Chiamate | Costo riportato |
| --- | --- | --- | ---: | ---: |
| [1](glm-critic-1/summary.json) | Ragionamento disabilitato, output 2.500; provider selezionato tramite tag | HTTP 400, nessuna revisione | 1 | Sconosciuto |
| [2](glm-critic-2/summary.json) | Ragionamento disabilitato, output 2.500; provider `z-ai` | HTTP 400: ragionamento obbligatorio | 1 | Sconosciuto |
| [3](glm-critic-3/summary.json) | Ragionamento attivo, effort non specificato, output 16.384 | Troncamento prima della revisione finale | 1 | 0,01217495 USD |
| [4](glm-critic-4/summary.json) | Ragionamento attivo, **effort low**, output 16.384 | **Revisione completa e formalmente valida**, verdetto `revise` | 1 | **0,00530745 USD** |

Il dettaglio HTTP della seconda prova è «Reasoning is mandatory for this endpoint and cannot be disabled». La prima prova non conservava il messaggio dettagliato, quindi non se ne attribuisce con certezza la causa al nome del provider. Non ci sono retry nascosti; ogni richiesta compare nella propria directory.

Nella terza prova il provider restituisce `finish_reason=length`: **403 secondi**, 26.553 token input e 16.384 output, di cui **16.383 di ragionamento**. Non esiste una revisione da valutare. I dati di uso del tentativo troncato sono nell'evento `agent_call_failed` di [result.json](glm-critic-3/result.json); il costo riportato non è una stima.

Nella quarta prova il provider restituisce `finish_reason=stop`: **68,9 secondi**, 26.553 token input, 2.649 output, di cui 607 di ragionamento. Il file [wire-settings.json](glm-critic-4/wire-settings.json) registra l'invio effettivo di `reasoning.effort=low`. È servita una sola chiamata del modello per ottenere un risultato accettato dai controlli del backend. Zero tool richiesti.

## Cosa ha fatto meglio e cosa resta sbagliato

GLM low riconosce esplicitamente che Generazione dipende già da `context_preparation` e ritira la precedente critica Qwen sul collegamento mancante. Riconosce anche che `generate` espone soltanto `model` e `max_output_tokens`, quindi non insiste sull'aggiunta di `generate.require_sources`. La baseline Qwen sullo stesso contenuto dei messaggi aveva ripetuto quattro volte quella richiesta non valida, senza produrre una nuova revisione accettata.

GLM, però, deduce che serva sostituire o affiancare `generate` con un agente per configurare citazioni e astensione. La deduzione non tiene conto delle istruzioni già applicate da `generation.SYSTEM_PROMPT` e della validazione delle etichette di citazione nel runtime. Il fatto che un comportamento non sia un parametro modificabile non implica che il comportamento sia assente. Questo indica un'informazione sulle capacità del runtime da esporre meglio al critico, oltre a un errore nella sua conclusione.

I problemi su trattamento delle tabelle, definizione delle metriche e necessità di ground truth sono rischi o richieste di chiarimento teorici: non prove di una pipeline che ha perso dati o risposto male. GLM segnala inoltre retrieval top-k 20 contro evidenze nel contesto 10 come possibile disallineamento; questi due valori possono avere ruoli diversi e vanno verificati, senza considerarli automaticamente un errore.

Il verdetto finale è `revise`, con richieste a Prompt e Documenti. La prova **non esegue** il successivo ciclo degli specialisti. Non dimostra che GLM sia un critico affidabile in generale né misura la qualità RAG.

## Costi e limiti del confronto

Quattro richieste GLM complessive. Costi noti nuovi: **0,01748240 USD**, più due HTTP 400 dal costo sconosciuto. Riserva economica conservativa per ciascun HTTP 400: 0,0184815625 USD; è una stima di prenotazione, non una spesa osservata.

Totale campagna aggiornato: **75 richieste/tentativi su 80**, **0,047544466 USD riportati**. Includendo le riserve per i due HTTP 400 GLM e per la vecchia richiesta dal costo sconosciuto (0,0005435 USD), si arriva a **0,085051091 USD** come totale riportato più riserve, entro il tetto autorizzato di 0,12 USD. Nessuna ulteriore richiesta dopo la prova 4.

La prova inizialmente prevista a ragionamento disabilitato non è compatibile con questo endpoint. Il risultato utile usa quindi **un modello diverso, ragionamento attivo e maggiore spazio di output** rispetto a Qwen. Il miglior esito su questo caso non può essere attribuito al solo modello. Inoltre è una sola revisione selezionata perché aveva già fallito: non è una stima di prestazione media o un confronto su holdout.

## Riproducibilità

Runner: `scripts/probe_glm_advisor_critic.py`. Ogni directory contiene protocollo congelato, confronto degli input, chiamate redatte, eventi e riepilogo. Comando della configurazione che ha completato:

```sh
.venv/bin/python -m scripts.probe_glm_advisor_critic --output documentazione/valutazioni/consulente-specialisti-2026-11-10/glm-critic-4 --max-calls 1 --budget-usd 0.03 --reasoning --output-tokens 16384 --effort low --live
```

Il runner rifiuta di riutilizzare una directory con ledger presente. Per una nuova prova servono protocollo e directory nuovi, contando le richieste e i costi nell'autorizzazione pertinente.
