# Roadmap & Milestone Futuri

Questo documento traccia le evoluzioni strategiche rimandate rispetto al rilascio corrente (focus su esecuzione 100% locale su FlowGraph e Auto-Tune guidato).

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

## 3. Estensione Parametri di Generazione (`GenerateConfig`)

- **Obiettivo:** Valutare e introdurre campi opzionali retrocompatibili sul nodo di generazione (come `temperature` e `system_prompt` personalizzabile) previa verifica della compatibilità con tutti i grafi salvati, i dialetti dei provider locali e il sottosistema Advisor.

---

## 4. Sweep su Parsing, Vettori Densi e Costruzione GraphRAG

- **Obiettivo:** Estendere gli esperimenti automatici oltre il retrieval/chunking BM25 e la scelta tra indici pre-costruiti, orchestrando in sicurezza varianti che ricostruiscono in automatico parsing (`ParseConfig`), indici vettoriali densi e Knowledge Graph (`BuildConfig`) con stime dedicate di tempo, disco e chiamate.
