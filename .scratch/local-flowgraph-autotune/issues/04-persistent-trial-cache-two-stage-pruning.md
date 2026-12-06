# 04: Cache persistente dei trial e potatura intelligente a 2 fasi

**What to build:** Garantire l'esecuzione rigorosamente sequenziale degli esperimenti ed introdurre una cache persistente per workspace a livello di singolo trial, indicizzata per grafo semantico, indice, domanda, flag generazione, obiettivo e firma effettiva dei provider/modelli risolti (`provider_id`, `base_url`, `model` per generazione, embedding e giudice) con flag opzionale per ignorarla. Aggiungere la potatura deterministica a 2 fasi sopra soglia (screening rapido su sottoinsieme `dev` ~30% min 5 max 10 — usando `evidence_recall_at_5` a costo zero quando l'obiettivo è giudicato ma cambiano solo stadi pre-generazione — seguito da promozione di baseline + top-K sull'intero `dev` e holdout `test`) con opzione esplicita per forzare la brute force esaustiva al 100%.

**Blocked by:** 01 — Parità locale per embedding, validazione e preflight FlowGraph, 02 — LLM-as-a-Judge su provider locale del workspace e override per esperimento, 03 — Varianti strutturali (toggle ON/OFF pass-through, multi-grafo) e applicazione flessibile

**Status:** resolved

- [x] I trial identici rieseguiti in esperimenti diversi riutilizzano il risultato dalla cache persistente senza nuove chiamate ai modelli, riducendo latenza e chiamate nel report (`cache_hits`).
- [x] Cambiare il modello locale o l'endpoint di un profilo default nel workspace oppure attivare **"Ignora cache"** invalida correttamente l'uso di risultati obsoleti.
- [x] Sopra soglia (`> 12` varianti o `> 120` run stimate su `dev`) con `exhaustive: false`, la potatura a 2 fasi esegue Fase 1 deterministica e Fase 2 su `baseline` + top-K finalisti; quando le varianti toccano solo stadi pre-generazione con obiettivo LLM-as-a-judge, la Fase 1 non invoca generazione né giudice.
- [x] Attivando **"Brute force esaustiva (100%)"** tutte le varianti vengono valutate sull'intero split `dev` e il preflight espone chiaramente varianti, run stimate, modalità 2 fasi/esaustiva e hit cache previsti.
