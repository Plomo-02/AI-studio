# 07: MCP stdio locale, Script Python custom in sottoprocesso isolato e Libreria Skill (SKILL.md)

**What to build:** Espandere l'ecosistema di estensione degli agenti aggiungendo il trasporto locale **MCP `stdio`** (protetto da flag di sicurezza), un registro CRUD/test di **script Python custom** eseguiti in sottoprocesso isolato e una **libreria Skill** nel formato standard `SKILL.md` (importabile o modificabile in UI) gestiti nella scheda *Impostazioni → Strumenti & Skill* con `SearchablePicker`.

**Blocked by:** 01: SearchablePicker trasversale, Progressive Disclosure e riorganizzazione di Impostazioni & Documenti

**Status:** resolved

- [x] La piattaforma espone il flag di opt-in `RAG_ALLOW_LOCAL_EXECUTION` che governa l'esecuzione sia di MCP `stdio` sia di script Python custom (restituendo errore chiaro `403` quando disabilitato)
- [x] Le connessioni MCP supportano `transport: "http" | "stdio"` con comando, argomenti, directory opzionale e variabili ambiente cifrate in `SecretStore`, condividendo ispezione tool (`initialize` + `tools/list`), `allowed_tools` e `allow_writes` con chiusura pulita del processo
- [x] Il registro Python Tool permette CRUD, definizione JSON Schema input, codice con contratto `def run(args: dict, context: dict)`, pulsante **"Testa script"** ed esecuzione rigorosa in sottoprocesso isolato (`python -I`, ambiente ripulito, directory temporanea, timeout e tetto output `<= 256 KB`)
- [x] Il registro Skill supporta formato `SKILL.md` (YAML frontmatter `name` + `description` + corpo istruzioni), import da testo/file, modifica, eliminazione e filtro ricercabile
- [x] La scheda *Impostazioni → Strumenti & Skill* unifica MCP HTTP/`stdio`, Python Tool, Endpoint HTTP, Decision Model e Skill tramite `SearchablePicker`, con copertura pytest reale su subprocess MCP `stdio`, isolamento Python e parsing `SKILL.md`

## Comments

- **2026-12-02**: Implementati:
  - Flag `allow_local_execution` (`RAG_ALLOW_LOCAL_EXECUTION`) in `src/raglab/config.py` + propagazione request-scoped via `src/raglab/runtime.py`, `src/raglab/api.py`, `src/raglab/platform.py` con risposte HTTP `403` quando disabilitato.
  - Trasporto MCP `stdio` (`StdioMCPClient`, `Connection.transport = "http" | "stdio"`, env cifrate in `SecretStore`, cleanup deterministico `terminate`/`kill`/`wait` in `finally`, `PUT /api/mcp/connections/{id}`) in `src/raglab/agent_tools.py` e `Toolset.close()` in `src/raglab/agent_runtime.py`.
  - Registro CRUD e runner isolato `python -I` (`src/raglab/python_tools.py`, `src/raglab/_python_tool_runner.py`) con validazione JSON Schema Draft 2020-12, `TemporaryDirectory`, ambiente ripulito, timeout e limite output `<= 256 KB` + API `/api/tools/python`.
  - Libreria Skill `SKILL.md` (`src/raglab/skills_store.py`) con parser/serializer YAML frontmatter stdlib, CRUD `.skills/` e endpoint `/api/skills` + `/api/skills/import` (JSON e upload multipart `.md`).
  - UI in `frontend/src/MCPConnections.tsx`, `frontend/src/PythonToolsPanel.tsx`, `frontend/src/SkillsPanel.tsx`, `frontend/src/SetupPanel.tsx` (tab *Strumenti & Skill* con `SearchablePicker` e *Opzioni avanzate*) + helper puri e test Vitest in `frontend/src/toolHelpers.ts` e `frontend/src/__tests__/toolHelpers.test.ts`.
  - Suite `tests/test_mcp_stdio_python_skills.py` con sottoprocessi reali MCP `stdio` e Python isolati.
