# Dataset del consulente: analisi e prossima correzione

8 novembre 2026. La ricognizione iniziale seguente distingue codice, manifesto
e artefatti storici del PC. È stata successivamente eseguita una nuova campagna
**solo dev** Novera/MultiHop con budget autorizzato: vedere
[VALUTAZIONE_MACOS_DEV.md](VALUTAZIONE_MACOS_DEV.md) per risultati reali, costo,
log e correzioni. I risultati del 7 novembre restano separati; nessun holdout
è stato eseguito nella campagna Mac.

## Che cosa contiene Novera

`data/synthetic-advisor-v1/` contiene 16 Markdown inventati: otto runbook di
servizi e otto documenti trasversali (architettura, API, onboarding, ownership,
policy corrente/archiviata, glossario, esempio di istruzioni non affidabili).
Non sono PDF complessi o documenti privati. Nel setup Mac il tokenizer E5 e il
chunking 256/32 producono **24 chunk**: il problema di ricerca è piccolo.

- `golden.json`: 64 quesiti con risposta attesa, split, categoria, rispondibilità
  e citazioni letterali. Le citazioni vengono risolte in intervalli canonici,
  indipendenti dal chunking. 60 quesiti rispondibili; otto richiedono due fonti.
- `oracle.json`: gruppi di parole/numeri attesi, controllo lessicale supplementare.
  La loro presenza non dimostra da sola supporto semantico o correttezza completa.
- `conversations.json`: due conversazioni di due turni. Controllano riferimenti
  contestuali e separazione delle sessioni, non una memoria generale robusta.
- `manifest.json`: versione, licenza CC0, hash e dichiarazione di mancata
  revisione umana. Verificati 19/19 hash; le 60 annotazioni sono risolte dal backend.
- `scripts/build_advisor_dataset.py`: generazione deterministica; nessuna richiesta remota.

Distribuzione letta soltanto come metadati, senza usare le domande test per
progettare correzioni:

| Categoria | Dev | Test |
| --- | ---: | ---: |
| Dirette | 8 | 8 |
| Configurazione | 8 | 0 |
| Procedura | 8 | 0 |
| Tabelle | 0 | 8 |
| Lookup | 0 | 8 |
| Due fonti / multi-hop | 4 | 4 |
| Versioni | 2 | 2 |
| Senza risposta | 2 | 2 |

Lo split separa domande/attributi, non i documenti o il dominio. Le categorie
non sono distribuite allo stesso modo. Parte dei valori tabellari è duplicata
in prosa: una risposta corretta non dimostra necessariamente lettura della tabella.

Esempi **dev**: timeout di Aster (17 secondi); dipendenza di Aster da Boreal e
ownership di Boreal nel registro (team Lince); prezzo commerciale non documentato.
Sono utili per controllare una regressione, ma non sufficienti per stabilire
quale architettura sia migliore su documenti reali.

## Che cosa viene misurato

Lo script `evaluate_advisor.py` esegue tre richieste progettuali: pipeline semplice,
miglioramento con possibile GraphRAG, agente conversazionale con ricerca/calcolatrice.
Il dataset valuta il comportamento dei grafi prodotti; non contiene un gold standard
che prescriva la topologia corretta del consulente.

Nel confronto interno, `advisor/benchmarks.py:questions` esclude i casi senza
risposta quando l'obiettivo è retrieval/copertura. Lo script sceglie
`context_evidence_recall`, usa fino a otto quesiti per split e disabilita il
confronto nello scenario memoria (`evaluate=False`). Di conseguenza né la qualità
dell'astensione né il calcolo fanno parte dell'obiettivo che seleziona quei candidati.
Il test finale resta fuori dal contesto dei progettisti e dalla selezione.

All'esterno del ciclo, la campagna storica esegue il retrieval sui 32 test nei
grafi applicabili e otto risposte per configurazione, più conversazioni e calcolo.
Errori senza voto non vanno esclusi dal denominatore di successo; un voto medio
alto sui soli tentativi conclusi non significa affidabilità su tutti i casi.

## Perché fallisce

1. **GraphRAG: specifica non costruibile.** Riprodotti con i validatori correnti
   tutti e quattro i tentativi storici di `model-proposals.json`: parametri
   `seed_mode`/`traversal` non ammessi nel pianificatore, un ingresso obbligatorio
   scollegato e `max_candidates` inferiore al massimo top-k implicito. L'ultimo
   tentativo lega inoltre la risorsa indice `base` a un nodo che richiede un
   knowledge graph. Non è evidenza di cattiva qualità del retrieval GraphRAG:
   il candidato non arriva a essere eseguito.
2. **Contratti troppo affidati alla generazione libera.** Il contesto offre
   nomi dei parametri, default e porte; `describe_node` offre lo schema completo.
   Negli eventi storici dell'assemblatore risultano quattro chiamate agentiche e
   nessuna chiamata ai tool. Le informazioni complete non sono quindi consultate
   attraverso quel percorso. La validazione impedisce grafi scorretti, ma non
   garantisce che il modello riesca a correggerli. Questo suggerisce template
   validati e schemi pertinenti forniti direttamente; non prova da solo una causa unica.
3. **Nessun confronto BM25 migliorato / GraphRAG valido.** L'assemblatore ha
   proposto soltanto una famiglia GraphRAG. Il grafo di conoscenza disponibile è
   da co-occorrenze, non da relazioni semanticamente validate. Non si può dichiarare
   un beneficio dall'esistenza di dipendenze nel corpus o dal parere degli esperti.
4. **Citazioni: requisito globale incompatibile col calcolo puro.** In
   `agent_runtime.py` una finale senza citazioni, non dichiarata come astensione,
   viene rifiutata se `require_sources=True`, anche dopo un calcolo corretto.
   Riprodotto con calcolatrice locale e risposte simulate soltanto nei test.
   La politica deve distinguere affermazioni documentali e risultati di strumenti;
   togliere semplicemente l'obbligo globale indebolirebbe il grounding documentale.
5. **Astensione: il runtime già la ammette.** `abstained=True` con zero citazioni
   è valido anche con fonti obbligatorie; verificato da un test del loop.
   L'errore storico indica il rifiuto di una finale non citata e non riconosciuta
   come astensione, non l'impossibilità strutturale di astenersi. Non disponiamo
   del workspace privato con cui ricostruire l'intero worker fallito. Il loop
   conserva i tool del worker nel proprio audit soltanto dopo il suo ritorno:
   l'assenza di una chiamata dall'elenco finale non prova che non sia avvenuta.
6. **Ceiling e complessità.** Nella campagna storica semplice BM25 baseline e
   proposta coprono già tutte le evidenze sui 30 test rispondibili. Serve un
   corpus più difficile per misurare un beneficio. Il loop di memoria mostra
   latenza media circa tripla nel campione, senza confronto controllato con
   ReAct o rewrite+retrieval: la sua necessità non è dimostrata.

## Ordine di lavoro circoscritto

1. Rendere ripetibili setup e validazione offline senza chiavi: **eseguito**.
   Il dry run richiedeva una configurazione reale per accodare una prova poi
   annullata; ora un provider che rifiuta ogni inferenza consente il controllo
   senza credenziali. Nessuna risposta fittizia viene restituita.
2. Fornire all'assemblatore un template GraphRAG compilabile e i contratti dei
   nodi pertinenti, conservando la validazione rigida. Riprodurre i quattro
   errori su fixture strutturali; verificare binding e risorse prima del modello.
3. Costruire due candidati eseguibili, BM25 migliorato e GraphRAG, e confrontarli
   sui dev con risorse/modello/budget comparabili. Non scegliere dai test.
4. Definire una politica di citazione distinta per risposta documentale,
   risultato di calcolo e astensione; includere questi task nei controlli dev
   e conservare l'audit del worker anche quando la risposta viene rifiutata.
5. Confrontare il loop con ReAct e rewrite+retrieval a parità di modello e limiti.
   Ogni nuova valutazione con OpenRouter richiede prima stima e budget esplicito.

Aggiornamento dopo la campagna: template e schemi forniti direttamente,
feedback delle porte dettagliato, politica calcolatrice e audit dei fallimenti
implementati e verificati localmente. Controlli validi BM25/GraphRAG eseguiti
sui dev Novera; il consulente non ha ancora completato quel confronto e la
costruzione finale. Compilatore vincolato e confronto del loop con alternative
semplici restano aperti. Il rapporto Mac distingue fix locali e misure reali.

## Dataset pubblici da affiancare

Fonti originali consultate l'8 novembre. Dopo questa prima analisi è stato
scaricato il corpus pubblico MultiHop-RAG ed eseguito il campione dev locale
descritto nel rapporto Mac; gli altri dataset non sono stati valutati.

| Benchmark | Documenti e difficoltà | Uso proposto in AI Studio |
| --- | --- | --- |
| [MultiHop-RAG](https://github.com/yixuantt/MultiHop-RAG/) | 2.556 query; evidenze distribuite fra 2–4 documenti, con metadati | Primo confronto di retrieval multi-documento; non assume che GraphRAG vinca |
| [FinanceBench](https://github.com/patronus-ai/financebench) | Campione pubblico di 150 domande annotate, PDF finanziari, risposte/evidenze e pagine fonte | Testare estrazione, selezione della versione del documento e calcolo; i 10.231 casi complessivi non sono tutti pubblici |
| [QASPER](https://arxiv.org/abs/2105.03011) | 5.049 domande su 1.585 articoli NLP con evidenze annotate | Sezioni distanti, risposte complesse e astensione; il formato principale è testo strutturato |
| [DocBench](https://github.com/Anni-Zou/DocBench) | 229 documenti reali e 1.102 domande in cinque domini, partendo da PDF grezzi | Verificare la catena parsing→recupero→risposta, distinta dal solo ranking |
| [ViDoRe](https://huggingface.co/vidore) | Pagine con tabelle, grafici e layout; benchmark di recupero documentale visivo | Verificare il recupero delle pagine pertinenti; da solo non misura la correttezza della risposta generata |
| [T²-RAGBench](https://arxiv.org/abs/2506.12071) | Testo+tabelle, retrieval seguito da ragionamento numerico; versione v2 con 23.088 triple | Prova dedicata a retrieval tabellare e calcolo dopo le correzioni dei contratti |

Scelta proposta: prima MultiHop-RAG per la composizione fra documenti; poi un
sottoinsieme FinanceBench per PDF/tabelle/calcolo. Novera resta una regressione
rapida. Importazione richiede adattare evidenze/ID al testo canonico senza
inventare intervalli quando parsing e annotazioni divergono. Conservare gli
split ufficiali quando presenti; altrimenti congelare una partizione prima della
selezione, documentando che si tratta di un protocollo locale. Il benchmark
valuta anche costo/tempo dell'intero processo del consulente, oltre al grafo scelto.
