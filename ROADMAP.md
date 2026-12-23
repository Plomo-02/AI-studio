# Roadmap & Milestone Futuri

Questo documento traccia le evoluzioni strategiche rimandate rispetto al rilascio corrente (`v0.1.0`, che include esecuzione 100% locale su FlowGraph, Smart Auto-Search, Multi-RAG con pipeline nominabili, rilevamento 1-click di Ollama/vLLM, Quick Model Switcher, Export/Deploy Docker Compose & Python standalone e Server MCP per coding agent su `stdio` + `/mcp`).

---

## 1. Unified Project CLI (Milestone GitHub #1)

- **Tracking GitHub:** [Unified Project CLI (Milestone #1)](https://github.com/Plomo-02/AI-studio/milestone/1)
- **Obiettivo:** Progettare un'interfaccia a riga di comando unificata per l'intero ciclo di vita di AI Studio (`ingestion`, indicizzazione e chunking, esecuzione workflow FlowGraph, esperimenti Auto-Tune, gestione Golden Dataset, gestione profili AI locali/cloud, export scheda tecnica).
- **Nota operativa:** Superficie dei comandi, formato output (es. JSON per scripting/CI) e integrazione con la CLI esistente verranno definiti in un ciclo dedicato tramite `/grilling` → `/to-spec`.

---

## 2. Generazione Assistita di Golden Dataset Sintetici

- **Obiettivo:** Consentire la generazione assistita tramite LLM di domande candidate ed evidenze ancorate agli offset dei documenti canonici già indicizzati, con flusso obbligatorio di revisione e validazione umana prima dell'uso negli esperimenti Auto-Tune.
- **Motivazione:** Evitare di ottimizzare parametri o architetture su domande generate automaticamente non verificate.

---

## 3. Estensione Parametri di Generazione (`GenerateConfig`) *(Implementato)*

- **Stato:** Implementato in `src/raglab/pipeline_models.py` (`prompt`, `temperature`, `require_sources`), `src/raglab/composable.py` e `frontend/src/GraphStudio.tsx`.
- **Nota:** `prompt` (istruzioni di sistema/ruolo per il nodo Risposta), `temperature` opzionale (`0.0–2.0`) e `require_sources` (`auto`/`true`/`false`) sono già configurabili direttamente nell'inspector del nodo **Generate Answer (LLM)**.

---

## 4. Sweep su Parsing, Vettori Densi e Costruzione GraphRAG

- **Obiettivo:** Estendere gli esperimenti automatici oltre il retrieval/chunking BM25 e la scelta tra indici pre-costruiti, orchestrando in sicurezza varianti che ricostruiscono in automatico parsing (`ParseConfig`), indici vettoriali densi e Knowledge Graph (`BuildConfig`) con stime dedicate di tempo, disco e chiamate.

---

## 5. Server MCP di AI Studio per Coding Agent *(Implementato)*

- **Stato:** Implementato in `src/raglab/mcp_server.py` (zero-dipendenze aggiuntive, lock cross-process in `src/raglab/locks.py`, service layer di ingestione in `src/raglab/ingestion_service.py` e notifica live nel frontend `GraphStudio`).
- **Trasporti:** `stdio` tramite `raglab --workspace <dir> mcp [--allow-path ...] [--read-only]` e Streamable HTTP `/mcp` dentro `raglab serve`.
- **Tool disponibili (9):** `list_workspace_resources`, `rag_search`, `ingest_sources`, `get_flowgraph_catalog`, `get_flowgraph`, `validate_flowgraph`, `save_flowgraph`, `run_flowgraph`, `evaluate_flowgraph`.
- **Documentazione:** Vedi `README.md` e `docs/USER_GUIDE.md` per la configurazione di Claude Code, Cursor, Antigravity, Windsurf e Codex.

---

## 6. Agent Orchestratore

- **Obiettivo:** Introdurre un nodo e una modalità **Agent Orchestratore** in grado di pianificare, scomporre e delegare sotto-task a più agenti specializzati, pipeline RAG/GraphRAG, strumenti locali e server MCP collegati nel FlowGraph, aggregando i risultati intermedi fino alla risposta finale.
- **Requisiti chiave:** Controllo rigoroso dei budget (chiamate, token, profondità di delega), tracciamento live gerarchico nel pannello Trace e meccanismi di verifica/fallback sui risultati dei sotto-agenti.
