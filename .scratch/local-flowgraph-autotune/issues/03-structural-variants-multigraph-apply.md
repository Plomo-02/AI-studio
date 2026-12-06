# 03: Varianti strutturali (toggle ON/OFF pass-through, multi-grafo) e applicazione flessibile

**What to build:** Estendere il motore degli esperimenti con due meccanismi strutturali complementari: accensione/spegnimento (`ON/OFF`) di nodi opzionali pass-through del grafo attivo (`hyde`, `multi_query`, `rerank`, `mmr`, `rewrite`) con rimozione del nodo `OFF`, ricablaggio degli archi ingresso/uscita e skip automatico degli assi figli appartenenti a quel nodo; modalità dedicata **"Confronta grafi salvati"** per confrontare da `2` a `5` grafi salvati così come sono sullo stesso dataset e indice attivo. Estendere infine l'endpoint e la UI di applicazione per applicare qualsiasi variante completata al canvas FlowGraph con conferma leggera se la bozza è stata modificata.

**Blocked by:** 01 — Parità locale per embedding, validazione e preflight FlowGraph

**Status:** resolved

- [x] Un toggle strutturale `OFF` su un nodo pass-through genera una variante con il nodo rimosso e gli archi compatibili ricablati, escludendo dal prodotto cartesiano eventuali assi parametrici sullo stesso nodo quando impostato su `OFF`.
- [x] La modalità **"Confronta grafi salvati"** accetta da `2` a `5` grafi `query`, usa il primo come baseline, esegue il confronto sullo stesso Golden Dataset e consente di applicare qualsiasi grafo confrontato al canvas.
- [x] L'endpoint di applicazione accetta un `variant_id` opzionale e restituisce il grafo pronto (preservando il layout atteso) più un flag di drift se il canvas corrente è diverso da quello originale.
- [x] In UI ogni variante completata offre un'azione diretta di applicazione al FlowGraph, chiedendo conferma quando il canvas locale ha subito modifiche intercorse (mantenendo il supporto Undo).
