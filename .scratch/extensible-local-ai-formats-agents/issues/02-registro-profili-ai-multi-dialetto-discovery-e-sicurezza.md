# 02: Registro Profili AI multi-dialetto (OpenRouter, Ollama, vLLM, OpenAI-compatible), discovery e sicurezza rete

**What to build:** Permettere di configurare in *Impostazioni* più profili AI oltre a OpenRouter (`Ollama`, `vLLM`, `LM Studio` e server OpenAI-compatible) con discovery automatica dei modelli, assegnazione indipendente per ruolo, override sul singolo nodo Flowgraph, normalizzazione del dialetto HTTP, policy di sicurezza localhost vs LAN e contabilità economica a costo zero locale.

**Blocked by:** 01: SearchablePicker trasversale, Progressive Disclosure e riorganizzazione di Impostazioni & Documenti

**Status:** ready-for-agent

- [ ] Gli utenti possono creare, modificare, testare ed eliminare profili AI per workspace con segreti ed header custom cifrati, scegliendo tipo (`openrouter`, `ollama`, `openai_compatible`), `base_url`, chiave opzionale, timeout, path endpoint opzionali e parametri base di generazione
- [ ] Il pulsante **"Testa connessione & carica modelli"** interroga `/v1/models` con fallback automatico `/api/tags` per Ollama e aggiorna le capacità dichiarate (`chat`, `embeddings`, `vision`, `rerank`, `late_chunking`)
- [ ] `localhost`, `127.0.0.1` e `::1` sono ammessi di default nei profili AI, mentre host LAN privati richiedono opt-in esplicito tramite configurazione di piattaforma
- [ ] I payload inviati a `ollama` e `openai_compatible` omettono i campi specifici OpenRouter (evitando errori HTTP `400`) e commutano automaticamente il parsing PDF `openrouter_pdf` su `vision` PNG locale
- [ ] Le chiamate verso profili locali registrano costo zero locale (`$0.00 (locale)`) senza marcare la run o il Confronto A/B come costo parziale o sconosciuto
- [ ] Gli utenti possono assegnare un profilo predefinito per ruolo e fare override con un selettore ricercabile direttamente sui nodi Flowgraph e nei modelli locali senza prefisso `provider/`
- [ ] Test HTTP backend e unitari frontend verificano CRUD, discovery, guardie SSRF LAN, dialetti e contabilità locale
