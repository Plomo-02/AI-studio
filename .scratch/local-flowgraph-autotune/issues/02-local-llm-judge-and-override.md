# 02: LLM-as-a-Judge su provider locale del workspace e override per esperimento

**What to build:** Collegare la valutazione automatica LLM-as-a-Judge al profilo Chat/Generazione configurato nel workspace (mantenendo il fallback ambientale quando assente) sia nella valutazione di singole run sia negli esperimenti Auto-Tune sulle metriche giudicate (`faithfulness`, `answer_relevance`, `answer_correctness`). Aggiungere alla configurazione degli esperimenti un override opzionale `judge_provider_id` e `judge_model` (API backend + selettore UI) e persistere nel report e nei giudizi i riferimenti effettivi del giudice utilizzato.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] Senza `OPENROUTER_API_KEY` e con un profilo Chat/Generazione locale nel workspace, valutare una run completata e lanciare un esperimento con metrica giudicata completa localmente con punteggi validi e costo locale zero.
- [x] Impostando `judge_provider_id` e `judge_model` sull'esperimento, le chiamate di generazione usano il profilo della pipeline mentre il giudice usa il provider/modello fissato, persistendo i metadati del giudice nel report e nei singoli giudizi.
- [x] Un `judge_provider_id` inesistente o privo di capacità Chat viene rifiutato già in fase di preflight e avvio con errore chiaro di validazione.
- [x] Il pannello esperimenti espone il selettore opzionale del provider/modello giudice quando è scelta una metrica giudicata, con etichette bilingui IT/EN.
