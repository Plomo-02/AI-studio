# 08: Configurazione inline sul nodo Agente (Skill on_demand/always_on, Tool Python/HTTP/built-in e MCP) con merge retrocompatibile

**What to build:** Permettere all'utente che clicca qualsiasi nodo Agente sul Flowgraph di configurarne direttamente **Skill** (`on_demand` con caricamento `load_skill` o `always_on`), **strumenti built-in / HTTP / Python custom** e **server MCP (HTTP e `stdio`)** tramite `SearchablePicker` e creazione rapida `+ Crea nuovo`, mostrando badge compatti sulla card del nodo e mantenendo retrocompatibilità totale tramite merge deduplicato con eventuali nodi tool esterni collegati alle porte dell'agente.

**Blocked by:** 02: Registro Profili AI multi-dialetto (OpenRouter, Ollama, vLLM, OpenAI-compatible), discovery e sicurezza rete, 07: MCP stdio locale, Script Python custom in sottoprocesso isolato e Libreria Skill (SKILL.md)

**Status:** resolved

- [x] Cliccando un nodo Agente (`agent`, `react_agent`, `self_rag`, `reflection_agent`, `agent_loop`), l'ispettore espone configurazione diretta e ricercabile di Skill (con toggle `on_demand` / `always_on`), built-in/HTTP/Python tool e una o più connessioni MCP (con filtri tool e `allow_writes`)
- [x] Ogni sottosezione dell'ispettore offre un modale/drawer rapido **`+ Crea nuovo`** per creare al volo una Skill, uno script Python o una connessione MCP senza lasciare il Flowgraph, sincronizzato con *Impostazioni*
- [x] A runtime e in validazione, risorse inline dell'agente ed eventuali nodi esterni collegati (`tools`, `mcp_tools`, `tools_merge`) vengono uniti con deduplicazione deterministica e mostrati nel riepilogo *"Strumenti effettivi attivi"*
- [x] Le Skill `on_demand` forniscono nel prompt solo indice `name`+`description` e abilitano il tool interno `load_skill(name)` tracciato in `Live Trace`, mentre `always_on` iniettano le istruzioni nel prompt di sistema
- [x] La card del nodo Agente sul canvas mostra badge compatti aggiornati (es. MCP, tool Python, Skill) senza ingrandire la larghezza della card, coperto da test pytest runtime e Vitest sul merge/badge

## Comments

- **2026-12-02:** Implemented inline agent configuration across `agent_models.py` (`InlineSkillRef`, `InlineToolsSpec`, `InlineMCPConnectionRef` on `AgentConfig` / inherited by `LoopConfig`), `agent_runtime.py` (`always_on` prompt injection, `on_demand` index + `load_skill(name)` tool traced in `Live Trace`, isolated Python tool execution guarded by `require_local_execution`, deterministic deduplicated merge via `merge_tool_bundles`), `composable.py` (`execution_plan` validation, collision detection, call & dense retrieval accounting for inline + external tools), and Flowgraph Studio UI (`InlineResourceModal.tsx`, `AgentFields.tsx`, `GraphNode.tsx`, `GraphStudio.tsx`, `toolHelpers.ts`, `graph-studio.css`). Verified with `ruff`, `pytest`, `vitest`, and `tsc -b && vite build`.
