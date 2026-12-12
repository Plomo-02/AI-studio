# Validazione di FlowGraph e preparazione al rilascio

## Ambito e giudizio

La review prende come riferimento `d0662e7`, il commit precedente ai dieci ticket FlowGraph. La verifica copre anche le modifiche locali incluse nel candidato al push. Il percorso pilota comprende Python, HTTP, un agente ReAct, un agente con strategia interna, due revisioni, un Router opzionale e una citazione apribile.

**Giudizio.** Adatto a una beta privata per uso locale e con autori di grafi fidati. Il canvas copre l'intero ciclo dalla creazione all'analisi di una run. La qualità del percorso principale è buona. Aggiornamento delle risorse, compatibilità dei collegamenti annidati e ripetibilità delle dipendenze hanno ancora casi aperti. Il numero di test passati misura la copertura automatica eseguita, non la maturità di rilascio.

| Area | Valutazione |
| --- | --- |
| Composizione | Agenti, azioni, condizioni e ripetizioni funzionano nel percorso pilota. |
| Usabilità | Editor unico, libreria e trace verificati su desktop e a 390 px nei piloti mirati. Resta la matrice browser e accessibilità. |
| Ripetibilità | Revisioni, trace e scheda tecnica conservano il contesto della run. Alcune risorse modificabili richiedono snapshot o fingerprint. |
| Manutenibilità | Test su API, persistenza e funzioni UI. La concentrazione di responsabilità in `GraphStudio.tsx` aumenta il costo delle modifiche. |
| Distribuzione | Licenza AGPL e guida presenti. GitHub è privato al momento della verifica. La CI attuale esegue lint, test e build su Ubuntu. |

### Evidenze del candidato

- Suite Python offline — 707 passati, 3 saltati.
- Frontend — 114 Vitest passati, typecheck e build Vite riusciti.
- Ruff e verifiche helper del grafo riusciti.
- Pilota desktop e a 390 px riuscito sulla build candidata, con due revisioni, trace storico, citazione ed export tecnico.
- Suite Chrome del workbench non completata. I tre scenari si fermano sui selettori di Validazione, template FlowGraph e allowlist OpenRouter. Allineare il test al percorso reale e rieseguire l'intera suite prima del tag.
- I piloti mirati verificati nella fase di implementazione coprono anche revisione immutabile, annullamento nel canvas interno, timeout HTTP, cancellazione e trace della seconda iterazione.
- Le caselle seguenti sono il piano di accettazione. Registrare SHA, browser, sistema operativo, esito ed eventuale run ID per ogni prova. Usare fixture sintetiche e provider simulati per la matrice offline.

## Test funzionali

### Installazione e workspace

- [ ] Clonare in una directory vuota su macOS e Linux. Seguire il [Quick Start](../README.md) con Python 3.12 e Node 24. Avviare il server e aprire l'app dal browser.
- [ ] Ripetere l'avvio con un workspace vuoto senza chiavi API. Importazione, canvas ed errori devono essere utilizzabili prima della configurazione del provider.
- [ ] Caricare una copia di un workspace precedente. Verificare draft, grafi, indice attivo, conversazioni, run e citazioni dopo aggiornamento e riavvio.
- [ ] Modificare lingua e tema, rinominare e salvare un grafo, riavviare il server. Controllare persistenza e assenza di perdite.
- [ ] Aprire lo stesso workspace da due schede. Salvare una bozza e verificare gestione dei conflitti, ricarica e recupero.

### Documenti, indice e provider

- [ ] Importare almeno Markdown e PDF. Percorso rapido con default, indice locale creato e attivo, una query BM25 con citazione apribile.
- [ ] Ripetere il flusso con PDF scansito, DOCX, XLSX, CSV, PPTX e HTML. Controllare metadati, limiti, messaggi e provenienza della citazione.
- [ ] Aprire le opzioni avanzate prima dell'indicizzazione. Verificare che un override di parsing, chunking o embedding compaia nell'indice prodotto.
- [ ] Preparare embedding con profilo locale valido, app spenta e modello non disponibile. Controllare abilitazione del pulsante, diagnostica e recupero dopo la configurazione.
- [ ] Eseguire BM25, denso e ibrido. Verificare errori per indice o embedding mancanti e assenza di ricerche sul vecchio indice.
- [ ] Provare profilo locale e profilo remoto simulato. Controllare ruoli, override per nodo, costo noto/parziale, timeout, credenziale assente e limite richieste.

### Canvas e flussi

- [ ] Eseguire agente terminale in workspace vuoto senza domanda. Aggiungere un nodo Domanda e verificare che diventi obbligatoria. Aggiungere retrieval e verificare il requisito dell'indice.
- [ ] Collegare due agenti. Il secondo riceve Answer, Evidence e campi strutturati. Il trace identifica nodo e campo su output non conforme.
- [ ] Collegare un campo Boolean a una porta incompatibile. La UI e il preflight bloccano lo stesso collegamento. Ripetere con edge importato, porta rinominata e nodo cancellato.
- [ ] Eseguire due grafi equivalenti con e senza Router. Forzare ciascun ramo del Router. Il ramo inattivo non esegue Python, HTTP o chiamate modello.
- [ ] Configurare Python con input collegato, output JSON e schema. Confrontare Prova e run. Provare opt-in spento, timeout, output invalido, risposta troppo grande e annullamento.
- [ ] Configurare HTTP POST con binding e risposta JSON. Provare successo, 4xx, 5xx, timeout, risultato non conforme e token assente. Verificare che Prova e run attribuiscano l'errore allo stesso nodo.
- [ ] Aprire strategia interna nello stesso canvas. Modificare collegamenti, annullare, ripristinare ed eliminare. Tornare al grafo esterno e verificare zoom, selezione e bozza.
- [ ] Collegare ingressi e uscite del nodo esterno. Verificare navigazione da errore di preflight al nodo interno con mouse e tastiera.
- [ ] Eseguire una Condizione con vero, falso e tipo sbagliato. Controllare ramo registrato e assenza di effetti sul ramo inattivo.
- [ ] Eseguire Ripeti con rifiuto al primo giro e approvazione al secondo. Verificare feedback, evidenze, citazione, consumo condiviso e trace per iterazione.
- [ ] Raggiungere il limite di Ripeti con entrambi gli esiti configurabili. Annullare la run tra i giri. La prossima iterazione non deve iniziare.

### Libreria, adozione e ripetibilità

- [ ] Salvare agente, Python e HTTP dall'ispettore. Cercarli, trascinarli, riaprirli dopo riavvio e usarli in due grafi.
- [ ] Personalizzare il binding di due istanze senza modificare la revisione del codice o il contratto. Confrontare i due trace.
- [ ] Pubblicare v2. Le istanze v1 restano fissate. Adottare v2 su un solo grafo, poi controllare run future e storico di entrambi.
- [ ] Adottare una revisione che rimuove un collegamento o cambia una porta. Verificare rifiuto con riferimento preciso, anche con una porta collegata soltanto tramite binding della strategia o di Ripeti.
- [ ] Cambiare URL, schema o timeout di una risorsa HTTP. Pubblicare nuova revisione nella stessa definizione. Verificare che v1 mantenga i valori precedenti e v2 adotti i nuovi.
- [ ] Modificare endpoint, skill o altra risorsa durante una run sospesa. La run corrente usa la configurazione iniziale. Il cambio rilevante distingue la chiave Auto-Tune della run successiva.
- [ ] Rimuovere una risorsa HTTP di un nodo scollegato o di un ramo inattivo. Il risultato selezionato continua a funzionare e il report spiega l'esclusione.
- [ ] Ripetere Auto-Tune due volte con stessi dati, modello e revisioni. Verificare cache hit. Cambiare solo una revisione o una dipendenza rilevante e verificare cache miss.
- [ ] Aprire dal trace i due passaggi omonimi dentro Ripeti. Verificare input, output e chiamate della giusta iterazione dopo aver modificato il draft.
- [ ] Confrontare due run, aprire la citazione e scaricare l'export di una run. Verificare snapshot, revisione, input e output effettivi. Usare una credenziale sintetica e controllarne l'assenza in API libreria, trace, export JSON, Markdown e log.

### Accessibilità, recupero e prestazioni

- [ ] Ripetere il pilota a 390 px e 1440 px, con zoom 200%, tastiera, Chrome e Firefox. Controllare focus, chiusura dei pannelli, breadcrumb, dialog e overflow.
- [ ] Ripetere il percorso principale con uno screen reader. Porte, errori, trace e pulsanti azione devono avere nomi comprensibili.
- [ ] Verificare entrambe le lingue per canvas, preferenze, errori, libreria, storico ed export. Una traduzione non deve cambiare il grafo salvato.
- [ ] Simulare perdita del server durante una run e retry dopo riavvio. Verificare stato storico, assenza di esecuzioni duplicate e possibilità di ripresa.
- [ ] Misurare apertura di un grafo da 30 e 64 nodi, salvataggio, preflight e apertura trace. Conservare p50/p95 e impostare soglie ripetibili prima del tag.
- [ ] Provare con archivio locale grande, spazio disco ridotto e file corrotti. Verificare errore operativo chiaro e integrità del workspace.

## Prima della release open source

1. **Chiudere le anomalie di review.** Credenziali negli URL della libreria, risorse di rami inattivi che bloccano l'esecuzione, adozione di revisioni con binding annidati, aggiornamento del manifest HTTP e versionamento delle dipendenze. Ripetere il relativo test di accettazione per ogni correzione.
2. **Controllare ciò che diventerà pubblico.** Verificare tutta la cronologia e il materiale già versionato, inclusi report, valutazioni e dataset. Rimuovere informazioni private o materiale senza permesso documentato. Verificare licenze e attribuzioni di dati, modelli e dipendenze. Il controllo mirato sul delta del push non sostituisce questo passaggio.
3. **Definire il perimetro supportato.** Documentare configurazione locale a utente singolo e autori fidati. Esplicitare limiti di isolamento di Python e MCP, opt-in, esposizione di rete e gestione credenziali.
4. **Rendere l'installazione ripetibile.** Verificare il Quick Start da clone pulito su macOS e Linux. Stabilire quali piattaforme dichiarare supportate e fornire un esempio riproducibile con corpus sintetico.
5. **Completare manutenzione e sicurezza.** Aggiungere `SECURITY.md` con canale privato e versioni supportate. Attivare controlli dipendenze e segreti e integrare il pilota browser nella CI. [Guida GitHub per la sicurezza del repository](https://docs.github.com/en/code-security/getting-started/quickstart-for-securing-your-repository).
6. **Preparare versione e distribuzione.** Scrivere changelog e note di migrazione, definire il comando di verifica e provare backup/ripristino. Creare tag e release dopo il via libera sulle verifiche e sulla pubblicazione.

## Standards

- **P1. Credenziali nella libreria HTTP.** Il salvataggio della revisione copia l'URL integrale nel manifest restituito dall'API. Il controllo URL consente query string. Una credenziale inserita nella query può quindi finire nella risposta e nello storage della libreria, contro la regola di [CONTRIBUTING.md](../CONTRIBUTING.md). Conservare la parte privata nella risorsa del workspace. [API libreria](../src/raglab/api.py#L520)
- **P1. Risorsa HTTP esclusa blocca la run.** Confermato offline. Con un endpoint mancante su un ramo escluso, il preflight consente la run e la query restituisce HTTP 500. Risolvere le risorse con lo stesso insieme di nodi del motore. [Risoluzione risorse](../src/raglab/graph_revisions.py#L85)
- **P2. Domanda obbligatoria rilevata solo dal piano.** Un nodo Domanda annidato rende `requires_question` vero. L'API controlla il solo livello esterno e accetta la richiesta vuota con HTTP 200 e run fallita. [Validazione della query](../src/raglab/api.py#L912)
- **P2. Previous perso in modalità con fonti.** Il nodo Risposta usa il ramo con fonti quando riceve Context o Evidence in modalità automatica. Quel ramo ignora l'Answer precedente collegato. [Generazione con fonti](../src/raglab/composable.py#L1538)
- **Manutenibilità.** Due sanitizzatori URL applicano criteri diversi per le credenziali incorporate. Riutilizzare una sola funzione. [Snapshot](../src/raglab/graph_revisions.py#L24) · [Scheda tecnica](../src/raglab/technical_export.py#L49)

## Spec

- **P1 · 06/07. Revisione persa dopo modifica interna.** Il ticket richiede nuova revisione della stessa definizione. Modificare la strategia interna cancella i riferimenti senza conservare la revisione sorgente. Il nuovo salvataggio può creare una definizione separata. [Editor della strategia](../frontend/src/strategyNavigation.ts#L117)
- **P1 · 06. Adozione incompleta nel sottografo.** Il ticket richiede il rifiuto delle revisioni con porte incompatibili. Il controllo considera gli archi del livello attivo e tralascia i binding del contenitore. [Adozione](../frontend/src/GraphStudio.tsx#L1698)
- **P1 · 06. Manifest HTTP di v2 obsoleto.** Il ticket richiede che l'adozione esplicita faccia usare la nuova revisione. Riprodotto via API con il payload dell'ispettore. Dopo aver modificato l'endpoint, la pubblicazione genera un nuovo ID che conserva il vecchio URL. [Salvataggio manifest](../src/raglab/api.py#L515)
- **P1 · 06/10. Dipendenze mutabili fuori dalla cache.** Il ticket richiede configurazione risolta a inizio run e cache distinta per dipendenze rilevanti. Modificare le istruzioni della stessa skill lascia invariata la chiave. Il runtime carica la skill quando arriva al nodo. [Esecuzione agente](../src/raglab/agent_runtime.py#L274) · [Firma cache](../src/raglab/graph_revisions.py#L216)
- **P2 · 03/10. Identità del nodo ambigua nel trace.** Il ticket richiede che trace e runtime trovino il nodo effettivo. Il prefisso usato per le iterazioni viene rimosso anche da ID validi di nodi. Il runtime HTTP può perdere la risorsa corrispondente. [Percorso runtime](../src/raglab/pipeline.py#L36)

Riepilogo — 5 rilievi Standards, priorità alla riservatezza della libreria HTTP. 5 rilievi Spec, priorità all'integrità delle revisioni e dei loro binding.
