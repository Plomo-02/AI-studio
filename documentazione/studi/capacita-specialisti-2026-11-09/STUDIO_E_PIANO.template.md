# AI Studio: capacità configurabili e piano degli specialisti

Studio del 9 novembre 2026. **Piano, non implementazione. Zero chiamate ai modelli.**

## 1. Risultato dello studio e perimetro

La ricognizione copre parsing e importazione, tutte le strategie di chunking,
embedding, retrieval classico, preparazione query, postprocessing, contesto,
GraphRAG completo, agenti e loop, routing, tool/MCP, memoria, generazione,
dataset, esperimenti, consulente, account, esportazione e osservabilità.

Il catalogo ricostruito contiene **54 famiglie di configurazione/input**, con
**463 campi diretti di schema** e **908 percorsi espansi** nei diversi oggetti
annidati. Ci sono **25 tipi di nodo query**, **106 operazioni API** e altri
**74 parametri operativi** di percorso, query HTTP, callback e upload.
Questi numeri includono ripetizioni dei modelli condivisi: non sono 908
algoritmi o manopole indipendenti.

Il requisito di copertura è: **ogni parametro tecnico supportato deve avere
un responsabile, uno schema completo, una spiegazione dell’effetto e un modo
strutturato per proporlo e validarlo**. Campi di credenziali, autorizzazioni,
identità e metadati sono censiti, ma non diventano scelte autonome del modello.

La parte finita del catalogo è estratta dagli schemi reali e dalle API. Mappe
come filtri di metadati, alias, schemi di tool e parametri dei servizi esterni
hanno chiavi dinamiche: vanno ispezionate nel contesto del corpus/servizio,
non sostituite con un elenco inventato di tutte le possibili chiavi.

Fonti: codice Python e React/TypeScript della copia locale, guide aggiornate,
OpenAPI generata con app e database temporanei isolati. Non sono stati letti
valori di chiavi, configurazioni private o database dell’utente. Nessuna prova
pagata, costruzione di risorse o modifica al runtime del prodotto.

### 1.1 Allegati verificabili

- [Catalogo leggibile completo, con valori, limiti e responsabili](CATALOGO_PARAMETRI.md).
- [Tutti i percorsi dei parametri](parametri.json) e [tabella CSV](parametri.csv).
- [Famiglie e fonti](famiglie.json), [schemi completi](schemi-modelli.json).
- [Catalogo dei 25 nodi, porte e default effettivi](catalogo-nodi.json).
- [Mappa API](mappa-api.json) e [parametri operativi](parametri-operazioni-api.json).
- [OpenAPI applicazione](openapi-app.json), [OpenAPI account](openapi-account.json).
- [Manifest e hash dei sorgenti](manifest.json).

Le classificazioni UI sono basate sulla lettura dei componenti, non su una
nuova QA browser. Un campo può apparire soltanto scegliendo una strategia.
«API/JSON» significa accessibile da quel contratto: il frontend offre
importazione/esportazione del Flowgraph completo, **non** un editor JSON
universale dei parametri di ciascun nodo. La visualizzazione JSON di una run
è sola lettura.

### 1.2 Stato attuale e ruoli proposti

Esistono 16 ruoli del consulente. Nel percorso teorico attuale operano soltanto
analista, architettura e critico, senza tool. Il nuovo flusso con consultazioni
tecniche e revisione con specialisti non è ancora implementato.

Il piano assegna tutti i domini ai 16 ruoli esistenti e propone esplicitamente
due competenze oggi mancanti come ruoli dedicati: **modelli/runtime** (`models`)
e **esperimenti/valutazione** (`evaluation`). Totale proposto: 18 ruoli,
non 18 chiamate obbligatorie. Si attivano solo i ruoli necessari al compito.
L’assegnazione a questi due nuovi ruoli è già marcata come **proposta** nel
catalogo; non implica che il backend li riconosca oggi.

L’infrastruttura, la gestione dei segreti e l’applicazione dei budget rimangono
responsabilità del codice e dell’utente (`system` nel catalogo), non un nuovo
agente autonomo. Nessun parametro tecnico resta senza responsabile.

## 2. Come funziona AI Studio e cosa si può cambiare

### 2.1 Documenti, parsing, OCR e immagini

`ParseConfig` ha 24 campi e `ParsingDefaults` aggiunge il budget di chiamate e
token. Tutti i campi di parsing hanno controlli UI, spesso condizionali.

- Parser: `mode`, `model`, `output_adapter`, `pdf_engine`, `on_error`, `cache_revision`.
- OCR: `ocr`, `min_text_chars`.
- Tabelle: `table_detection`, `markdown_tables`, `table_strategy`, `header_policy`,
  `header_rows`, `explicit_headers`, `rows_per_block`, `fill_merged_cells`.
- Immagini: `image_strategy`, `image_source`, `image_context_chars`, `min_image_area`.
- Limiti: `max_output_tokens`, `max_pages`, `dpi`, `max_image_side`.
- Default e importazione: budget, override del singolo import, selezione documenti,
  re-parsing, append/replace e versioni di indice.

Sono sette rappresentazioni di tabella e sei strategie immagine. PDF e Markdown
condividono parte del contratto, ma non tutti i campi sono applicabili a entrambi.
Il ramo PDF remoto usa un task fisso di estrazione pagina: alcune distinzioni
fra strategie immagine non si traducono in comportamenti diversi in quel ramo.
Un piano OCR non misura accuratezza OCR; serve una prova con riferimenti.

### 2.2 Chunking: tutte le dieci strategie

`ChunkConfig`: `strategy`, `max_tokens`, `overlap`, `tokenizer_revision`,
`character_size`, `parent_tokens`, `window_sentences`, `semantic_threshold`,
`semantic_min_tokens`, `semantic_buffer`.

| Strategia | Meccanismo | Parametri specifici |
| --- | --- | --- |
| tokens | Finestre di token con overlap | max_tokens, overlap |
| characters | Finestre di caratteri, poi limite token | character_size, max_tokens, overlap |
| sentences | Frasi euristiche raggruppate | max_tokens, overlap |
| paragraphs | Paragrafi raggruppati | max_tokens, overlap |
| recursive | Separazioni progressive, fallback ai token | max_tokens, overlap |
| structure | Sezioni e blocchi Markdown | max_tokens, overlap |
| code | Blocchi di codice; AST per Python quando valido | max_tokens, overlap |
| semantic | Distanze fra embedding di gruppi di frasi | threshold, minimo, buffer, massimo |
| parent_child | Parent conservato, child indicizzati | parent_tokens, max_tokens, overlap |
| sentence_window | Frase indicizzata con contesto vicino | window_sentences, parent_tokens, max_tokens |

Il tokenizer è E5 locale e versionato, indipendente dal modello di embedding.
Il limite del chunk resta 480 token nel contratto corrente. Non si cambia
modello/tokenizer semplicemente modificando una revisione. Overlap e campi
inattivi sono normalizzati in base alla strategia; semantic e sentence_window
usano overlap effettivo zero. Gli intervalli fonte devono restare verificabili.

### 2.3 Modelli, embedding e configurazione dell’account

`EmbeddingConfig` ha 15 campi: modello/provider, dimensioni e invio delle
 dimensioni, template query, modalità text/image/joint, limiti immagine/input/batch,
numero e budget chiamate di indicizzazione, revisione cache e snapshot del prezzo.
Solo sei hanno un controllo dedicato nel setup; gli altri sono nel contratto
backend delle impostazioni. Lo snapshot di prezzo è metadato, non leva di qualità.

La normalizzazione L2 float32 è fissa. `dimensions` controlla anche la risposta
attesa; con `send_dimensions=false` non viene trasmesso al provider.
Cambiare modello, dimensioni o revisione può richiedere nuovi vettori: quelli
incompatibili non vanno riusati.

`UserSettings` include modello generativo, modello vision, preferenze provider,
reasoning, timeout, output massimo, budget totale e configurazioni annidate
embedding/parsing. `LLMConfig` espone anche URL del gateway e credenziale,
con URL attualmente vincolato a OpenRouter. Il timeout account non ha un
controllo dedicato nel setup. I nodi possono sovrascrivere parte della
configurazione; una porta ModelRef prevale sul modello statico del nodo.

**Requisito futuro concordato:** il consulente deve poter raccomandare anche
modelli locali in produzione. Oggi generazione, embedding e parsing AI usano
OpenRouter; un campo modello libero o Laya per decisioni tipizzate non equivale
a un adapter LLM locale. La raccomandazione locale va descritta separatamente
con modello/revisione, task, modalità, risorse hardware, backend/adapter richiesto
e verifiche mancanti. Questi nuovi campi non sono parametri eseguibili attuali.

### 2.4 Retrieval classico, query e contesto

`RetrievalConfig`: `mode`, `top_k`, `context_tokens`, `filters`, `candidate_k`,
`rrf_k`, `min_score`, `max_per_document`, `section_contains`.

BM25, densa e ibrida RRF sono eseguibili. I filtri sono uguaglianze sui metadati;
la sezione usa una sottostringa senza distinzione maiuscole/minuscole. Non
esistono manopole BM25 per k1/b, pesi per campo, stemming o filtri temporali
arbitrari nel contratto attuale. Gli esperti non devono inventarle.

Multi-query: conteggio, inclusione originale, lingua, modello. HyDE: parole
richieste, lingua, modello. Rewrite: modello, modalità, lingua, parole/output,
errori/ambiguità e politica memoria. La query originale, quella risolta, le
varianti e il testo ipotetico per embedding sono artefatti distinti. HyDE
richiede ricerca densa/ibrida pertinente; non diventa una fonte documentale.

MMR espone `top_k` e `lambda_mult`, richiede vettori e non chiama un modello.
Rerank espone modello, top-k, massimo documenti e massimo input in byte;
input troppo grande viene rifiutato, non silenziosamente accorciato. Ordine e
collegamenti MMR/rerank fanno parte della configurazione.

Il nodo `context` accetta per ragioni di schema l’intero `RetrievalConfig`,
ma il runtime usa **solo `context_tokens`**. Gli altri campi accettati non
hanno effetto su quel nodo. Il contesto deduplica intervalli, espande
parent/window e ripiega sul child quando il budget non basta. Non ci sono
manopole indipendenti per ogni parte di questa politica.

### 2.5 GraphRAG: costruzione, ricerca e pianificazione

`BuildConfig` ha **37 campi**. Copre tutti questi gruppi:

- Selezione documenti, massimo chunk, campionamento.
- Metodo structure/cooccurrence/llm_open/llm_schema; inclusione struttura e co-occorrenze.
- Termini tecnici/capitalizzati/keyword/custom, stopword, finestra co-occorrenze,
  menzioni minime, limiti di entità e relazioni per chunk.
- Tipi di entità/relazione, alias, normalizzazione maiuscole, fusione per tipo,
  direzione, provenienza letterale, soglia di confidence.
- Gleaning, modello, output di estrazione, istruzioni e revisione cache.
- Comunità components/Louvain/label propagation, risoluzione, livelli, seed casuale.
- Sintesi extractive/LLM/none, chiamate, fonti e output delle sintesi.
- Limiti di nodi, archi ed evidenze conservate.

Sono configurabili anche i budget di costruzione e vettorizzazione del grafo.
Alcuni campi sono condizionali: per esempio tipi vincolati solo in llm_schema,
risoluzione/livelli soprattutto Louvain, direzione semantica diversa dagli
archi di co-occorrenza. Le combinazioni via API possono attivare parametri che
la UI nasconde sotto un’altra modalità.

`GraphRetrievalConfig` ha **45 campi**, compresi quelli ereditati:
versione KG, local/community/hybrid/paths, seed lessicale/denso/ibrido, numero e
tipi dei seed, BFS/DFS/weighted/PageRank, direzione, limiti di profondità/nodi/
archi/vicini, filtri relazione/tipo/peso/confidence, decadimento, pesatura,
penalità hub, parametri PageRank, selezione comunità e copertura, estremi e
budget dei percorsi, chunk per nodo, scoring testuale e fusione col retrieval
classico. Tutti i nomi, enum e limiti sono nel catalogo.

La ricerca per percorsi non usa ogni parametro delle altre traversate.
`rrf_k` interviene in più fusioni; non è un controllo indipendente per ciascuna.
Il contesto finale dipende dal nodo contesto e non da un campo ereditato
ignorato dal retrieval. La risorsa KG deve essere compatibile con l’indice.

`GraphAgentConfig` ha **22 campi**: quattro allowlist di modalità/seed/traversate/
chunk mode; dieci massimi di decisione; modello/output, dimensioni del catalogo
campionato, budget in byte, politica errore e istruzioni. È una decisione di
pianificazione singola, non un agente iterativo. Il piano governa solo un
insieme esplicito di campi del retrieval; altri restano fissati. Il fallback
manuale va distinto dal piano automatico e dai suoi massimi.

### 2.6 Agenti, loop, router e strumenti

I cinque nodi agentici condividono `AgentConfig`: prompt, modello, passi,
chiamate tool, output, contesto, top-k, fonti obbligatorie, politica delle
citazioni e memoria annidata. `LoopConfig` aggiunge iterazioni, modello del
revisore, prompt di revisione e comportamento al limite. I passi/tool per
lavoratore si ripristinano a ogni iterazione: serve anche il cap globale.
Self-RAG impone il supporto documentale; l’eccezione del calcolatore non è una
scorciatoia per affermazioni fattuali senza prove.

Router/complexity/decision: modalità llm/keywords/Jev/Laya dove supportata,
prompt, modello, nomi dei rami, keyword, output, connessione, modello di
decisione, confidence e fallback; easy/hard model per complexity; tipo
choice/noul/score e soglia per decision. Alcuni campi sono ereditati ma
pertinenti solo a una modalità. Le decisioni tipizzate possono usare una
connessione locale Laya: questo non rende locali tutti gli altri modelli.

Tool builtin: search, read_document, calculator. Tool custom: riferimenti a
endpoint POST JSON con nome, descrizione, URL, schema input, timeout e token.
MCP: connessione, protocollo, autenticazione, provider e scope; nel nodo,
selezione all/selected, tool ammessi e permesso di scrittura. Toolset e risposte
possono essere uniti con nodi dedicati. Non tutti i merge sintetizzano: answer_merge
sceglie una risposta, evidence_merge unisce evidenze con un top-k.

Tutti questi campi sono censiti. Segreti e consensi OAuth appartengono
all’utente; lo specialista lavora con riferimenti alle credenziali e capacità
pubbliche. Permessi di scrittura e chiamate operative richiedono una policy
esplicita: un modello non può concederseli da solo.

### 2.7 Memoria: tutte le otto strategie

`MemoryConfig` ha **23 campi**: none/buffer/window/token_window/summary/
summary_window/retrieval/hybrid; finestra, lookback, overflow; budget di storia,
byte e singolo turno; inclusione assistente/astensioni/età; retrieval mode/top-k,
turni recenti, RRF; lunghezza testo e chiamate embedding; modello e soglie/
batch/output/input/contesto delle sintesi; revisione cache.

Lo scope è conversazione per indice con override per nodo. La politica del nodo
prevale su quella della conversazione. Non esistono profili globali appresi,
memoria procedurale autonoma o un archivio condiviso implicito fra utenti.
Una prova per sottostringa in una memoria sintetica non misura la correttezza
delle risposte di una conversazione reale.

### 2.8 Dataset, esperimenti, metriche, consulente e operazioni

Dataset: nome/indice, ID/domanda/risposta attesa, answerable, split, lingua,
categoria, evidenze e citazioni canoniche. Alcuni campi si gestiscono da JSON
anziché con controlli dedicati. Le domande senza risposta non hanno evidenze
positive inventate. I gruppi alternativi di evidenze non sono chunk ID mutabili.

Esperimenti: nodi e percorsi dei parametri, valori degli assi, obiettivo,
evaluation_k, numero varianti/run, chiamate/token e chiamate per query,
verifica test. Gli assi permettono campi annidati; il motore applica limiti e
confronta sul dev. L’holdout serve alla verifica separata dopo la selezione.
Il giudice LLM ha rubrica fissa: non esiste oggi una UI per modificarne prompt,
pesi o schema di valutazione.

Consulente: modalità, indice/grafo/dataset, richiesta/vincoli, modello per ruolo,
round/discussioni/candidati, chiamate/token/tool, preparazione/valutazione,
obiettivo e domande dev, budget query, limiti di latenza/costo/miglioramento.
`discussion_rounds` e `max_tool_calls` non hanno un controllo dedicato nella UI.
In modalità teorica preparazione e benchmark sono vietati dal codice.

Completano il catalogo selettori di risorse, versioni, attivazione, conversazioni,
export, paginazione, filtri dell’esploratore del KG e callback. Per Langfuse,
abilitazione, endpoint locale e credenziali sono configurazione di avvio, senza
pannello dedicato. I campi di visualizzazione (posizioni, zoom, nodo espanso,
ricerca nei pannelli) non sono iperparametri RAG e non vengono fatti scegliere
agli specialisti come se migliorassero la qualità delle risposte.

## 3. Problemi di copertura del counselor attuale

1. La modalità teorica non consulta specialisti e rimuove tutti i tool.
2. I report hanno candidati tipizzati solo per parsing, chunking e memoria.
   Molte altre decisioni arrivano come testo; l’assemblatore completa i dettagli.
3. GraphRAG non ha `describe_node` o `list_resources` e non c’è un tool dedicato
   allo schema di costruzione del KG. Non può quindi consultare tutti i propri contratti.
4. Le prove query/contesto sono soprattutto retrieval classico: non misurano
   separatamente rewrite, multi-query/HyDE, MMR/rerank, ordine o contesto.
5. `inspect_knowledge` restituisce conteggi e pochi nodi, senza contenuto delle
   relazioni/comunità o compatibilità completa dei vettori.
6. `list_tool_definitions` cerca `parameters` negli endpoint, ma il campo reale
   è `input_schema`: lo specialista non riceve lo schema corretto. Le connessioni
   MCP sono ridotte a pochi metadati, senza schemi tool, hint e policy effettiva.
   Manca il catalogo delle connessioni di decisione.
7. Il contesto del consulente fissa la configurazione embedding. Il piano di
   risorse non ha una configurazione embedding alternativa completa per candidato.
8. Impostazioni globali, config di nodo e valori effettivi hanno precedenze:
   conoscere solo il default non basta. Sono necessarie prove del valore consumato.
9. Non ci sono adapter generali per inferenza locale. Il requisito di poterla
   raccomandare non va presentato come capacità già eseguibile.
10. La presenza nello schema non prova efficacia: il caso `context` e i campi
    condizionali di parsing/GraphRAG richiedono un registro degli effetti reali.

## 4. Regole del nuovo piano

### 4.1 Decisione del dominio e compilazione

Lo specialista deve emettere una **specifica tecnica strutturata completa**
per il proprio componente: schema/versione, configurazione, risorsa e indice
compatibili, campi attivi, motivazioni, evidenze, alternative, prove richieste
e prerequisiti. I parametri non scelti esplicitamente ereditano default
**versionati e visibili**, non vengono inventati dall’assemblatore.

Un `DomainSpec` futuro dovrebbe includere component_id, schema_id/schema_hash,
owner, artifact_version, profile_hash, configuration, resource_dependencies,
active_fields/inactive_fields, rationale, evidence_refs, assumptions e test_plan.
È una proposta di contratto, non un modello già disponibile nel backend.

L’assemblatore traduce e collega le specifiche. Non sostituisce BFS con PageRank,
non modifica budget o modello e non riscrive la memoria senza aprire una richiesta
al proprietario. Un campo non supportato diventa una capability dichiarata, non
un parametro inventato. Validità, risorse pronte ed eseguibilità sono stati distinti.

### 4.2 Tool comuni proposti

I nomi seguenti sono **proposte**, non nuove API già implementate:

| Tool | Scopo | Effetto |
| --- | --- | --- |
| `read_project_brief` | Richiesta originale, requisiti con origine, policy e budget residuo | Lettura |
| `describe_domain_schema` | Schema completo pertinente, default, vincoli incrociati e condizioni di efficacia | Lettura |
| `inspect_component` | Configurazione dichiarata ed effettiva del componente/versione | Lettura |
| `list_compatible_resources` | Indici, KG, vettori e modelli compatibili con scope e versione | Lettura |
| `read_source_evidence` | Passaggi, elementi, tabelle/immagini e riferimenti del corpus autorizzato | Lettura limitata |
| `request_specialist` | Domanda motivata a un altro dominio con issue_id e artefatti | Richiesta di consultazione |
| `submit_domain_spec` | Proposta strutturata dei soli parametri posseduti | Scrive nel piano, non nell’indice attivo |
| `validate_domain_spec` | Tipi, range, efficacia, vincoli, compatibilità e prerequisiti | Controllo deterministico |

Uno specialista deve poter consultare **tutti** i contratti del proprio dominio,
non tutti i contratti del prodotto in ogni prompt. Il catalogo iniziale può
contenere un indice compatto; lo schema richiesto deve restare completo e con
riferimenti risolvibili. Non si troncano stringhe JSON per ridurre il contesto.

Le prove sono divise in piano gratuito, anteprima locale e prova con inferenza.
Un tool con possibili chiamate a modelli usa un budget già autorizzato, ledger
condiviso, prezzi/limiti dichiarati e arresto prima dell’invio. Nessun tool
generico di shell, URL arbitrari o modifica globale delle impostazioni.

Le [operazioni proposte dei tool](TOOL_PROPOSTI.md) sono descritte singolarmente con input, output, effetti e proprietari. Sono 93 operazioni logiche, consolidabili in handler comuni: non 93 tool da caricare in ogni prompt. Ogni ruolo riceve un indice del proprio dominio e soltanto i contratti necessari alla fase. L’attivazione resta selettiva; le operazioni di invio della specifica possono essere gestite dal codice alla conclusione del ruolo, senza obbligare una chiamata LLM aggiuntiva.

### 4.3 Consultazioni e revisione

L’analista prepara il brief, consulta i domini necessari e consolida requisiti,
preferenze e ipotesi senza confonderli. Uno specialista può richiedere un altro
specialista indicando domanda, motivo, contesto e decisione dipendente.
La risposta torna al richiedente e all’analista con `in_reply_to` e versione.

Il progettista integra le specifiche e richiama gli specialisti quando sceglie
una direzione che richiede dettagli. Il critico manda ogni obiezione al
progettista **e** al proprietario del dominio, con campo/requisito/evidenza e
risultato atteso. Correzioni, contestazioni e questioni aperte sono distinte.

Dopo due cicli proposti, progettista e specialisti pertinenti possono autorizzare
il proseguimento teorico lasciando registrato il disaccordo del critico, se i
controlli obbligatori della fase sono superati. Il consenso non annulla errori
deterministici o requisiti dell’utente e non certifica qualità ancora non misurata.

### 4.4 BM25 e località dei modelli

«Mantieni la configurazione BM25» deve essere un esito valido. Un controllo forte
è presente nel confronto e non dipende dalla volontà dell’assemblatore. Il piano
può non richiedere nessuna nuova risorsa. Non si impone un miglioramento rispetto
a BM25 se l’obiettivo dell’utente è già soddisfatto dal compromesso più semplice.

Le raccomandazioni locali sono ammesse nel progetto futuro. L’uso attuale di
OpenRouter per gli agenti del consulente non obbliga la pipeline raccomandata a
usare lo stesso gateway. Si dichiarano fattibilità, adapter e hardware necessari;
non si dichiarano già disponibili. L’esecuzione di modelli locali non viene
attivata da questo studio.

## 5. Piano e prompt per ogni agente

I prompt sotto sono **proposti**, non sostituiscono quelli attuali. Tutti
condividono il contratto seguente e ricevono soltanto i parametri e gli artefatti
necessari. L’elenco completo dei campi posseduti è derivato dal catalogo,
compresi quelli accessibili soltanto da API o annidati nelle configurazioni.

{{AGENTI}}

## 6. Criteri di accettazione per la futura implementazione

1. Ogni campo tecnico del catalogo ha un responsabile; segreti, metadati e
   limiti di autorizzazione hanno uno stato esplicito, non una lacuna nascosta.
2. Ogni specialista può leggere lo schema completo e proporre qualunque valore
   valido del proprio dominio. Nessun parametro API è omesso perché non visibile
   nel form standard.
3. I parametri inattivi o ignorati vengono segnalati; non sono presentati come
   ottimizzazioni efficaci. Le differenze fra UI/API/config globale sono conservate.
4. Il piano ricompilato mantiene tutte le scelte degli specialisti: confronto
   campo per campo e hash di configurazione, non sola approvazione di un modello.
5. Tipi di porte, nodo risultato, ID/binding e compatibilità vengono controllati
   prima dei giudizi. Una risorsa non selezionata non è dichiarata pronta.
6. Le prove hanno scope, input/evidenze, budget, metriche e denominatori espliciti.
   Tool sintetici, anteprime e benchmark end-to-end non sono confusi.
7. Il risultato può essere nessuna modifica. I test holdout non tornano alla
   progettazione; il giudice non può riscrivere il golden o gli obiettivi per vincere.
8. Consultazioni e obiezioni hanno mittente/destinatario, issue/versione, consegna,
   risposta e stato risolto/contestato/aperto, entro round e budget finiti.
9. Una proposta locale non viola automaticamente una policy globale OpenRouter;
   l’eventuale indisponibilità dell’adapter è distinta dall’utilità teorica.
10. Account, credenziali e accessi restano nel loro scope. I tool rendono disponibili
    capacità pubbliche pertinenti senza trasferire valori segreti ai modelli.

## 7. Ordine concreto di lavoro, dopo revisione del piano

- **Primo blocco:** registro capacità/parametri con responsabilità e condizioni,
  descrizione schema pertinente e `DomainSpec` validabile. Copertura automatica
  rispetto ai contratti per impedire omissioni.
- **Secondo blocco:** documenti/chunking/classic RAG/GraphRAG con configurazioni
  complete e risorse pronte; eliminare la ricostruzione libera dell’assemblatore.
- **Terzo blocco:** query, contesto, agenti, memoria e integrazioni con prove mirate
  e cataloghi pubblici corretti; modelli/runtime e valutazione con scope separati.
- **Quarto blocco:** consultazione analista-specialisti e specialisti fra loro,
  revisione mirata con decisioni versionate, disaccordo del critico registrato.
- **Poi:** prove dev autorizzate, confronto controllato con BM25 e report dei
  fallimenti. Nessuna campagna a pagamento avviata da questo studio.

L’ordine evita di cambiare insieme tutto il sistema. Il piano completo serve a
non creare nuove lacune mentre si implementano piccoli blocchi verificabili.
