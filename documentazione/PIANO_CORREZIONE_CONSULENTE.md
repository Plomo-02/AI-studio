# Analisi e correzione degli errori del counselor

Piano dell'8 novembre 2026. **Primo blocco offline eseguito e un pilota teorico
reale completato** con budget esplicito. Le fasi successive restano un programma
di lavoro. [Consuntivo e limiti](ANALISI_ERRORI_CONSULENTE.md).
Riferimenti: [campagna reale Mac](VALUTAZIONE_MACOS_DEV.md),
[progetto teorico e Flowgraph](PROGETTO_TEORICO_FLOWGRAPH.md),
[stato implementato](STATO.md).

Aggiornamento del 9 novembre: [corretto un primo gruppo di difetti del protocollo](CORREZIONI_PROTOCOLLO_CONSULENTE.md)
emersi nell'audit delle interazioni. Schemi tool, ordine/routing dei messaggi,
feedback diretto del verificatore e limite tool sono verificati con regressioni
offline. Suite 419 superati/uno escluso Windows; nessuna nuova valutazione LLM.
Questo intervento non chiude le fasi sperimentali o il compilatore previsti sotto.

Successiva [rivalutazione dev autorizzata](valutazioni/rivalutazione-protocollo-2026-11-09/README.md):
58 tentativi, subtotale noto 0,020839782 USD, un costo sconosciuto. Ricompaiono
alternativa con inferenza locale, obiezioni strutturali non fondate e porte
incompatibili. Emerge anche `resources_ready=true` accanto a `can_run=false`
per un KG non selezionato. Prima delle nuove correzioni, risolvere stato delle
risorse e topologie tipizzate; il limite prudenziale ha lasciato incompleta la
memoria. Il prodotto non è stato modificato durante la raccolta.

## Risultato atteso

Localizzare gli errori senza mescolare quattro domande:

1. La pipeline proposta è coerente con obiettivi, corpus e vincoli?
2. La traduzione in Flowgraph conserva le scelte della proposta?
3. Il Flowgraph è costruibile ed esegue il percorso dichiarato?
4. Il sistema risultante migliora una baseline valida per qualità, citazioni,
   astensione, costo o latenza?

Un successo a un livello non certifica il successivo. Il canvas deve continuare
a rappresentare il workflow realmente eseguito. Ogni fase conserva artefatti e
impronte; una correzione della fase successiva non riscrive il progetto precedente.

## Punto di partenza verificato

- Novera semplice: l'assemblatore ripete quattro volte un collegamento a una
  porta inesistente. Il nodo `generate` è dichiarato `agent`, ma riceve
  `context.context` sulla porta `context`.
- Novera GraphRAG: errori iniziali di collegamento, risorse da preparare e
  candidati esclusi dal confronto per `capability_gaps`. Il critico attribuisce
  a GraphRAG locale vincoli operativi non corrispondenti al motore.
- MultiHop: candidati eseguibili misurati, ma il critico richiede pesi BM25 e
  filtri non supportati e contesta una multi-query consentita. Il verificatore
  approva descrivendo un boosting non configurato.
- Esperti: osservati parametri chunking fuori limite, argomenti di `graph_probe`
  nella forma errata, campi parsing/memoria non validi nel report GraphRAG,
  JSON del ruolo prompt incompleto e messaggio oltre il limite di lunghezza.
- Memoria: costruzione bloccata da massimo pianificato 12 richieste contro
  budget 10 nel test. Calcolatrice effettivamente chiamata e risultato 462,
  finale rifiutata dal runtime precedente per assenza di citazioni.

Sono osservazioni su queste run. Non costituiscono una classifica generale
dei sottoagenti. I ruoli usavano lo stesso modello; contesto, compito,
contratti, limiti e dipendenze contribuiscono al risultato.

Già implementati: modalità teorica separata con revisione/export, errori delle
porte dettagliati, template e schemi forniti all'assemblatore, audit preservato
sul fallimento, politica opt-in per calcoli verificati e budget del test portato
a 20 richieste. Ultima suite: 388 superati/uno escluso Windows. Queste prove
locali non attestano il miglioramento delle nuove proposte LLM.

## Registro degli errori e ipotesi da verificare

| ID | Errore osservato / responsabile immediato | Causa da verificare | Correzione prevista | Prova di chiusura |
| --- | --- | --- | --- | --- |
| E01 | Porte, parametri e binding errati / assemblatore | Generazione libera del Flowgraph; feedback precedente poco preciso; mancata applicazione dei contratti | Traduzione vincolata con mapping tecnico esplicito e template validati | I casi storici sono rifiutati con errore localizzato; le fixture supportate producono Flowgraph validi e fedeli |
| E02 | Report o tool non conformi / chunking, GraphRAG, prompt | Contratti ampi e output non conformi anche con schema nel contesto; forma degli argomenti ignorata | Contratti pertinenti al ruolo, payload più brevi, errori con percorso del campo; riparazioni limitate alla parte errata | Fixture di confine e argomenti storici passano/rifiutano come previsto; una chiamata non valida non esegue il tool |
| E03 | JSON incompleto / ruolo prompt | Causa non ancora dimostrata: distinguere risposta malformata, limite output e problema del trasporto | Conservare motivo di conclusione e limiti effettivi; ridurre verbosità prima di aumentare budget | Ogni caso è classificabile dai dati; nessuna attribuzione al limite token senza evidenza |
| E04 | Rifiuto di candidati validi / critico | Confusione fra fasi, vincoli operativi e capacità disponibili; requisiti inventati | Obiezioni riferite a requisito, artefatto o regola concreta; controlli deterministici separati dai pareri | Accetta i controlli positivi; un'ipotesi non supportata non diventa un impedimento strutturale |
| E05 | Approvazione con fatti inventati / verificatore | Verifica basata su riepiloghi o affermazioni del modello invece che sui parametri effettivi | Verifica del candidato esatto, della sua versione e delle misure con il suo ID | Rileva i difetti deliberati; nessuna approvazione fondata su parametri o misure assenti |
| E06 | Candidato non misurato perché privo di misure / assemblatore e orchestrazione | `capability_gaps` mescola funzionalità assenti, preparazioni e incertezze sperimentali | Stati distinti per capacità, risorse, compilazione e misure | Una misura mancante permette di pianificare il benchmark; una risorsa assente indica la preparazione necessaria |
| E07 | Proposta approvata ma costruzione bloccata / configurazione del test | Stima dei consumi disponibile troppo tardi | Preflight del piano eseguibile contro i limiti dichiarati, senza aumento automatico | Il caso 12 contro 10 viene spiegato prima della costruzione; lo stesso piano con budget sufficiente passa il controllo |
| E08 | Tool corretto, finale rifiutata / runtime agente | Politica delle citazioni e formato della finale non allineati | Conservare l'eccezione numerica verificata e il grounding delle affermazioni documentali | Calcolo valido accettato; numero diverso o prosa fattuale senza fonti rifiutati; astensione e sessioni corrette |
| E09 | Confronto non discriminante / protocollo | Novera ha già copertura massima; baseline debole e controllo forte possono essere confusi | Novera come regressione, MultiHop dev per confronto; baseline e budget dichiarati per ogni misura | Report separati per retrieval e risposte, con cutoff/contesto comparabili e fallimenti nel denominatore |

I meccanismi già visibili nel codice sono distinti dalle ipotesi. In particolare,
il trasporto attuale richiede `json_object`; lo schema del ruolo viene passato
nel prompt e validato nel backend. Non equivale a far rispettare ogni vincolo
dello schema durante la generazione. Non attribuire quindi ogni errore alla
mancanza dello schema o alla capacità del modello senza un esperimento isolato.

## Fase 1 — Ricostruire gli errori precedenti, senza inferenza

Primo blocco operativo, limitato ai report già presenti.

1. Normalizzare eventi, ledger e proposte delle quattro run Mac in un registro
   locale. Conservare scenario, lavoro, ruolo, fase, tentativo, input/output
   pubblici, impronte, errore, durata e costo riportato oppure sconosciuto.
2. Separare errore iniziale, correzione riuscita e fallimento terminale. Contare
   errori per invocazioni dello stesso ruolo, non sul totale delle chiamate.
3. Collegare ogni errore alla validazione o alla regola del codice che lo ha
   prodotto. Segnare quando manca evidenza per stabilire la causa.
4. Estrarre fixture minime dalle proposte fallite e riprodurre i validatori.
   Conservare l'originale; non usare i quesiti holdout storici per disegnare fix.
5. Aggiungere alla diagnostica futura i dati mancanti per E03: motivo di fine
   risposta, limite output, modello/provider effettivi e versione del contratto.
   Il trasporto oggi controlla `finish_reason`, ma non lo conserva come campo
   diagnostico esplicito. Non ricostruire valori assenti retroattivamente.

**Consegna:** registro con collegamenti alle prove e fixture ripetibili.
**Uscita:** ogni errore censito ha categoria, conseguenza e prova riproducibile,
oppure un limite informativo esplicito. Costo modello: zero.

## Fase 2 — Valutare il progetto teorico e il revisore

Il nuovo percorso `design` è il punto di ingresso. Prima si verifica il suo
contenuto; la forma JSON valida da sola non basta.

Preparare sei brief dev, con requisiti espliciti e casi di comportamento atteso:

1. RAG semplice con citazioni, senza necessità di memoria.
2. Risposta che collega dipendenza e ownership fra documenti.
3. Risposte documentali e calcolo, con politiche delle fonti distinte.
4. Conversazione con riferimenti contestuali e isolamento delle sessioni.
5. Domanda senza risposta e contenuto documentale con istruzioni non affidabili.
6. Confronto fra articoli e date su MultiHop, senza prescrivere filtri inesistenti.

Per ciascun brief preparare una coppia di progetti di controllo: uno compatibile
con i requisiti dichiarati e uno con un difetto deliberato e localizzato.
Sono 12 fixture, **non 12 risposte reali del counselor**. Gli errori oggettivi
derivano dai requisiti e dai difetti inseriti. I giudizi architetturali ambigui
restano da discutere; non diventano verità solo perché scritti da un altro LLM.

Il revisore deve distinguere:

- Requisito coperto, requisito mancante e informazione insufficiente.
- Capacità desiderata nella proposta ideale e disponibilità nel prodotto.
- Complessità giustificata e ipotesi da confrontare sperimentalmente.
- Criterio di accettazione futuro e risultato realmente misurato.

Correzioni previste: obiezioni con riferimento verificabile a requisito,
componente, campo o regola; separazione tra impedimento e suggerimento;
controlli di schema/capacità applicati dal codice nella fase pertinente.
Un progetto teorico può dichiarare un'estensione futura senza essere bocciato
perché il prodotto non la implementa. La conversione deve poi segnalarla.

**Misure:** copertura dei requisiti, affermazioni non supportate, rifiuti dei
controlli positivi e approvazioni dei controlli difettosi, qualità delle spiegazioni.
**Uscita:** nessuna contraddizione con i contratti nei controlli oggettivi;
scelte opinabili esplicite e motivate; risultati sulle fixture riportati senza
generalizzarli alla qualità di qualsiasi progetto.

Una prima proposta LLM reale userà un solo brief dev, con input e versione del
contratto congelati. Solo dopo l'ispezione si amplia ai sei brief e, se serve,
a repliche per verificare stabilità. Stima e budget prima delle chiamate.

## Fase 3 — Rendere verificabile la conversione in Flowgraph

Si avvia dopo la valutazione dei progetti teorici. Il nuovo compilatore non è
ancora implementato. Quello esistente prepara risorse e salva grafi già forniti
dal modello: non traduce il nuovo `PipelineDesign`.

Limite del contratto attuale: `approach` e parte delle scelte sono testo libero.
Un JSON ben formato non rende automaticamente queste descrizioni compilabili.
La traduzione deve esplicitare algoritmo, parametri, risorse e comportamento
prima di creare le porte del Flowgraph. Le ambiguità restano punti da chiarire.

Percorso proposto:

1. Versionare il progetto teorico e fissarne l'impronta.
2. Esplicitare il mapping tecnico di ogni componente. Un'eventuale proposta
   LLM del mapping rimane soggetta a schema e controlli; non è il compilatore.
3. Generare il Flowgraph con codice e template, limitandosi alle scelte supportate.
4. Produrre un rapporto: componenti mappati, decisioni/parametri applicati,
   preparazioni, ambiguità e capacità non supportate.
5. Rifiutare omissioni, sostituzioni o cambiamenti silenziosi del progetto.

Ordine delle fixture: RAG BM25 lineare; poi memoria/calcolatrice; infine
GraphRAG con risorse compatibili. Nessuna generazione libera di tutte le porte
e nessuna attivazione automatica di un nuovo indice.

**Uscita:** tutte le fixture dichiarate supportate producono struttura valida e
copertura delle scelte; quelle non supportate si fermano con una spiegazione.
Ripetere la compilazione dello stesso input restituisce lo stesso risultato
semantico, salvo ID di artefatti operativi documentati. Questo prova il
compilatore sulle fixture, non la qualità del progetto o del retrieval.

## Fase 4 — Correggere orchestrazione, contratti ed esecuzione

Interventi separati, ciascuno con regressione del caso osservato:

- **Contratti dei ruoli:** ridurre campi non pertinenti e dimensione dei report;
  mostrare i limiti reali. Non correggere valori arbitrari silenziosamente.
- **Tool:** esempio valido della forma completa degli argomenti; validazione
  prima dell'esecuzione e feedback sul campo errato. Tentativi limitati;
  nessun retry indefinito o effetto duplicato.
- **Stati:** distinguere struttura non valida, capacità assente, risorsa da
  preparare, benchmark non ancora eseguito e qualità insufficiente. E06 non
  deve impedire proprio l'esperimento necessario a risolvere l'incertezza.
- **Budget:** preflight sul piano effettivo; il superamento richiede una scelta
  esplicita fra ridurre complessità e aumentare limite, mai un aumento automatico.
- **Fonti e tool:** verificare dal vivo la correzione aritmetica già provata
  localmente, conservando citazioni per la prosa documentale e astensione valida.

**Uscita:** costruzione, salvataggio/rilettura e prova funzionale riusciti;
trace coerente con il Flowgraph; difetti negativi rifiutati al livello previsto.
I fallimenti restano nel report anche quando il tentativo successivo riesce.

## Fase 5 — Confrontare sistemi validi e verificare l'utilità dei sottoagenti

Si misurano solo candidati costruiti e identificabili, mantenendo anche le
statistiche dei candidati falliti prima del confronto.

**Baseline e candidati:** BM25 ben configurato; GraphRAG valido quando pertinente;
per la conversazione, rewrite+retrieval e agente semplice prima del loop revisore.
Stessi documenti, modello, domande dev, politica delle cache e limiti comparabili.
Se cambiano top-k o contesto, dichiarare la differenza e separarne l'effetto.

**Misure separate:**

- Retrieval: Recall@5 e copertura nel contesto, con numero di domande effettivamente
  valutabili. Novera come regressione; MultiHop dev per una difficoltà maggiore.
- Risposte: correttezza, supporto documentale, riferimenti validi, astensione,
  calcolo verificato e isolamento delle sessioni. Una citazione valida non
  dimostra da sola che l'affermazione sia supportata.
- Affidabilità: validità al primo tentativo, riparazioni, costruzioni riuscite,
  esecuzioni completate e rifiuti/approvazioni errati del revisore.
- Consumi: costo e tempo dell'intera consulenza, preparazione e singola query.
  Costi sconosciuti restano sconosciuti; errori non esclusi dal denominatore.

Confrontare poi progettista diretto, analista+progettista e percorso con revisore,
con criteri e input congelati. Il revisore/loop va mantenuto solo se il beneficio
osservato giustifica costo e latenza. Piccoli campioni o singole repliche restano
evidenza esplorativa; non dichiarare superiorità statistica.

Le domande dev già usate per correggere/selezionare non diventano una verifica
indipendente. Holdout mai passato ai progettisti o impiegato per aggiustare i
progetti; un'eventuale verifica finale resta separata dopo il congelamento.

## Tracciamento e decisioni

Langfuse e artefatti locali devono consentire di risalire dal risultato a:
brief, modello/ruolo, tentativo, versione dei contratti, progetto teorico,
mapping tecnico, Flowgraph, risorse, run e misura. Le chiavi e il reasoning
privato rimangono esclusi.

La vista di analisi deve includere anche lavori `incomplete`, rifiuti di schema
recuperati e misure assenti: il solo filtro Langfuse `ERROR` non copre tutti i
fallimenti di prodotto. Una consegna JSON completata non significa proposta
coerente, compilata o sperimentalmente valida.

Ogni correzione avrà: errore di partenza, ipotesi, cambiamento circoscritto,
prova prima/dopo e limite residuo. Nei confronti causali cambiare un fattore
per volta e conservare la versione precedente degli artefatti.

## Primo blocco da eseguire

1. Registro e fixture delle run esistenti: E01, E02, E04, E05, E06.
2. Coppie di progetti teorici con difetti noti e rubriche per i sei brief.
3. Diagnostica di E03 e controlli oggettivi dei revisori.
4. Prima proposta teorica reale su un solo dev, dopo stima e budget.

Questo blocco non include l'intera roadmap o il nuovo compilatore. Non richiede
nuovi dataset privati o modelli diversi. Le parti offline costano **zero USD
di inferenza**. Prima di qualsiasi nuovo benchmark OpenRouter verranno presentati
stima, limite di chiamate/token e budget da autorizzare.

## Consuntivo del primo blocco

- Registro di 143 richieste archiviate; tutte le 82 risposte completate del
  consulente associate agli eventi, senza ambiguità o duplicazioni di chiamate cache.
- Tredici fixture riproducibili: otto errori assemblatore, quattro di report/tool,
  un JSON non valido. Quattro audit di affermazioni dei revisori/orchestrazione.
- Dodici controlli teorici preparati, aspettative esplicite; revisioni reali
  non raccolte, punteggio mantenuto `null`.
- Diagnostica E03 e controlli dei riferimenti nelle nuove revisioni implementati.
- Un pilota teorico autorizzato fino a 0,03 USD: tre chiamate, 0,00131814 USD,
  nessun Flowgraph eseguito o holdout utilizzato. Il revisore approva, ma la
  verifica tecnica successiva individua requisiti inventati, contraddizione
  locale/OpenRouter e confusione delle metriche.
- Rimossi i tipi di nodo dal contesto teorico dell'analista, preservati i vincoli
  nei chiarimenti e condivise regole metodologiche fra i ruoli. Queste ultime
  correzioni passano i test locali; nessuna seconda proposta LLM eseguita.

E01 non è chiuso: il nuovo compilatore resta da implementare dopo la valutazione
del progetto. E04/E05 hanno controlli formali più forti, ma qualità semantica da
misurare. E06 resta aperto. Il consuntivo non dichiara risolta l'intera roadmap.
