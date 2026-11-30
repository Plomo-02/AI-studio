# Documenti, modelli e credenziali dell'utente: verifica e requisiti

**Aggiornamento del 30 ottobre:** questo documento conserva la verifica iniziale. Account, configurazione, upload, embedding selezionabili e parsing PDF avanzato sono ora implementati; stato e uso corrente in [FRONTEND_UTENTI_PDF.md](FRONTEND_UTENTI_PDF.md). Le tabelle sotto descrivono il precedente stato del 29 ottobre.

Verifica del 29 ottobre 2026. Il requisito di prodotto è permettere a chi usa il laboratorio di portare i propri documenti, scegliere i modelli e usare la propria chiave OpenRouter. Il corpus FastAPI e Qwen sono configurazioni di prova, non requisiti del dominio applicativo.

## Stato effettivo

| Funzione | Già disponibile | Parte ancora da implementare |
| --- | --- | --- |
| Documenti propri | CLI `ingest` su un file o cartella, Markdown UTF-8 e PDF testuali, massimo 20 MiB per file; originali e versioni conservati | Upload nel frontend e relativo endpoint; resoconto per file/pagina e gestione degli errori parziali |
| Altri formati | Nessun parser dedicato | DOCX, TXT, HTML, CSV/XLSX e altri formati richiedono adattatori; non sono supportati implicitamente |
| Modello generativo | `RAG_LLM_MODEL` nel backend; override nei nodi Risposta, Rewrite, multi-query, HyDE, Agent Graph ed estrazione/sintesi dove previsti | Pannello centrale, catalogo e verifica delle capacità richieste; non ogni modello accetta necessariamente le stesse opzioni |
| Chiave personale | `OPENROUTER_API_KEY` nel backend, da variabile d'ambiente o `.env`; esclusa dalla serializzazione di `LLMConfig` | Inserimento e gestione delle credenziali dall'interfaccia |
| Modello embedding | Qwen3 Embedding 8B tramite OpenRouter, provider configurabile | Selezione di altri modelli; il tipo corrente è un `Literal`, con dimensioni e template dedicati a Qwen |
| Installazioni separate | `--workspace` separa indici, conversazioni, run e artefatti | Utenti autenticati, ownership e credenziali isolate in un unico server condiviso |

La chiave e la configurazione di ambiente sono attualmente del processo backend. La chat selezionata non possiede una chiave propria. La persistenza della cronologia per chat/indice non costituisce isolamento tra utenti autenticati.

Un cambio di `.env` richiede il riavvio del processo: `load_dotenv(..., override=False)` non sostituisce variabili già presenti. La verifica offline `doctor` controlla la configurazione, senza provare validità della chiave, crediti o compatibilità reale del modello.

## Uso personale già possibile

Da cmd, nella cartella del progetto:

```cmd
set "OPENROUTER_API_KEY=LA_PROPRIA_CHIAVE"
set "RAG_LLM_MODEL=provider/modello-disponibile-su-openrouter"
.venv\Scripts\python.exe -m raglab --workspace workspace-personale ingest "C:\percorso\documenti"
.venv\Scripts\python.exe -m raglab --workspace workspace-personale serve --port 8001
```

Il modello nel comando è un segnaposto da sostituire. Aprire `http://127.0.0.1:8001`. Per ricerca densa/ibrida, preparare esplicitamente gli embedding del nuovo indice; BM25 funziona localmente. Il tokenizer deve essere già preparato secondo il README.

Un workspace diverso non seleziona automaticamente un `.env` diverso: conta la directory corrente e l'ambiente del processo. Il comando usa una porta distinta dal server di prova sulla 8000.

## PDF: comportamento corrente

`src/raglab/parsing.py` chiama `pypdf.PdfReader` e `page.extract_text()` senza modalità layout. Ogni pagina diventa un'unità testuale con numero di pagina e intervalli nel testo canonico. Non vengono prodotte entità tabella, cella, immagine o bounding box.

| Contenuto | Risultato attuale |
| --- | --- |
| Testo digitale | Estratto e segmentato; l'ordine e gli spazi dipendono dall'estrazione |
| Tabella digitale | I testi delle celle possono entrare nel testo; righe, colonne, intestazioni, celle unite e collegamenti numerici non vengono ricostruiti |
| Immagine o fotografia | Conservata dentro il PDF originale, ma non estratta, descritta, indicizzata o inviata al modello |
| Grafico o diagramma | Eventuali etichette testuali possono essere estratte; forme, frecce, colori e relazioni visive non vengono interpretati |
| Scansione senza livello testuale | Nessun OCR; se l'intero file è privo di testo estraibile, il parser lo rifiuta |
| PDF misto | Le pagine con testo producono chunk; quelle senza testo non ne producono. Manca un avviso per pagina sulla copertura parziale |
| PDF con livello OCR già incorporato | Si legge quel livello, senza verificarne la corrispondenza con l'immagine |
| PDF cifrato | Rifiutato; nessuna richiesta di password |

Structure-aware riconosce la struttura testuale Markdown. Non aggiunge analisi del layout ai PDF. Anche GraphRAG usa i testi estratti: non può recuperare contenuto visivo che non è entrato nell'indice. La visualizzazione delle fonti nel frontend usa il testo canonico, senza evidenziazione di regioni sul PDF originale.

Riferimento sui limiti dell'estrazione e sulla distinzione tra PDF digitali, scansioni e livello OCR: [documentazione ufficiale pypdf](https://pypdf.readthedocs.io/en/stable/user/extract-text.html).

## Requisiti da mantenere per l'implementazione successiva

1. Percorso iniziale nel frontend: configurazione OpenRouter, selezione modelli, caricamento documenti, anteprima del parsing, scelta del chunking e indicizzazione.
2. Credenziali gestite nel backend; esclusione da grafi esportati, run, trace e archivi del browser. Distinguere modalità di uso temporaneo e persistenza della chiave, senza salvare automaticamente segreti in chiaro nel progetto.
3. Modelli selezionabili per ruolo: generazione, riscrittura/pianificazione, embedding, reranking ed eventuale vision. Verifica delle capacità e delle opzioni prima dell'esecuzione.
4. Per nuovi embedding: dimensioni, formato della query e limiti per modello; cache e indici versionati che impediscano confronti tra vettori incompatibili.
5. Parser PDF selezionabile: testo semplice, layout/tabelle, OCR e analisi delle immagini. Lettura e trasformazioni deterministiche locali; ogni inferenza AI attraverso OpenRouter, con modello scelto e budget esplicito.
6. Tabelle conservate come unità strutturate: contenuto JSON/HTML/Markdown e testo per il retrieval; mantenimento delle intestazioni quando la tabella viene divisa.
7. Figure con originale ritagliato, didascalia, descrizione separata ed eventuale OCR. Descrizioni prodotte dal modello distinguibili dal testo letterale del documento.
8. Provenienza di ogni elemento: documento/versione, pagina, bounding box, tipo, parser/modello e configurazione; citazioni verificabili sull'originale anche dopo il cambio di chunking.
9. Report di copertura: pagine non lette, tabelle/figure trovate, errori, tempi, chiamate e costi; nessuna interpretazione di un'importazione parziale come lettura completa.
10. Se si passerà a un server condiviso: utenti e ownership per documenti, indici, grafi, chat e credenziali. Il requisito non viene considerato soddisfatto dalla sola separazione in workspace.

Questa verifica registra i requisiti e le lacune: non introduce upload, gestione delle chiavi dal frontend o nuovi parser.
