# 05: Vincoli hard (latenza/costo/errori), filtro vincitore e frontiera di Pareto

**What to build:** Aggiungere vincoli operativi opzionali (`max_mean_ms`, `max_cost_usd`, `max_error_rate` default `0.0`) al modello esperimenti, alla logica di selezione del vincitore e all'interfaccia. Quando i vincoli escludono tutte le varianti complete, lasciare il vincitore assente (`best = None`) con dettaglio esplicito di quanti candidati ciascun vincolo ha filtrato; annotare tutte le varianti complete sulla frontiera di Pareto rispetto a qualità, latenza media e costo, esponendo badge Pareto e pulsante **"Applica questa variante"** su ogni riga completata della classifica.

**Blocked by:** 04 — Cache persistente dei trial e potatura intelligente a 2 fasi

**Status:** resolved

- [x] Solo le varianti che rispettano integralmente i vincoli impostati possono essere elette vincitore; tra le ammissibili vince quella con punteggio primario migliore (con tie-break su costo/latenza).
- [x] Se nessuna variante soddisfa i vincoli, il report restituisce `best: null` insieme al riepilogo delle esclusioni per vincolo e la UI spiega chiaramente perché non c'è un vincitore automatico.
- [x] Ogni variante completa viene marcata con il flag di non-dominanza Pareto rispetto a score, latenza media e costo, visibile in tabella come badge **Pareto**.
- [x] Ogni riga completata in classifica consente di applicare direttamente quella configurazione al FlowGraph anche quando `best` è assente.
