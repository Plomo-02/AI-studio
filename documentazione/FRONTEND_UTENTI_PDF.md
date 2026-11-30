# Configurazione personale e parsing PDF dal frontend

Implementazione del 30 ottobre 2026. L'avvio con `scripts/start-ui.cmd` o `raglab serve` usa il frontend autenticato. Tutta l'inferenza rimane su OpenRouter; lettura dei file, rilevamento geometrico delle tabelle e rendering PDF sono locali.

## Primo accesso

1. Aprire `http://127.0.0.1:8000` e creare un account. La password deve avere almeno 10 caratteri.
2. Per il primo account è possibile selezionare **Associa laboratorio esistente**: conserva l'accesso a corpus, chat e run già presenti. Senza questa scelta si crea un workspace vuoto, come per gli account successivi.
3. Aprire **Configurazione**, inserire la propria chiave OpenRouter e scegliere i modelli. Il proprietario del laboratorio esistente può importare esplicitamente la chiave già configurata nel backend.
4. Caricare i documenti, calcolare il piano, eseguire il parsing, controllare l'anteprima e creare l'indice.

I test browser creano account soltanto nel workspace di prova `.cache/qa-platform`. Il laboratorio principale non riceve password o account di prova.

## Account, configurazione e credenziali

Ogni account ha il proprio workspace con documenti, indici, importazioni, grafi, conversazioni, run e cache. Il primo account può assumere il workspace locale preesistente; gli altri usano directory dedicate. Le API di query, esportazione, fonti, immagini e report richiedono la sessione e accedono soltanto al workspace corrente.

Le password sono conservate come hash scrypt con salt. Le sessioni usano token casuali, salvati nel database soltanto come hash; il cookie è HttpOnly e SameSite Strict, con scadenza di sette giorni e revoca al logout. In HTTPS il cookie è anche Secure. Il server CLI rimane su loopback.

La chiave OpenRouter non viene restituita dalle API, salvata in localStorage o inclusa nei grafi. È possibile mantenerla temporaneamente in memoria fino al riavvio oppure conservarla cifrata con Fernet nel backend. La chiave di cifratura è un file separato in `workspace/.accounts/master.key`: database e file master appartengono allo stesso server. Non si tratta di un servizio esterno di gestione dei segreti. Anche gli errori di validazione dei form escludono i valori inviati.

La configurazione viene propagata per richiesta mediante ContextVar, senza cambiare `os.environ`. Due account possono usare contemporaneamente chiavi e modelli differenti. Ogni workspace ha il proprio blocco per le operazioni costose; il lavoro di un utente non cambia il runtime dell'altro. Le bozze del browser sono separate per account, senza cancellare quelle degli altri utenti al logout. Il primo account che associa il laboratorio può importare anche le bozze precedenti, conservando gli originali. Le versioni salvate rimangono nel workspace server.

Dal frontend si impostano modello generativo, modello immagini/OCR, provider ammessi, reasoning e budget della risposta. Gli override nei nodi del canvas restano disponibili. **Carica catalogo OpenRouter** legge i cataloghi pubblici senza eseguire inferenza; gli ID possono anche essere inseriti manualmente.

## Embedding configurabili

Si scelgono modello, dimensioni, provider, template della domanda e invio opzionale di `dimensions`. Il template contiene un solo `{}`. Per i modelli già noti il catalogo suggerisce le dimensioni native; per altri modelli l'utente deve impostare la dimensione corretta.

Per unità con un'immagine associata:

- **Descrizione testuale**: usa il testo del chunk, compatibile con embedding testuali.
- **Immagine**: usa la regione originale per il vettore del chunk.
- **Immagine + descrizione**: usa insieme immagine e testo del chunk.

Gli altri chunk rimangono testuali. Tutti i vettori del singolo indice appartengono allo stesso spazio del modello scelto. La query testuale viene codificata con quel modello e confrontata con i vettori dei documenti; non si confrontano vettori generati da modelli diversi. Modello, dimensioni, template, provider e modalità fanno parte dell'identità della cache. Gli indici precedenti rimangono disponibili.

La selezione delle immagini verifica la modalità `image` nel catalogo OpenRouter. I batch con media usano il formato multimodale anche per gli elementi testuali, come richiesto dallo schema API. La risposta accetta l'ID completo del modello o il nome esatto senza prefisso del provider, conservando i controlli su indici, dimensioni, valori finiti, norme e modello.

Verifica del catalogo al 30 ottobre: EmbeddingGemma 2 è descritto da Google come modello multimodale aperto, ma non è presente nel catalogo embedding OpenRouter interrogato. Sono presenti `google/gemini-embedding-2` e `amazon/titan-embed-image-v1`. Gemini Embedding 2 è stato provato con input misti e vettori nativi di 3072 dimensioni. Non vengono scaricati pesi locali.

## Upload e indicizzazione

**Configurazione → Carica documenti** accetta PDF e Markdown con immagini PNG/JPEG/WebP allegate, da 1 a 30 file complessivi, massimo 20 MiB per file e 100 MiB complessivi. Occorre almeno un documento PDF/Markdown: le immagini non vengono indicizzate come documenti autonomi. I nomi vengono trattati come nomi di file, senza usarli come percorsi. Non sono ancora presenti parser DOCX/XLSX.

Per un file già indicizzato, **Corpus → Modifica parsing** prepara una nuova importazione dagli originali, senza ricaricare i file e senza inferenza. Si apre Configurazione con il documento selezionato e gli eventuali allegati. La destinazione suggerita aggiunge il risultato all'indice attivo sostituendo il documento omonimo; le altre fonti e le versioni precedenti restano disponibili.

## Dove modificare le opzioni

**Configurazione → Predefiniti di parsing** è disponibile anche senza selezionare un file. Espandere **Modifica predefiniti: OCR, tabelle, immagini e parser**, scegliere le opzioni e premere **Salva predefiniti di parsing**. Sono inclusi i limiti predefiniti di chiamate e token. Il salvataggio è per account e non esegue inferenza.

Ogni nuovo upload eredita una copia dei predefiniti salvati: configurazione e budget rimangono nell'importazione, così cambi successivi del profilo non alterano una run già preparata o eseguita. Nel caricamento si possono modificare le opzioni senza cambiare i default, oppure premere **Usa predefiniti salvati per questa importazione**. I documenti già indicizzati richiedono parsing e indicizzazione espliciti per applicare nuove impostazioni.

I predefiniti e gli override usano lo stesso componente dei controlli. Le impostazioni generali dei modelli e la chiave vengono preservate quando si salvano i default di parsing; anche vecchi payload delle impostazioni modello, privi del nuovo campo, conservano il preset già salvato.

I controlli specifici di un'importazione appaiono dopo aver caricato i file o scelto una voce in **Importazioni**. In alternativa usare **Corpus → Modifica parsing** sul documento. Per cambiare i default usare invece il pannello descritto sopra.

| Controllo | Posizione | Formati |
| --- | --- | --- |
| Modello predefinito immagini/OCR | Configurazione → I tuoi modelli | Entrambi |
| Modello parsing e immagini, adattatore output | Configurazione → importazione selezionata, primi controlli | Entrambi, per le chiamate AI |
| Parser PDF, OCR, soglia OCR, motore OpenRouter | Stessi controlli; il motore appare scegliendo PDF via parser OpenRouter | PDF; nascosti se ci sono solo Markdown |
| Strategia tabelle, intestazioni, righe per blocco | Tabelle: rilevamento, intestazioni e rappresentazione | Entrambi |
| Rilevamento con linee/allineamento | Stesso pannello | PDF |
| Ricostruisci tabelle Markdown | Stesso pannello; interruttore indipendente dal rilevamento PDF | Markdown con tabelle a separatori |
| Strategia immagini | Immagini, grafici e diagrammi | Entrambi; OCR delle immagini Markdown si sceglie qui |
| Regioni/area minima delle immagini | Stesso pannello | PDF |
| Pagine massime e DPI | Limiti, rendering e gestione degli errori, da espandere | PDF |
| Dimensioni immagini, token output, errori e cache | Stesso pannello | Entrambi |
| Budget parsing | Sotto i pannelli del parser | Entrambi |
| Chunking prima dell'indice | Crea l'indice, dopo il parsing | Entrambi |
| Chunking e anteprima su indice esistente | Scheda Chunking | Entrambi; riusa il contenuto canonico già estratto |

Le modifiche al parser richiedono **Calcola piano → Esegui parsing → Crea e attiva indice**. Cambiare soltanto il chunking non ripete OCR o descrizioni delle immagini.

## Parità PDF/Markdown e anteprima parent–child

Tutte e dieci le strategie sono disponibili su entrambi i formati: token, caratteri, frasi, paragrafi, ricorsivo, structure-aware, code-aware, semantico, parent–child e sentence window. Limiti a token, overlap applicabile, parent/window, soglia/minimo/buffer semantici e budget hanno lo stesso contratto. Nel form iniziale sono esposti anche il cap della sentence window e buffer/budget semantici.

Le differenze seguono la sorgente: pagine ed elementi estratti nei PDF; sezioni, blocchi e immagini/tabelle nel Markdown. Il code-aware riconosce i fence Python quando disponibili, con fallback ricorsivo negli altri casi. Non ricostruisce implicitamente funzioni da una scansione. Overlap non applicabile a semantico e sentence window; i relativi controlli sono nascosti.

Nel parent–child **Genera anteprima** raggruppa i child per parent, mostra numero e token dei gruppi e permette di passare tra child fratelli. Il testo del child selezionato è evidenziato dentro il parent corretto, usando gli intervalli Unicode canonici. I parent brevi possono avere un solo child. L'API espone parent unici, intervalli, testo, token e ID dei child. Il passaggio del parent al modello rimane soggetto al budget della query e al fallback al child.

Il parsing Markdown applica le sette rappresentazioni alle tabelle con separatori, preservando fence di codice e sezioni. Le immagini inline possono contenere dati base64 o riferire gli allegati caricati insieme al documento; per `![Schema](immagini/schema.png)` caricare anche `schema.png`. Le immagini esterne non vengono scaricate: riferimento e avviso rimangono nel documento. Le immagini descritte e le righe ricostruite conservano confini, provenienza e allegati anche dopo il cambio di chunker. Geometrie PDF, OCR delle pagine e motore PDF non cambiano il parsing Markdown.

Il caricamento salva gli originali e non esegue modelli. **Calcola piano** mostra pagine, tabelle/immagini rilevate, avvisi e un limite superiore di chiamate/token. **Esegui parsing** è un'azione distinta, con budget; la cache può ridurre le chiamate. Ogni esecuzione conserva un ID e un ledger separati, anche quando fallisce. Riprocessare un'importazione non sostituisce lo storico dei costi.

L'anteprima mostra il testo canonico per elemento, origine, pagina, eventuale immagine e copertura del file. La strategia di chunking viene scelta prima dell'indicizzazione, oppure modificata successivamente dalla scheda Chunking. Descrizioni, OCR e tabelle passano attraverso le stesse strategie degli altri contenuti. Si può creare una nuova raccolta conservando le vecchie versioni oppure aggiungere all'indice corrente, sostituendo i file omonimi. Gli embedding del retrieval si preparano esplicitamente nel Playground.

## Parser PDF

| Modalità | Comportamento |
| --- | --- |
| Testo semplice | Estrazione locale, con opzioni OCR/figure configurate separatamente |
| Layout e tabelle | pdfplumber conserva l'allineamento del testo e rileva tabelle geometricamente |
| Pagina via modello multimodale | Rendering locale della pagina e analisi del PNG tramite il modello OpenRouter selezionato |
| PDF via parser OpenRouter | Una pagina PDF per richiesta, motore `native`, `cloudflare-ai` o `mistral-ocr`; il modello restituisce il formato richiesto |

**OCR** può essere spento, automatico sotto una soglia di caratteri o applicato a tutte le pagine. La modalità automatica usa 32 caratteri come default: è una regola di instradamento, non una valutazione della qualità del testo esistente. Rendering default 144 DPI, lato massimo 1600 px; il limite di lato prevale sulla risoluzione. Il cap default è 50 pagine per PDF; superarlo causa un errore esplicito.

## Tabelle

Rilevamento con bordi/linee, allineamento del testo, ricerca automatica prima per linee poi per allineamento, oppure disattivato. Le aree delle tabelle rilevate vengono escluse dal testo della pagina per ridurre i duplicati.

| Strategia | Rappresentazione per il chunking |
| --- | --- |
| Intestazioni + righe | Ripete i nomi delle colonne per ogni gruppo di righe: `Prodotto: Alpha`, `Prezzo: 10` |
| Chiave-valore | Versione compatta delle coppie colonna/valore |
| Markdown | Tabella completa |
| JSON | Intestazioni e matrice dei valori |
| HTML | Tabella con thead/tbody, conservata come testo e mai eseguita nel frontend |
| Completa + righe | Entrambe le rappresentazioni; la ridondanza è una scelta esplicita |
| Testo con tabulazioni | Testo semplice delle celle |

Si configurano prime N righe di intestazione (fino a 5), nomi espliciti oppure intestazioni generate. Le intestazioni duplicate vengono disambiguate senza perdere colonne. Le righe contenuto per blocco sono configurabili. Il riempimento dei vuoti con il valore sopra è un'euristica opzionale per celle unite: non dimostra la presenza di uno span. Le righe strutturate originali restano in un artefatto separato.

Per layout complessi, tabelle senza bordi o scansioni si può scegliere il parsing AI. Il riconoscimento geometrico e quello del modello possono entrambi sbagliare: l'anteprima permette di verificare la rappresentazione prima di indicizzare.

## Immagini, grafici e diagrammi

La **descrizione multimodale** è il default. Altre strategie: descrizione più OCR, solo OCR, solo contesto testuale senza modello, descrizioni separate per pannelli/regioni, esclusione. La descrizione richiede di riconoscere anche assi, legende, frecce e relazioni, senza inventare numeri illeggibili o causalità.

Le regioni possono essere immagini incorporate, l'intera pagina o la modalità automatica. Quest'ultima usa le immagini rilevate e un fallback a pagina intera per pagine con geometrie vettoriali e senza tabelle riconosciute: è una regola euristica, non un detector universale di figure. L'area minima evita piccole icone. Le descrizioni per pannelli condividono la regione sorgente: non vengono inventate bounding box per i singoli pannelli.

L'immagine originale ritagliata viene conservata nel workspace e associata ai chunk. Quando la sorgente è una pagina OCR o un PDF inviato al parser remoto, si conserva il rendering della pagina. I limiti attuali non comprendono segmentazione visiva appresa o embedding di singole patch.

## Output dei modelli e citazioni

Il contratto interno è una lista di elementi `text`, `table`, `image`, `diagram` oppure `ocr`. Ogni elemento ha testo o righe strutturate; pagina e regione sorgente vengono assegnate dall'applicazione alla richiesta, non credute sulla parola del modello.

Gli adattatori accettano JSON canonico `elements`, liste di elementi, contenitori annidati riconosciuti, `pages` con una singola pagina, campi `markdown`/`text`, Markdown o testo libero. Le tabelle Markdown con separatori standard vengono ricostruite prima di applicare la strategia scelta. Fence JSON vengono rimossi; JSON corrotto o schemi sconosciuti non vengono riparati con un'altra chiamata nascosta. Il limite di annidamento evita contenitori ricorsivi arbitrari. Una lista vuota valida rappresenta una pagina senza contenuto e viene segnalata nella copertura.

OCR e descrizioni hanno origine `model_ocr` o `model_description`; la ricostruzione locale delle tabelle è `reconstructed`. Chunk, citazioni e contesto generativo conservano questa distinzione. Le fonti mostrano la regione originale e permettono di scaricare il documento originale. Gli intervalli citano la versione del testo canonico estratto/derivato, mentre pagina e bounding box riferiscono il PDF: una descrizione del modello non viene presentata come citazione letterale del PDF.

Gli errori possono interrompere tutto o lasciare una copertura parziale esplicitamente segnalata. Gli originali e i costi già sostenuti restano conservati. Un output validato dimostra la forma del dato, non la correttezza fattuale di ogni lettura.

## Verifiche

Suite completa, Ruff, build TypeScript/Vite. I test coprono isolamento concorrente dei runtime, chiavi cifrate e non riflesse negli errori, sessioni, upload/piano/parsing/indice/query, sette rappresentazioni tabellari, multi-intestazioni, immagini/OCR, copertura parziale, cache, adattatori, provenienza nei chunker e batch multimodali.

`scripts/check_setup.py` verifica il percorso browser locale sul server isolato 8001; `--remote` abilita parsing e embedding reali. `scripts/check_format_parity.py` verifica entrambi i formati, i gruppi parent–child con evidenziazione, allegati Markdown e modifica del parsing da Corpus, senza inferenza. Sono stati verificati Gemini 2.5 Flash Lite per immagini/OCR, Gemini Embedding 2 per indice e query, cache, desktop/mobile e logout. I costi di chiamate riuscite o output rifiutati sono nei ledger: è una verifica funzionale, non un benchmark aggregato di qualità.

Fonti: [PDF OpenRouter](https://openrouter.ai/docs/guides/overview/multimodal/pdfs), [embedding OpenRouter](https://openrouter.ai/docs/api_reference/embeddings), [schema API](https://openrouter.ai/openapi.json), [EmbeddingGemma 2](https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2?hl=en).
