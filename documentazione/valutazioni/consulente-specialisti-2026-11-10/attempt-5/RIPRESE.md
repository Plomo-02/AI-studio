# Riprese e comportamento del critico — 10 novembre 2026

Aggiornamento successivo: [ripresa 4 con i nuovi controlli](resume-4/README.md). Quattro nuove chiamate e 0,002250138 USD riportati; il critico non corregge la richiesta di un parametro inesistente e il backend la blocca. Totale campagna aggiornato: 71 richieste/tentativi e 0,030062066 USD riportati più la riserva stimata di 0,0005435 USD. I totali nelle sezioni seguenti si riferiscono alle prime tre riprese.

L'utente ha autorizzato 30 richieste ulteriori mantenendo il tetto monetario complessivo di 0,12 USD. Il limite della campagna sale da 50 a 80 richieste. Le riprese conservano lo stesso job, corpus, modello e stato del tentativo 5. Ogni directory contiene un protocollo e un ledger che **include anche le chiamate precedenti**: non sommare i ledger fra loro.

| Ripresa | Nuove chiamate | Nuovo costo riportato | Esito |
| --- | ---: | ---: | --- |
| [1](resume-1/pilot-summary.json) | 0 | 0 USD | Operazione sospesa marcata incerta |
| [2](resume-2/pilot-summary.json) | 4 | 0,002712696 USD | Progettista esaurisce quattro passi |
| [3](resume-3/pilot-summary.json) | 13 | 0,006368464 USD | Revisione negativa; errore durante la riparazione GraphRAG |

Totale tentativo 5, comprese le 21 chiamate iniziali: **38 chiamate, 0,016011278 USD riportati**. Totale campagna: **67 richieste/tentativi su 80**, **0,027811928 USD riportati** più riserva di 0,0005435 USD per la richiesta storica senza risposta, quindi 0,028355428 USD includendo la riserva stimata. Rimangono 13 richieste nel limite autorizzato; nessuna ulteriore chiamata dopo la ripresa 3. Nessun holdout eseguito o rilevato nei payload dal controllo del provider.

## Arresto per budget e ripresa

L'arresto iniziale per budget aveva lasciato una sola operazione `started` nel registro, senza chiamata al progettista nel ledger del provider. La ripresa 1 non ha fatto nuove chiamate. Il codice `Ledger.call` prenota il budget prima dell'azione remota; l'errore iniziale proveniva da quella prenotazione. Verificati 21 risultati completati e una sola operazione sospesa, la ripresa 2 ha abilitato esplicitamente il retry di quell'operazione non inviata. Non sono state cancellate operazioni con risultati remoti sconosciuti.

## Errore del contratto di revisione e correzione circoscritta

Nei quattro tentativi della ripresa 2 il progettista compilava `revision_responses` inventando problemi a partire da messaggi irrisolti e raccomandazioni. Non aveva ricevuto alcun `finding` del critico. Il controllo deterministico ha rifiutato tutte e quattro le risposte, ma l'errore generico non lo aiutava a capire che il campo doveva restare vuoto.

Dopo avere chiuso quella raccolta, è stata applicata una correzione: `revision_responses` viene mostrato nello schema solo quando esistono problemi assegnati; il prompt dichiara esplicitamente che non ce ne sono e distingue messaggi e raccomandazioni dai problemi del critico. L'errore deterministico specifica `[]` o omissione. Verifica: **38 test mirati superati**, Ruff superato. La ripresa 3 congela nuovi hash e registra `updated_contract=true`: i risultati non sono attribuiti allo stesso identico codice della ripresa 2.

Con questa correzione il progettista ha concluso in una sola chiamata. Il progetto ha `flowgraph_recipe=null`, quindi rimane teorico e non compilabile tramite il compilatore attuale.

## Revisione reale e falsi rilievi

Il critico ha usato quattro chiamate: tre output avevano riferimenti JSON inesistenti, poi una revisione formalmente valida ha restituito `revise`. Il codice ha correttamente passato la revisione ai responsabili. Nessuna chiamata a tool, neppure dal critico: nel tentativo 5 tutte le 38 azioni del modello sono `finish`.

Il giudizio contiene errori verificabili. Afferma che nessun nodo dipende da `context_preparation` e chiede di aggiungerlo a Generazione. Il progetto ricevuto contiene già:

```json
{"id":"generation","depends_on":["context_preparation"],"inputs":["prompt_completo"]}
```

Il critico cita perfino quel campo nel proprio check e poi lo contraddice nel rilievo. Questa è una lettura semantica errata dei dati già presenti; un tool aggiuntivo non era necessario per rilevare la dipendenza. Chiede inoltre `require_sources` e `citation_policy` come parametri della configurazione generativa, mentre `GenerateConfig` espone soltanto `model` e `max_output_tokens` e il grounding è gestito dal runtime. Per un'affermazione sulle capacità del nodo, consultare `describe_node(generate)` sarebbe stato pertinente se il contratto non era nel suo contesto. Il critico non lo ha fatto.

Le osservazioni su tabelle e supporto delle citazioni sono ipotesi/rischi da controllare, non fallimenti osservati della pipeline. Il corpus e le policy erano disponibili; non è stato eseguito un benchmark. Un percorso JSON valido continua a non garantire che il giudizio sia sostenuto da quel percorso.

## Riparazione attivata e nuovo errore

Il critico assegna problemi a Progettista, Prompt e Documenti. Documenti viene riaperto e, per dipendenza, anche Chunking, Classic RAG, Contesto e GraphRAG. I primi quattro ruoli concludono. GraphRAG non propone candidati e ripete `configuration_status=proposed`, con motivazioni che descrivono chunking anziché il proprio dominio. Il backend lo rifiuta quattro volte perché servono candidati GraphRAG oppure `not_needed|blocked` con motivazione. Il job termina `failed` prima di raggiungere Prompt e il nuovo progetto.

Il messaggio di errore del job è: «Limite di passi raggiunto per Esperto GraphRAG: Output non valido: Fornisci configurazioni oppure configuration_status=not_needed|blocked con configuration_reason esplicita».

Questo rivela anche un limite del nodo di riparazione: esegue gli specialisti in sequenza dentro un singolo nodo LangGraph. Gli eventi e le operazioni dei ruoli conclusi sono persistiti, ma il loro aggiornamento dello stato condiviso viene pubblicato solo quando tutto il nodo conclude. Se un ruolo fallisce, `round` e `design_revision_history` nel report restano alla versione precedente. Inoltre `phase=finished` viene scritto dopo il critico prima che il ciclo di riparazione sia concluso: lo stato del job rimane `running`, ma l'etichetta della fase è fuorviante.

## Cosa dimostra questa prova

Il ritorno da revisione negativa ai responsabili funziona con chiamate reali; il completamento del ciclo non è riuscito. La revisione del critico non è affidabile solo perché contiene riferimenti validi. L'assenza di tool va valutata decisione per decisione: leggere informazioni già ricevute non richiede tool, affermare capacità di un nodo senza conoscerne il contratto richiede consultazione o dichiarazione di incertezza.

Prossimi interventi motivati dalle evidenze: verificare deterministicamente i rilievi su dipendenze e parametri; inviare solo problemi coerenti ai responsabili; dare alle riattivazioni per dipendenza un incarico e lo stato precedente del dominio; rendere ogni riparazione specialistica un passaggio con checkpoint indipendente; distinguere correttamente fase di revisione e fine lavoro. La domanda irrisolta di Query a Prompt della prima parte rimane registrata.

[Risultato finale con eventi](resume-3/pilot-result.json), [ledger cumulativo](resume-3/pilot-provider-calls.json), [protocollo della correzione](resume-3/resume-protocol.json). Le riprese sono state eseguite con `scripts/resume_advisor_design_specialists.py`; il tetto del provider è 51 chiamate e 0,10765 USD **inclusivi** delle prime 21 chiamate del tentativo 5.
