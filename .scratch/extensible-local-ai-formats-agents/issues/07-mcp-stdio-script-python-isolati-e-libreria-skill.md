# 07: MCP stdio locale, Script Python custom in sottoprocesso isolato e Libreria Skill (SKILL.md)

**What to build:** Espandere l'ecosistema di estensione degli agenti aggiungendo il trasporto locale **MCP `stdio`** (protetto da flag di sicurezza), un registro CRUD/test di **script Python custom** eseguiti in sottoprocesso isolato e una **libreria Skill** nel formato standard `SKILL.md` (importabile o modificabile in UI) gestiti nella scheda *Impostazioni → Strumenti & Skill* con `SearchablePicker`.

**Blocked by:** 01: SearchablePicker trasversale, Progressive Disclosure e riorganizzazione di Impostazioni & Documenti

**Status:** ready-for-agent

- [ ] La piattaforma espone il flag di opt-in `RAG_ALLOW_LOCAL_EXECUTION` che governa l'esecuzione sia di MCP `stdio` sia di script Python custom (restituendo errore chiaro `403` quando disabilitato)
- [ ] Le connessioni MCP supportano `transport: "http" | "stdio"` con comando, argomenti, directory opzionale e variabili ambiente cifrate in `SecretStore`, condividendo ispezione tool (`initialize` + `tools/list`), `allowed_tools` e `allow_writes` con chiusura pulita del processo
- [ ] Il registro Python Tool permette CRUD, definizione JSON Schema input, codice con contratto `def run(args: dict, context: dict)`, pulsante **"Testa script"** ed esecuzione rigorosa in sottoprocesso isolato (`python -I`, ambiente ripulito, directory temporanea, timeout e tetto output `<= 256 KB`)
- [ ] Il registro Skill supporta formato `SKILL.md` (YAML frontmatter `name` + `description` + corpo istruzioni), import da testo/file, modifica, eliminazione e filtro ricercabile
- [ ] La scheda *Impostazioni → Strumenti & Skill* unifica MCP HTTP/`stdio`, Python Tool, Endpoint HTTP, Decision Model e Skill tramite `SearchablePicker`, con copertura pytest reale su subprocess MCP `stdio`, isolamento Python e parsing `SKILL.md`
