# Diagnosi di tool e collaborazione del counselor

Indagine del 10 novembre 2026 con il workflow Caveman investigate-first. Solo lettura del codice e degli artefatti della run reale; una prova offline con risposte programmate. Zero nuove chiamate OpenRouter. Nessuna modifica al codice del prodotto.

## Conclusione

L'assenza di chiamate ai tool non deriva da un blocco di esecuzione osservato. In tutte le 23 risposte il modello sceglie `action=finish`; non ci sono tentativi di tool, rifiuti di tool o budget tool esauriti. Il contratto rende le consultazioni facoltative, fornisce già molte informazioni e accetta report incompleti rispetto alle decisioni desiderate. Inoltre la revisione teorica è intenzionalmente scollegata da costruibilità ed esecuzione. La run mostra errori di interpretazione e collaborazione che i soli schemi JSON non rilevano.

## Evidenze riproducibili

[evidence.json](evidence.json) elenca per ogni chiamata reale ruolo, tool ricevuti, passi disponibili, azione e file del payload originale. Include i messaggi effettivi e gli eventi di consegna. [offline-probe.json](offline-probe.json) conserva l'esito della prova programmata del protocollo tool. Gli originali rimangono in [attempt-4](../attempt-4/).

Il critico ha ricevuto `describe_node` e `list_resources` nei primi tre tentativi. Nel quarto, dopo tre errori nei riferimenti, il runtime toglie i tool e richiede la conclusione. Il suo budget non era esaurito prima del primo tentativo. Il modello riceve le definizioni dentro il JSON del messaggio, tramite un protocollo applicativo `action=tool`; non vengono usate le chiamate funzione native del provider. Questo protocollo è implementato e la prova offline ne verifica il percorso per il critico: due turni programmati, `describe_node(generate)` eseguito, risultato presente nella cronologia con `ok=true`, risposta finale validata. Questa prova non misura la capacità del modello di scegliere il tool o giudicare il progetto.

## Meccanismi accertati nel codice

1. **Il critico riceve un incarico ristretto.** In `runtime.py`, modalità `design` sostituisce la guida generale del critico con una revisione dei sei criteri di coerenza. Il prompt dice esplicitamente che qualità empirica e costruibilità del Flowgraph sono escluse. A tutti dice: «Usa i tool solo per informazioni mancanti, evitando di rileggere dati gia presenti». Il payload contiene già progetto, profilo e report. Non usare tool può quindi rispettare le istruzioni: non è di per sé un errore.

2. **I tool del critico coprono poco l'incarico semantico.** `tools.py` consente al critico `describe_node`, `inspect_graph`, `list_resources`; il filtro della modalità teorica elimina `inspect_graph`. Mancano lettura diretta dei passaggi e un'operazione per chiedere chiarimenti agli specialisti. `DesignReview` non ha messaggi indirizzati agli specialisti. Le fonti citabili nei check sono soltanto `goal`, `pipeline_design`, `corpus_profile`: non esiste una fonte strutturata per una nuova osservazione da tool o per i report specialistici.

3. **Validare i riferimenti non valida il giudizio.** `check_review_references` risolve i percorsi e restituisce esplicitamente `semantic_support=not_verified`. Il critico può correggere un percorso e mantenere un ragionamento errato. È successo tre volte prima del giudizio favorevole. L'inferenza locale del reranker e la distinzione fra presenza dell'ID e supporto fattuale rimangono nel progetto/revisione finale.

4. **Il primo errore nasce nell'analista.** L'input originale impone tutti i modelli via OpenRouter; `method_rules.model_gateway` include esplicitamente embedding e reranking. Già la prima risposta dell'analista impone invece «Il parsing dei documenti, la ricerca BM25, il reranking e l'orchestrazione devono avvenire localmente». Gli specialisti ricevono questo requisito e lo ripetono. Il progetto propone un cross-encoder locale senza modello preciso; il critico approva. L'analista di consolidamento aggiunge inoltre BM25 come requisito di retrieval, benché fosse una scelta tecnica da valutare. La propagazione è osservabile; manca una provenienza strutturata che distingua requisito utente, regola del prodotto, ipotesi e raccomandazione tecnica.

5. **I messaggi non realizzano ancora il confronto desiderato.** Tutti i 12 messaggi vanno a `context`; due sono automessaggi di `context`. L'esempio `CONTRACTS['ExpertReport']['messages']` usa proprio quel destinatario. Questo è un possibile fattore di imitazione, non una causalità dimostrata senza confronto controllato. Diversi specialisti ripetono la stessa domanda sulla rappresentatività del campione, argomento pertinente soprattutto a Documenti. Non esistono ID della domanda a cui rispondere, stato di risoluzione o validazione del destinatario rispetto al mittente. La fase di discussione rilancia tutti gli specialisti pianificati, anche quelli senza nuovi messaggi; nella trace solo Contesto riceve inbox non vuote. Il supervisore pubblica poi un messaggio quando la discussione è già chiusa: non segue un nuovo turno per rispondergli.

6. **La completezza dei report non è obbligatoria per dominio.** I campi candidati hanno default vuoto. Prompt riceve l'istruzione di fornire `generation_candidates` per un nodo generate, ma conclude senza fornirli. Lo schema lo accetta. Il progettista tenta un riferimento Prompt inesistente; il codice lo rifiuta, ma al tentativo successivo il modello elimina la ricetta (`flowgraph_recipe=null`) e il progetto rimane accettabile come teorico. L'assenza di una specifica GraphRAG, invece, è compatibile con la raccomandazione di non usarlo: non va trattata automaticamente come errore.

7. **Il ciclo di revisione desiderato non esiste nella modalità teorica.** `workflow.py` termina dopo `review_design`, anche se il verdetto è negativo. Il critico non rimanda il problema a progettista e specialista. I quattro tentativi interni sono correzioni del formato/contratto dello stesso agente, non cicli di confronto fra agenti.

## Ipotesi e limiti

Il payload del critico è circa 77 KB e quello del progettista circa 79 KB nella rappresentazione JSON salvata. Ripetizioni, report generici e definizioni condivise possono disperdere l'attenzione. Non è provato che la dimensione sia la causa: il contesto non risulta troncato e le risposte terminano con `stop`. Non è stato confrontato un altro modello. Da questa singola run non si può attribuire il problema a Qwen anziché al contratto, né stabilire che il tool calling nativo migliori il risultato. I tool esclusi dalla modalità teorica includono intenzionalmente probe e preparazioni: non sono permessi mancanti da riattivare indiscriminatamente.

## Correzioni proposte, in ordine

1. Rendere esplicita la provenienza dei requisiti e verificare che raccomandazioni tecniche non diventino vincoli. Separare produzione futura, capacità eseguibili attuali e vincoli di questa richiesta. Questo affronta il primo errore osservato.
2. Dare al critico un controllo di contraddizioni fra richiesta originale, regole, specifiche e progetto. Richiedere per ogni problema componente, fonte, motivo, specialista competente e risultato atteso. Controllare deterministicamente i vincoli rappresentabili; lasciare esplicita l'incertezza semantica.
3. Correggere il protocollo dei messaggi: esempio neutro, destinatario pertinente, niente automessaggi, domanda identificata e risposta collegata; distinguere consultazione da semplice raccomandazione. Consegnare le richieste finali del supervisore oppure registrarle come irrisolte.
4. Per ogni decisione richiedere una specifica valida o una motivazione strutturata di esclusione/blocco. Non rendere obbligatoria una chiamata tool quando il contratto completo è già nel contesto. Richiedere una consultazione quando manca un'informazione necessaria, registrando quale evidenza sostiene la decisione.
5. Aggiungere un ritorno limitato dal critico a progettista e specialista, con esiti e dissensi registrati. Tenere distinta l'approvazione teorica dalla compilabilità e dalla qualità misurata. L'eventuale superamento del dissenso del critico non deve scavalcare validazioni deterministiche.

Prima di altre spese: prove offline per contrasto fra regola e requisito, tool selezionato e risultato consegnato, messaggi instradati e risposti, specifica obbligatoria o blocco esplicito, giudizio negativo rimandato ai ruoli interessati. Solo dopo, una nuova run reale con protocollo congelato e budget autorizzato può misurare se questi cambiamenti migliorano il comportamento.
