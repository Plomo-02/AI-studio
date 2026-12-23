import { useMemo, useRef, useState } from 'react';
import { BookOpen, Code2, Cpu, Layers3, LoaderCircle, MessageSquareText, Plug, Plus, RefreshCw, Search, ShieldCheck, SlidersHorizontal, Trash2, Wrench } from 'lucide-react';
import {
  AGENT_CONTEXT_KEYS,
  collectAgentPromptVariables,
  findUnconnectedPromptVariables,
  insertPromptVariable,
  resolveContextInputs,
  type AgentContextKey,
} from './agentPrompts';
import { api } from './api';
import type { Graph } from './graphTypes';
import { EndpointTools } from './EndpointTools';
import { InlineResourceModal, type InlineResourceKind } from './InlineResourceModal';
import { MCPConnections } from './MCPConnections';
import { MemoryFields } from './MemoryFields';
import { ProviderOverrideField } from './ProviderOverrideField';
import { SearchablePicker, type PickerItem } from './SearchablePicker';
import { StringListInput } from './StringListInput';
import { useUIPreferences } from './uiPreferences';
import {
  computeEffectiveAgentTools,
  normalizeInlineMcpConnections,
  normalizeInlineSkills,
  normalizeInlineTools,
  type BuiltinToolName,
  type ExternalToolNodeSummary,
  type InlineMCPConnectionRef,
  type InlineSkillMode,
  type InlineSkillRef,
  type InlineToolsSpec,
} from './toolHelpers';

export type AgentResourceCatalogs = {
  skills: Array<{ id: string; name: string; description?: string }>;
  endpoints: Array<{ id: string; name: string; description?: string; url?: string }>;
  pythonTools: Array<{ id: string; name: string; description?: string }>;
  mcpConnections: Array<{ id: string; name: string; transport?: string; url?: string; command?: string }>;
  loading?: boolean;
  error?: string;
};

type DiscoveredMcpTool = {
  name: string;
  description?: string;
  annotations?: { readOnlyHint?: boolean };
};

export const agentKinds = ['agent', 'react_agent', 'self_rag', 'reflection_agent', 'agent_loop'];

export function AgentFields({
  kind,
  value,
  onChange,
  disabled,
  model,
  graph,
  nodeId,
  catalogs,
  connectedExternalTools = [],
  onRefreshCatalogs,
  onRegistryChange,
  allowLocalExecution,
}: {
  kind: string;
  value: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  disabled: boolean;
  model: string;
  graph?: Graph;
  nodeId?: string;
  catalogs?: AgentResourceCatalogs;
  connectedExternalTools?: ExternalToolNodeSummary[];
  onRefreshCatalogs?: () => void;
  onRegistryChange?: () => void;
  allowLocalExecution?: boolean;
}) {
  const { locale, tr } = useUIPreferences();
  const [modalKind, setModalKind] = useState<InlineResourceKind | null>(null);
  const userPromptRef = useRef<HTMLTextAreaElement>(null);
  const promptVariables = useMemo(
    () => collectAgentPromptVariables(graph, nodeId, kind, Boolean(value.memory)),
    [graph, nodeId, kind, value.memory],
  );
  const userPromptText = String(value.user_prompt ?? '');
  const unconnectedVars = useMemo(
    () => (userPromptText.trim() ? findUnconnectedPromptVariables(userPromptText, promptVariables) : []),
    [userPromptText, promptVariables],
  );
  const selectedContextInputs = useMemo(
    () => resolveContextInputs(value.context_inputs),
    [value.context_inputs],
  );
  const contextKeyLabels: Record<AgentContextKey, string> = {
    question: tr('question (Domanda)', 'question (Query)'),
    previous: tr('previous (Risposta precedente)', 'previous (Previous answer)'),
    data: tr('data (Dati strutturati)', 'data (Structured data)'),
    sources: tr('sources (Fonti e passaggi)', 'sources (Evidence passages)'),
    conversation_memory: tr('conversation_memory (Memoria)', 'conversation_memory (Memory)'),
    review_feedback: tr('review_feedback (Feedback revisore)', 'review_feedback (Reviewer feedback)'),
  };

  function handleInsertVariable(token: string) {
    const el = userPromptRef.current;
    const next = insertPromptVariable(
      userPromptText,
      token,
      el?.selectionStart ?? null,
      el?.selectionEnd ?? null,
    );
    onChange('user_prompt', next.value);
    window.requestAnimationFrame(() => {
      const target = userPromptRef.current;
      if (!target) return;
      target.focus();
      target.setSelectionRange(next.cursor, next.cursor);
    });
  }

  function handleToggleContextInput(key: AgentContextKey, checked: boolean) {
    const next = AGENT_CONTEXT_KEYS.filter(item =>
      item === key ? checked : selectedContextInputs.includes(item),
    );
    onChange('context_inputs', next.length === AGENT_CONTEXT_KEYS.length ? null : next);
  }
  const builtinToolMeta = useMemo<Array<{ id: BuiltinToolName; label: string; description: string }>>(
    () => [
      {
        id: 'search',
        label: tr('search · Ricerca nell’indice', 'search · Index search'),
        description: tr(
          'Cerca passaggi nell’indice collegato con il metodo configurato.',
          'Searches passages in the connected index with the configured retrieval mode.',
        ),
      },
      {
        id: 'read_document',
        label: tr('read_document · Lettura documenti', 'read_document · Read document'),
        description: tr(
          'Legge il testo di un documento presente nell’indice collegato.',
          'Reads full text of a document from the connected index.',
        ),
      },
      {
        id: 'calculator',
        label: tr('calculator · Calcolatrice', 'calculator · Calculator'),
        description: tr(
          'Valuta espressioni aritmetiche semplici in modo deterministico.',
          'Evaluates simple arithmetic expressions deterministically.',
        ),
      },
    ],
    [tr],
  );
  const sourceLabels: Record<'inline' | 'external' | 'merged' | 'skill', string> = {
    inline: 'inline',
    external: tr('nodo collegato', 'connected node'),
    merged: tr('unito (deduplicato)', 'merged (deduplicated)'),
    skill: tr('skill on-demand', 'on-demand skill'),
  };
  const [inspectedMcpTools, setInspectedMcpTools] = useState<Record<string, DiscoveredMcpTool[]>>({});
  const [inspectingId, setInspectingId] = useState<string | null>(null);
  const [inspectError, setInspectError] = useState<Record<string, string>>({});

  const skills = useMemo(() => normalizeInlineSkills(value.skills), [value.skills]);
  const inlineTools = useMemo(() => normalizeInlineTools(value.inline_tools), [value.inline_tools]);
  const inlineMcp = useMemo(
    () => normalizeInlineMcpConnections(value.inline_mcp_connections),
    [value.inline_mcp_connections],
  );

  const effectiveSummary = useMemo(
    () => computeEffectiveAgentTools(value, connectedExternalTools, catalogs, locale),
    [value, connectedExternalTools, catalogs, locale],
  );

  const skillCatalogMap = useMemo(
    () => new Map((catalogs?.skills ?? []).map(s => [s.id, s])),
    [catalogs?.skills],
  );
  const mcpCatalogMap = useMemo(
    () => new Map((catalogs?.mcpConnections ?? []).map(m => [m.id, m])),
    [catalogs?.mcpConnections],
  );

  const skillPickerItems: PickerItem[] = useMemo(() => {
    const modeById = new Map(skills.map(s => [s.skill_id, s.mode]));
    return (catalogs?.skills ?? []).map(sk => {
      const mode = modeById.get(sk.id);
      return {
        id: sk.id,
        label: sk.name,
        description: sk.description,
        category: 'skill',
        categoryLabel: 'Skill',
        badge: mode ? (mode === 'always_on' ? 'always_on' : 'on_demand') : 'SKILL.md',
        badgeTone: mode === 'always_on' ? 'purple' : 'default',
      };
    });
  }, [catalogs?.skills, skills]);

  const toolPickerItems: PickerItem[] = useMemo(() => {
    const builtins: PickerItem[] = builtinToolMeta.map(b => ({
      id: `builtin:${b.id}`,
      label: b.label,
      description: b.description,
      category: 'builtin',
      categoryLabel: tr('Integrati', 'Built-in'),
      badge: 'built-in',
    }));
    const endpoints: PickerItem[] = (catalogs?.endpoints ?? []).map(ep => ({
      id: `endpoint:${ep.id}`,
      label: ep.name,
      description: ep.description,
      meta: ep.url,
      category: 'endpoint',
      categoryLabel: tr('Endpoint HTTP', 'HTTP endpoints'),
      badge: 'HTTP',
    }));
    const pythonItems: PickerItem[] = (catalogs?.pythonTools ?? []).map(py => ({
      id: `python:${py.id}`,
      label: py.name,
      description: py.description,
      category: 'python',
      categoryLabel: tr('Script Python', 'Python scripts'),
      badge: 'Python -I',
      badgeTone: 'green',
    }));
    return [...builtins, ...endpoints, ...pythonItems];
  }, [builtinToolMeta, catalogs?.endpoints, catalogs?.pythonTools, tr]);

  const selectedToolPickerIds = useMemo(
    () => [
      ...inlineTools.enabled.map(id => `builtin:${id}`),
      ...inlineTools.custom_endpoint_tools.map(id => `endpoint:${id}`),
      ...inlineTools.custom_python_tools.map(id => `python:${id}`),
    ],
    [inlineTools],
  );

  const mcpPickerItems: PickerItem[] = useMemo(
    () =>
      (catalogs?.mcpConnections ?? []).map(conn => ({
        id: conn.id,
        label: conn.name,
        description:
          conn.transport === 'stdio'
            ? conn.command || tr('Comando stdio locale', 'Local stdio command')
            : conn.url || tr('Server MCP HTTP', 'HTTP MCP server'),
        category: conn.transport === 'stdio' ? 'stdio' : 'http',
        categoryLabel: conn.transport === 'stdio' ? 'stdio' : 'HTTP',
        badge: conn.transport === 'stdio' ? 'stdio' : 'HTTP',
        badgeTone: conn.transport === 'stdio' ? 'orange' : 'default',
      })),
    [catalogs?.mcpConnections, tr],
  );

  function updateSkills(next: InlineSkillRef[]) {
    onChange('skills', next);
  }

  function toggleSkill(skillId: string) {
    if (skills.some(s => s.skill_id === skillId)) {
      updateSkills(skills.filter(s => s.skill_id !== skillId));
    } else {
      updateSkills([...skills, { skill_id: skillId, mode: 'on_demand' }]);
    }
  }

  function setSkillMode(skillId: string, mode: InlineSkillMode) {
    updateSkills(skills.map(s => (s.skill_id === skillId ? { ...s, mode } : s)));
  }

  function updateInlineTools(next: InlineToolsSpec) {
    const empty =
      next.enabled.length === 0 &&
      next.custom_endpoint_tools.length === 0 &&
      next.custom_python_tools.length === 0;
    onChange('inline_tools', empty ? null : next);
  }

  function toggleInlineTool(prefixedId: string) {
    const [ns, rawId] = prefixedId.split(':', 2);
    if (!rawId) return;
    if (ns === 'builtin') {
      const toolName = rawId as BuiltinToolName;
      const enabled = inlineTools.enabled.includes(toolName)
        ? inlineTools.enabled.filter(item => item !== toolName)
        : [...inlineTools.enabled, toolName];
      updateInlineTools({ ...inlineTools, enabled });
    } else if (ns === 'endpoint') {
      const custom_endpoint_tools = inlineTools.custom_endpoint_tools.includes(rawId)
        ? inlineTools.custom_endpoint_tools.filter(item => item !== rawId)
        : [...inlineTools.custom_endpoint_tools, rawId];
      updateInlineTools({ ...inlineTools, custom_endpoint_tools });
    } else if (ns === 'python') {
      const custom_python_tools = inlineTools.custom_python_tools.includes(rawId)
        ? inlineTools.custom_python_tools.filter(item => item !== rawId)
        : [...inlineTools.custom_python_tools, rawId];
      updateInlineTools({ ...inlineTools, custom_python_tools });
    }
  }

  function updateMcpList(next: InlineMCPConnectionRef[]) {
    onChange('inline_mcp_connections', next);
  }

  function toggleMcpConnection(connectionId: string) {
    if (inlineMcp.some(c => c.connection_id === connectionId)) {
      updateMcpList(inlineMcp.filter(c => c.connection_id !== connectionId));
    } else {
      updateMcpList([
        ...inlineMcp,
        {
          connection_id: connectionId,
          tools_selection: 'all',
          allowed_tools: [],
          allow_writes: false,
        },
      ]);
    }
  }

  function patchMcpConnection(connectionId: string, patch: Partial<InlineMCPConnectionRef>) {
    updateMcpList(
      inlineMcp.map(c => (c.connection_id === connectionId ? { ...c, ...patch } : c)),
    );
  }

  async function inspectMcpConnection(connectionId: string) {
    setInspectingId(connectionId);
    setInspectError(prev => ({ ...prev, [connectionId]: '' }));
    try {
      const res = await api<{ tools: DiscoveredMcpTool[] }>(
        `/api/mcp/connections/${connectionId}/inspect`,
        {},
      );
      setInspectedMcpTools(prev => ({ ...prev, [connectionId]: res.tools ?? [] }));
    } catch (err) {
      setInspectError(prev => ({
        ...prev,
        [connectionId]:
          err instanceof Error
            ? err.message
            : tr('Ispezione MCP non riuscita', 'MCP inspection failed'),
      }));
    } finally {
      setInspectingId(null);
    }
  }

  function handleCreatedResource(createdKind: InlineResourceKind, created: Record<string, unknown>) {
    const createdId = typeof created.id === 'string' ? created.id : '';
    if (createdId) {
      if (createdKind === 'skill') {
        if (!skills.some(s => s.skill_id === createdId)) {
          updateSkills([...skills, { skill_id: createdId, mode: 'on_demand' }]);
        }
      } else if (createdKind === 'python') {
        if (!inlineTools.custom_python_tools.includes(createdId)) {
          updateInlineTools({
            ...inlineTools,
            custom_python_tools: [...inlineTools.custom_python_tools, createdId],
          });
        }
      } else if (createdKind === 'endpoint') {
        if (!inlineTools.custom_endpoint_tools.includes(createdId)) {
          updateInlineTools({
            ...inlineTools,
            custom_endpoint_tools: [...inlineTools.custom_endpoint_tools, createdId],
          });
        }
      } else if (createdKind === 'mcp') {
        if (!inlineMcp.some(c => c.connection_id === createdId)) {
          updateMcpList([
            ...inlineMcp,
            {
              connection_id: createdId,
              tools_selection: 'all',
              allowed_tools: [],
              allow_writes: false,
            },
          ]);
        }
      }
    }
    onRefreshCatalogs?.();
    onRegistryChange?.();
  }

  const number = (key: string, label: string, min: number, max: number) => (
    <label>
      {label}
      <input
        type="number"
        aria-label={label}
        value={Number(value[key] ?? min)}
        min={min}
        max={max}
        disabled={disabled}
        onChange={e => {
          const raw = e.target.value;
          if (raw === '') return;
          const parsed = Number(raw);
          if (Number.isFinite(parsed)) onChange(key, parsed);
        }}
      />
    </label>
  );
  const optionalNumber = (key: string, label: string, min: number, step: number) => (
    <label>
      {label}
      <input
        type="number"
        aria-label={label}
        value={value[key] == null ? '' : Number(value[key])}
        min={min}
        step={step}
        placeholder={tr('Nessun limite', 'No limit')}
        disabled={disabled}
        onChange={e => onChange(key, e.target.value === '' ? null : Number(e.target.value))}
      />
    </label>
  );

  const outputFields = (value.output_fields ?? []) as Array<{ name: string; type: string }>;

  return (
    <>
      <section className="agent-section-card" aria-label={tr('Prompt e contesto', 'Prompts & context')}>
        <div className="agent-section-header">
          <MessageSquareText size={14} />
          <h3>{tr('Prompt e contesto', 'Prompts & context')}</h3>
        </div>
        <label>
          {tr('System prompt (ruolo e regole)', 'System prompt (role & rules)')}
          <textarea
            aria-label={tr('Prompt dell’agente', 'Agent system prompt')}
            rows={5}
            maxLength={12000}
            disabled={disabled}
            placeholder={tr('Definisci ruolo, tono e regole dell’agente…', 'Define the agent’s role, tone, and rules…')}
            value={String(value.prompt ?? '')}
            onChange={e => onChange('prompt', e.target.value)}
          />
        </label>

        <label>
          {tr('User prompt (template del messaggio)', 'User prompt (message template)')}
          <textarea
            ref={userPromptRef}
            aria-label={tr('User prompt dell’agente', 'Agent user prompt')}
            rows={4}
            maxLength={12000}
            disabled={disabled}
            placeholder={tr(
              'Opzionale. Es.: Rispondi a {{question}} tenendo conto di {{previous}} e {{sources}}',
              'Optional. e.g. Answer {{question}} using {{previous}} and {{sources}}',
            )}
            value={userPromptText}
            onChange={e => onChange('user_prompt', e.target.value)}
          />
        </label>

        <div className="agent-prompt-vars" aria-label={tr('Variabili di contesto disponibili', 'Available context variables')}>
          <small>
            {tr(
              'Clicca una variabile per inserirla nel User prompt (evidenziate = collegate al nodo):',
              'Click a variable to insert it into the User prompt (highlighted = connected):',
            )}
          </small>
          <div className="agent-var-chips">
            {promptVariables.map(item => (
              <button
                key={item.token}
                type="button"
                disabled={disabled}
                className={`agent-var-chip ${item.connected ? 'connected' : 'unconnected'}`}
                title={
                  item.connected
                    ? tr(
                        `Collegata${item.sourceNodeId ? ` da ${item.sourceNodeId}` : ''}${item.fieldType ? ` (${item.fieldType})` : ''}`,
                        `Connected${item.sourceNodeId ? ` from ${item.sourceNodeId}` : ''}${item.fieldType ? ` (${item.fieldType})` : ''}`,
                      )
                    : tr('Non collegata: inseribile ma vuota finché non colleghi la porta corrispondente', 'Not connected yet: stays empty until wired')
                }
                onClick={() => handleInsertVariable(item.token)}
              >
                <code>{`{{${item.token}}}`}</code>
                {item.sourceNodeId && <span className="agent-var-meta">← {item.sourceNodeId}</span>}
                {item.fieldType && <span className="agent-var-meta">{item.fieldType}</span>}
              </button>
            ))}
          </div>
          {unconnectedVars.length > 0 && (
            <p className="agent-prompt-warning" role="status">
              {tr(
                `Variabili usate senza ingresso collegato: ${unconnectedVars.map(v => `{{${v}}}`).join(', ')}`,
                `Variables referenced without a connected input: ${unconnectedVars.map(v => `{{${v}}}`).join(', ')}`,
              )}
            </p>
          )}
        </div>

        <details className="agent-context-panel">
          <summary>
            {tr('Contesto nel payload JSON', 'Context included in JSON payload')} ({selectedContextInputs.length}/{AGENT_CONTEXT_KEYS.length})
          </summary>
          <small>
            {tr(
              'Controlla quali campi vengono inclusi nel JSON inviato al modello. Le variabili {{...}} nel User prompt vengono risolte comunque senza duplicare i campi deselezionati.',
              'Choose which context fields are sent in the model JSON payload. {{...}} variables in User prompt still resolve without duplicating unchecked fields.',
            )}
          </small>
          <div className="agent-context-checks">
            {AGENT_CONTEXT_KEYS.map(key => (
              <label key={key} className="studio-checkbox">
                <input
                  type="checkbox"
                  disabled={disabled}
                  checked={selectedContextInputs.includes(key)}
                  onChange={e => handleToggleContextInput(key, e.target.checked)}
                />
                <span>{contextKeyLabels[key]}</span>
              </label>
            ))}
          </div>
        </details>

        {['self_rag', 'reflection_agent'].includes(kind) && (
          <label>
            {tr('Prompt di critica / verifica', 'Critique / verification prompt')}
            <textarea
              aria-label={tr('Prompt di critica dell’agente', 'Agent critique prompt')}
              rows={4}
              maxLength={12000}
              disabled={disabled}
              placeholder={tr(
                'Opzionale: personalizza come questo agente valuta la bozza e decide se cercare altre fonti.',
                'Optional: customize how this agent critiques drafts and decides whether to retrieve again.',
              )}
              value={String(value.critique_prompt ?? '')}
              onChange={e => onChange('critique_prompt', e.target.value)}
            />
          </label>
        )}
      </section>

      <section className="agent-section-card" aria-label={tr('Modello e provider', 'Model & provider')}>
        <div className="agent-section-header">
          <Cpu size={14} />
          <h3>{tr('Modello e provider', 'Model & provider')}</h3>
        </div>
        <ProviderOverrideField
          providerId={value.provider_id as string | null | undefined}
          modelValue={value.model as string | null | undefined}
          onProviderChange={v => onChange('provider_id', v)}
          onModelChange={v => onChange('model', v)}
          disabled={disabled}
          capability="chat"
          label={tr('Profilo AI dell’agente', 'Agent AI profile')}
        />
        <label>
          {tr('Modello dell’agente', 'Agent model')}
          <input
            aria-label={tr('Modello dell’agente', 'Agent model')}
            placeholder={model}
            disabled={disabled}
            value={String(value.model ?? '')}
            onChange={e => onChange('model', e.target.value || null)}
          />
        </label>
        <small>
          {tr(
            'Se colleghi la porta modello a un Router facile / difficile, viene usato il modello scelto dal router.',
            'If you connect the model port to an Easy / Hard Router, the model chosen by the router is used.',
          )}
        </small>
      </section>

      <details className="agent-collapsible-card" open={outputFields.length > 0}>
        <summary>
          <span className="agent-inline-title">
            <Layers3 size={14} />
            <span>{tr('Campi strutturati in uscita', 'Structured output fields')}</span>
          </span>
          <span className="tag">{outputFields.length}</span>
        </summary>
        <div className="agent-collapsible-body">
          <small>{tr('L’agente produce anche questi valori tipizzati. Collega l’uscita Data per passarli insieme a un altro nodo.', 'The agent also returns these typed values. Connect the Data output to pass them together to another node.')}</small>
          {outputFields.map((field, index, fields) => (
            <div className="agent-output-field" key={index}>
              <label>
                {tr('Nome campo', 'Field name')}
                <input aria-label={tr(`Nome campo ${index + 1}`, `Field name ${index + 1}`)} disabled={disabled} value={field.name} maxLength={48} onChange={event => {
                  const next = [...fields]; next[index] = { ...field, name: event.target.value }; onChange('output_fields', next);
                }}/>
              </label>
              <label>
                {tr('Tipo campo', 'Field type')}
                <select aria-label={tr(`Tipo campo ${index + 1}`, `Field type ${index + 1}`)} disabled={disabled} value={field.type} onChange={event => {
                  const next = [...fields]; next[index] = { ...field, type: event.target.value }; onChange('output_fields', next);
                }}>
                  {['Boolean', 'Integer', 'Number', 'String', 'Object', 'Array'].map(type => <option key={type}>{type}</option>)}
                </select>
              </label>
              <button type="button" className="secondary-button agent-output-remove" disabled={disabled} aria-label={tr(`Rimuovi campo ${index + 1}`, `Remove field ${index + 1}`)} onClick={() => onChange('output_fields', fields.filter((_, current) => current !== index))}><Trash2 size={14}/></button>
            </div>
          ))}
          <button type="button" className="secondary-button studio-compact-btn" disabled={disabled || outputFields.length >= 16} onClick={() => {
            let name = `field_${outputFields.length + 1}`; let suffix = outputFields.length + 1;
            while (outputFields.some(field => field.name === name)) name = `field_${++suffix}`;
            onChange('output_fields', [...outputFields, { name, type: 'String' }]);
          }}><Plus size={14}/>{tr('Aggiungi campo', 'Add field')}</button>
        </div>
      </details>

      {kind === 'agent_loop' && (
        <div className="loop-settings">
          <h3>{tr('Ciclo di lavoro e verifica', 'Work & verification loop')}</h3>
          <div className="loop-diagram">
            <span>{tr('Agente + strumenti', 'Agent + tools')}</span>
            <span>{tr('→ Revisore', '→ Reviewer')}</span>
            <span>{tr('↻ Feedback oppure uscita', '↻ Feedback or exit')}</span>
          </div>
          {number('max_iterations', tr('Iterazioni massime del loop', 'Max loop iterations'), 1, 8)}
          <label>
            {tr('Prompt del revisore', 'Reviewer prompt')}
            <textarea
              aria-label={tr('Prompt del revisore', 'Reviewer prompt')}
              rows={4}
              disabled={disabled}
              value={String(value.review_prompt ?? '')}
              onChange={e => onChange('review_prompt', e.target.value)}
            />
          </label>
          <label>
            {tr('Modello del revisore', 'Reviewer model')}
            <input
              aria-label={tr('Modello del revisore', 'Reviewer model')}
              placeholder={tr('Come l’agente', 'Same as agent')}
              disabled={disabled}
              value={String(value.reviewer_model ?? '')}
              onChange={e => onChange('reviewer_model', e.target.value || null)}
            />
          </label>
          <label>
            {tr('Al limite di iterazioni', 'On iteration limit')}
            <select
              aria-label={tr('Al limite del loop', 'On loop limit')}
              disabled={disabled}
              value={String(value.on_limit ?? 'abstain')}
              onChange={e => onChange('on_limit', e.target.value)}
            >
              <option value="abstain">{tr('Astieniti se il revisore non approva', 'Abstain if reviewer does not approve')}</option>
              <option value="last_answer">{tr('Restituisci l’ultima risposta, segnalando il limite', 'Return last answer and flag limit')}</option>
            </select>
          </label>
          <small>
            {tr(
              'Ogni iterazione riceve risposta, evidenze e feedback del ciclo precedente. Il revisore può interrompere il loop prima del limite. Tutti i cicli e i tool compaiono nella trace.',
              'Each iteration receives the previous cycle answer, evidence, and feedback. The reviewer can stop the loop early. All cycles and tools appear in the trace.',
            )}
          </small>
        </div>
      )}

      {/* Inline Skill configuration */}
      <section className="agent-inline-section" aria-label={tr('Skill inline dell\'agente', 'Agent inline skills')}>
        <div className="agent-inline-header">
          <div className="agent-inline-title">
            <BookOpen size={14} />
            <h3>{tr('Skill', 'Skills')}</h3>
          </div>
          <button
            type="button"
            className="text-button"
            aria-label={tr('Crea nuova Skill', 'Create new Skill')}
            disabled={disabled}
            onClick={() => setModalKind('skill')}
          >
            <Plus size={13} />
            {tr('Crea nuovo', 'Create new')}
          </button>
        </div>
        <p className="agent-inline-hint">
          {tr(
            'on_demand espone solo indice + tool load_skill(name); always_on inietta le istruzioni nel prompt di sistema.',
            'on_demand exposes only the index + load_skill(name) tool; always_on injects instructions into the system prompt.',
          )}
        </p>
        <SearchablePicker
          compact
          multi
          showCategories={false}
          ariaLabel={tr("Skill dell'agente", 'Agent skills')}
          searchPlaceholder={tr('Cerca skill per nome o descrizione…', 'Search skill by name or description…')}
          emptyText={
            catalogs?.loading
              ? tr('Caricamento skill…', 'Loading skills…')
              : tr('Nessuna skill in libreria. Usa "+ Crea nuovo" per aggiungerne una.', 'No skills in library. Use "+ Create new" to add one.')
          }
          items={skillPickerItems}
          selectedIds={skills.map(s => s.skill_id)}
          disabled={disabled}
          onSelect={toggleSkill}
        />
        {skills.length > 0 && (
          <div className="agent-inline-attached-list">
            {skills.map(ref => {
              const sk = skillCatalogMap.get(ref.skill_id);
              return (
                <div className="agent-inline-attached-item" key={ref.skill_id}>
                  <div className="agent-inline-attached-meta">
                    <strong>{sk?.name ?? `Skill ${ref.skill_id.slice(0, 8)}`}</strong>
                    {sk?.description && <small>{sk.description}</small>}
                  </div>
                  <div className="agent-inline-attached-controls">
                    <select
                      aria-label={tr(`Modalità skill ${sk?.name ?? ref.skill_id}`, `Skill mode ${sk?.name ?? ref.skill_id}`)}
                      disabled={disabled}
                      value={ref.mode}
                      onChange={e =>
                        setSkillMode(
                          ref.skill_id,
                          e.target.value === 'always_on' ? 'always_on' : 'on_demand',
                        )
                      }
                    >
                      <option value="on_demand">on_demand (load_skill)</option>
                      <option value="always_on">{tr('always_on (nel prompt)', 'always_on (in prompt)')}</option>
                    </select>
                    <button
                      type="button"
                      className="text-button"
                      aria-label={tr(`Rimuovi skill ${sk?.name ?? ref.skill_id}`, `Remove skill ${sk?.name ?? ref.skill_id}`)}
                      disabled={disabled}
                      onClick={() => toggleSkill(ref.skill_id)}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Inline Built-in, HTTP & Python tools */}
      <section className="agent-inline-section" aria-label={tr("Strumenti inline dell'agente", 'Agent inline tools')}>
        <div className="agent-inline-header">
          <div className="agent-inline-title">
            <Code2 size={14} />
            <h3>{tr('Strumenti built-in, HTTP e Python', 'Built-in, HTTP & Python tools')}</h3>
          </div>
          <button
            type="button"
            className="text-button"
            aria-label={tr('Crea nuovo strumento Python o HTTP', 'Create new Python or HTTP tool')}
            disabled={disabled}
            onClick={() => setModalKind('python')}
          >
            <Plus size={13} />
            {tr('Crea nuovo', 'Create new')}
          </button>
        </div>
        <p className="agent-inline-hint">
          {tr(
            'Seleziona tool integrati, endpoint HTTP o script Python isolati (python -I). Si uniscono ai nodi esterni collegati alle porte dell’agente.',
            'Select built-in tools, HTTP endpoints, or isolated Python scripts (python -I). Combined with external tool nodes wired to this agent.',
          )}
        </p>
        <SearchablePicker
          compact
          multi
          ariaLabel={tr('Strumenti built-in, HTTP e Python', 'Built-in, HTTP & Python tools')}
          searchPlaceholder={tr('Cerca search, calculator, Python o HTTP…', 'Search search, calculator, Python or HTTP…')}
          categoryOrder={['builtin', 'python', 'endpoint']}
          items={toolPickerItems}
          selectedIds={selectedToolPickerIds}
          disabled={disabled}
          onSelect={toggleInlineTool}
        />
      </section>

      {/* Inline MCP Connections */}
      <section className="agent-inline-section" aria-label={tr("Server MCP inline dell'agente", 'Agent inline MCP servers')}>
        <div className="agent-inline-header">
          <div className="agent-inline-title">
            <Plug size={14} />
            <h3>{tr('Server MCP (HTTP / stdio)', 'MCP servers (HTTP / stdio)')}</h3>
          </div>
          <button
            type="button"
            className="text-button"
            aria-label={tr('Crea nuova connessione MCP', 'Create new MCP connection')}
            disabled={disabled}
            onClick={() => setModalKind('mcp')}
          >
            <Plus size={13} />
            {tr('Crea nuovo', 'Create new')}
          </button>
        </div>
        <p className="agent-inline-hint">
          {tr(
            'Collega uno o più server MCP HTTP o stdio locale con filtro tool e controllo scritture.',
            'Connect one or more HTTP or local stdio MCP servers with tool filtering and write controls.',
          )}
        </p>
        <SearchablePicker
          compact
          multi
          showCategories={false}
          ariaLabel={tr("Server MCP dell'agente", 'Agent MCP servers')}
          searchPlaceholder={tr('Cerca connessione MCP…', 'Search MCP connection…')}
          emptyText={
            catalogs?.loading
              ? tr('Caricamento connessioni MCP…', 'Loading MCP connections…')
              : tr('Nessuna connessione MCP configurata. Usa "+ Crea nuovo".', 'No MCP connections configured. Use "+ Create new".')
          }
          items={mcpPickerItems}
          selectedIds={inlineMcp.map(c => c.connection_id)}
          disabled={disabled}
          onSelect={toggleMcpConnection}
        />
        {inlineMcp.length > 0 && (
          <div className="agent-inline-attached-list">
            {inlineMcp.map(ref => {
              const meta = mcpCatalogMap.get(ref.connection_id);
              const discovered = inspectedMcpTools[ref.connection_id];
              const isInspecting = inspectingId === ref.connection_id;
              const err = inspectError[ref.connection_id];
              return (
                <div className="agent-inline-mcp-card" key={ref.connection_id}>
                  <div className="agent-inline-attached-meta">
                    <strong>
                      {meta?.name ?? `MCP ${ref.connection_id.slice(0, 8)}`}{' '}
                      <span className="tag">{meta?.transport === 'stdio' ? 'stdio' : 'HTTP'}</span>
                    </strong>
                    <div className="agent-inline-mcp-actions">
                      <button
                        type="button"
                        className="text-button"
                        disabled={disabled || isInspecting}
                        onClick={() => inspectMcpConnection(ref.connection_id)}
                      >
                        {isInspecting ? (
                          <LoaderCircle size={12} className="spin" />
                        ) : (
                          <RefreshCw size={12} />
                        )}
                        {tr('Ispeziona tool', 'Inspect tools')}
                      </button>
                      <button
                        type="button"
                        className="text-button"
                        aria-label={tr(`Rimuovi MCP ${meta?.name ?? ref.connection_id}`, `Remove MCP ${meta?.name ?? ref.connection_id}`)}
                        disabled={disabled}
                        onClick={() => toggleMcpConnection(ref.connection_id)}
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  </div>
                  <div className="agent-inline-mcp-controls">
                    <label>
                      {tr('Selezione tool MCP', 'MCP tool selection')}
                      <select
                        aria-label={tr(`Selezione tool MCP ${meta?.name ?? ref.connection_id}`, `MCP tool selection ${meta?.name ?? ref.connection_id}`)}
                        disabled={disabled}
                        value={ref.tools_selection}
                        onChange={e =>
                          patchMcpConnection(ref.connection_id, {
                            tools_selection: e.target.value === 'subset' ? 'subset' : 'all',
                          })
                        }
                      >
                        <option value="all">{tr('Tutti i tool consentiti', 'All tools allowed')}</option>
                        <option value="subset">{tr('Solo subset selezionato', 'Selected subset only')}</option>
                      </select>
                    </label>
                    <label className="studio-checkbox">
                      <input
                        type="checkbox"
                        aria-label={tr(`Consenti scritture MCP ${meta?.name ?? ref.connection_id}`, `Allow MCP writes ${meta?.name ?? ref.connection_id}`)}
                        disabled={disabled}
                        checked={ref.allow_writes}
                        onChange={e =>
                          patchMcpConnection(ref.connection_id, { allow_writes: e.target.checked })
                        }
                      />
                      {tr('Consenti tool con scritture', 'Allow write tools')} (<code>allow_writes</code>)
                    </label>
                  </div>
                  {ref.tools_selection === 'all' && discovered && discovered.length > 0 && (
                    <div className="agent-inline-mcp-discovered" aria-label={tr('Tool MCP rilevati', 'Discovered MCP tools')}>
                      <small>{tr(`${discovered.length} tool disponibili:`, `${discovered.length} tools available:`)}</small>
                      <div className="agent-var-chips">
                        {discovered.map(tool => (
                          <span key={tool.name} className="tag" title={tool.description || tool.name}>
                            {tool.name}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                  {ref.tools_selection === 'subset' && (
                    <div className="agent-inline-mcp-subset">
                      {discovered && discovered.length > 0 && (
                        <div className="agent-inline-mcp-discovered">
                          {discovered.map(tool => {
                            const checked = ref.allowed_tools.includes(tool.name);
                            const readOnly = tool.annotations?.readOnlyHint === true;
                            return (
                              <label key={tool.name} className="studio-checkbox">
                                <input
                                  type="checkbox"
                                  disabled={disabled}
                                  checked={checked}
                                  onChange={e =>
                                    patchMcpConnection(ref.connection_id, {
                                      allowed_tools: e.target.checked
                                        ? [...ref.allowed_tools, tool.name]
                                        : ref.allowed_tools.filter(t => t !== tool.name),
                                    })
                                  }
                                />
                                <span>
                                  {tool.name} {!readOnly && <small>({tr('scrittura', 'write')})</small>}
                                </span>
                              </label>
                            );
                          })}
                        </div>
                      )}
                      <StringListInput
                        label={tr('Nomi tool MCP consentiti', 'Allowed MCP tool names')}
                        value={ref.allowed_tools}
                        placeholder={tr('es. search_docs, read_issue', 'e.g. search_docs, read_issue')}
                        disabled={disabled}
                        onChange={nextAllowed =>
                          patchMcpConnection(ref.connection_id, { allowed_tools: nextAllowed })
                        }
                      />
                    </div>
                  )}
                  {err && (
                    <p className="studio-field-error" role="alert">
                      {err}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Effective merged tools live summary */}
      <section className="agent-inline-summary" aria-label={tr('Strumenti effettivi attivi', 'Effective active tools')}>
        <div className="agent-inline-header">
          <div className="agent-inline-title">
            <ShieldCheck size={14} />
            <h3>{tr('Strumenti effettivi attivi', 'Effective active tools')}</h3>
          </div>
          <span className="tag">{effectiveSummary.items.length}</span>
        </div>
        <p className="agent-inline-hint">
          {tr(
            'Riepilogo deduplicato tra configurazione inline e nodi esterni collegati (tools, mcp_tools, tools_merge).',
            'Deduplicated summary combining inline configuration and connected external nodes (tools, mcp_tools, tools_merge).',
          )}
        </p>
        {effectiveSummary.items.length === 0 ? (
          <p className="searchable-picker-empty">
            {tr(
              'Nessuno strumento attivo. Seleziona strumenti inline o collega un nodo Strumenti / Server MCP.',
              'No active tools. Select inline tools or connect a Tools / MCP Server node.',
            )}
          </p>
        ) : (
          <ul className="agent-effective-list">
            {effectiveSummary.items.map(item => (
              <li key={item.key} className="agent-effective-item">
                <div>
                  <Wrench size={12} aria-hidden="true" />
                  <strong>{item.name}</strong>
                  {item.detail && <small>{item.detail}</small>}
                </div>
                <span className={`tag ${item.source === 'merged' ? 'accent' : ''}`}>
                  {sourceLabels[item.source]}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="agent-section-card" aria-label={tr('Limiti di esecuzione', 'Execution limits')}>
        <div className="agent-section-header">
          <SlidersHorizontal size={14} />
          <h3>{tr('Limiti di esecuzione', 'Execution limits')}</h3>
        </div>
        <div className="agent-number-grid">
          {number('max_steps', kind === 'agent_loop' ? tr('Passi agente per iterazione', 'Agent steps per iteration') : tr('Passi massimi agente', 'Agent max steps'), 1, 8)}
          {number(
            'max_tool_calls',
            kind === 'agent_loop' ? tr('Chiamate strumenti per iterazione', 'Tool calls per iteration') : tr('Chiamate strumenti massime', 'Max tool calls'),
            0,
            16,
          )}
          {number('max_output_tokens', tr('Token risposta agente', 'Agent response tokens'), 128, 2048)}
          {number('context_tokens', tr('Budget contesto agente', 'Agent context budget'), 128, 8000)}
        </div>
      </section>

      <details className="agent-collapsible-card" open={kind === 'self_rag'}>
        <summary>
          <span className="agent-inline-title">
            <Search size={14} />
            <span>{tr('Retrieval e citazioni', 'Retrieval & citations')}</span>
          </span>
        </summary>
        <div className="agent-collapsible-body">
          <label>
            {tr('Metodo di retrieval agente', 'Agent retrieval mode')}
            <select
              aria-label={tr('Metodo di retrieval agente', 'Agent retrieval mode')}
              disabled={disabled}
              value={String(value.retrieval_mode ?? 'bm25')}
              onChange={e => onChange('retrieval_mode', e.target.value)}
            >
              <option value="bm25">{tr('Lessicale BM25', 'BM25 lexical')}</option>
              <option value="dense">{tr('Semantica densa', 'Dense semantic')}</option>
              <option value="hybrid">{tr('Ibrida RRF', 'Hybrid RRF')}</option>
            </select>
          </label>
          <div className="agent-number-grid">
            {number('top_k', tr('Top-k agente', 'Agent top-k'), 1, 50)}
            {number('candidate_k', tr('Candidati per ricerca agente', 'Agent search candidates'), 1, 200)}
            {number('rrf_k', tr('Costante RRF agente', 'Agent RRF constant'), 1, 1000)}
            {optionalNumber('min_score', tr('Score minimo agente', 'Agent min score'), -1, 0.01)}
          </div>
          <small>
            {tr(
              'Usato da Self-RAG, dal tool search di ReAct/Loop e dalla nuova ricerca dell’agente revisore.',
              'Used by Self-RAG, ReAct/Loop search tool, and reviewer follow-up retrieval.',
            )}
          </small>
          <label className="studio-checkbox">
            <input
              type="checkbox"
              disabled={disabled || kind === 'self_rag'}
              checked={value.require_sources === true || kind === 'self_rag'}
              onChange={e => onChange('require_sources', e.target.checked)}
            />
            {tr('Richiedi citazioni del corpus', 'Require corpus citations')}
          </label>
          {kind !== 'self_rag' && (
            <label>
              {tr('Citazioni per i calcoli', 'Calculation citations')}
              <select
                aria-label={tr('Citazioni per i calcoli', 'Calculation citations')}
                disabled={disabled}
                value={String(value.citation_policy ?? 'corpus')}
                onChange={e => onChange('citation_policy', e.target.value)}
              >
                <option value="corpus">{tr('Richiedi le fonti come per le altre risposte', 'Require sources like other answers')}</option>
                <option value="corpus_or_calculator">{tr('Accetta il numero verificato dalla calcolatrice', 'Accept calculator-verified result')}</option>
              </select>
              <small>
                {tr(
                  'Le risposte documentali mantengono l’obbligo di citazione. L’eccezione accetta soltanto il numero effettivamente restituito dal tool.',
                  'Document answers still require citations. This exception accepts only values returned by the calculator tool.',
                )}
              </small>
            </label>
          )}
        </div>
      </details>
      <div className="architecture-note">
        <strong>
          {kind === 'self_rag'
            ? tr('Self-RAG: retrieval → bozza → critica → eventuale nuova ricerca', 'Self-RAG: retrieve → draft → critique → retry retrieval')
            : kind === 'react_agent'
              ? tr('ReAct: decisione → strumento → osservazione → decisione', 'ReAct: decide → tool → observe → decide')
              : tr('Ingressi e uscita dell’agente', 'Agent inputs and output')}
        </strong>
        <p>
          {kind === 'self_rag'
            ? tr(
                'Indice obbligatorio: recupera fonti automaticamente e verifica ogni bozza. Le porte condivise con ReAct permettono di sostituire l’architettura senza rifare i collegamenti.',
                'Index required: retrieves sources automatically and verifies each draft. Shared ports with ReAct let you swap architectures without rewiring.',
              )
            : kind === 'react_agent'
              ? tr(
                  'Indice opzionale: sceglie gli strumenti dalla lista collegata o configurata inline. Non esegue una ricerca automatica né una critica obbligatoria della risposta.',
                  'Index optional: picks tools from connected or inline list. Does not auto-retrieve or enforce a draft critique step.',
                )
              : tr(
                  'La porta precedente riceve una risposta da un altro agente. Puoi configurare skill, tool e MCP direttamente qui o tramite nodi collegati.',
                  'The previous port receives an answer from another agent. Configure skills, tools, and MCP directly here or via connected nodes.',
                )}
        </p>
      </div>
      <details className="agent-collapsible-card agent-memory-settings">
        <summary>{tr('Memoria dell’agente', 'Agent memory')}</summary>
        <p>
          {tr(
            'Usa la memoria della chat attiva. Senza una chat selezionata non vengono inclusi turni precedenti. La memoria dà contesto conversazionale e non sostituisce le fonti citabili.',
            'Uses the active chat memory. Without a selected chat, no previous turns are included. Memory provides conversational context and does not replace citable sources.',
          )}
        </p>
        <label className="studio-checkbox">
          <input
            type="checkbox"
            aria-label={tr('Memoria propria dell’agente', 'Agent custom memory')}
            disabled={disabled}
            checked={value.memory != null}
            onChange={e => onChange('memory', e.target.checked ? {} : null)}
          />
          {tr('Impostazioni memoria proprie del nodo', 'Node-specific memory settings')}
        </label>
        {value.memory != null && (
          <MemoryFields
            value={value.memory as Record<string, unknown>}
            onChange={(key, v) =>
              onChange('memory', { ...(value.memory as Record<string, unknown>), [key]: v })
            }
            disabled={disabled}
            model={model}
          />
        )}
      </details>

      {allowLocalExecution === false && (
        <small role="note">
          {tr(
            'Nota: gli script Python e i server MCP stdio richiedono RAG_ALLOW_LOCAL_EXECUTION=1.',
            'Note: Python scripts and stdio MCP servers require RAG_ALLOW_LOCAL_EXECUTION=1.',
          )}
        </small>
      )}
      <InlineResourceModal
        kind={modalKind}
        onClose={() => setModalKind(null)}
        onCreated={handleCreatedResource}
      />
    </>
  );
}

export function ToolFields({
  kind,
  value,
  onChange,
  disabled,
  onRegistryChange,
  allowLocalExecution,
}: {
  kind: string;
  value: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  disabled: boolean;
  onRegistryChange?: () => void;
  allowLocalExecution?: boolean;
}) {
  const { locale, tr } = useUIPreferences();
  if (kind === 'mcp_tools') {
    return (
      <MCPConnections
        value={value}
        onChange={onChange}
        disabled={disabled}
        onRegistryChange={onRegistryChange}
        allowLocalExecution={allowLocalExecution}
      />
    );
  }
  if (kind !== 'tools') {
    return <small>{tr('Collega i due gruppi alle porte A e B. L’uscita contiene gli strumenti di entrambi.', 'Connect the two groups to ports A and B. The output merges tools from both.')}</small>;
  }
  return (
    <>
      <h3 className="tool-section-heading">{tr('Strumenti integrati', 'Built-in tools')}</h3>
      {[
        ['search', tr('Ricerca nell’indice', 'Index search')],
        ['read_document', tr('Lettura documenti', 'Read document')],
        ['calculator', tr('Calcolatrice', 'Calculator')],
      ].map(([key, title]) => (
        <label key={key} className="studio-checkbox">
          <input
            type="checkbox"
            aria-label={title}
            disabled={disabled}
            checked={((value.enabled ?? []) as string[]).includes(key)}
            onChange={e => {
              const enabled = (value.enabled ?? []) as string[];
              onChange('enabled', e.target.checked ? [...enabled, key] : enabled.filter(k => k !== key));
            }}
          />
          {title}
        </label>
      ))}
      <small>
        {tr(
          'Ricerca e lettura usano l’indice collegato all’agente. La calcolatrice esegue solo operazioni aritmetiche.',
          'Search and read_document use the index connected to the agent. Calculator performs arithmetic only.',
        )}
      </small>
      <EndpointTools
        selected={(value.custom_tools ?? []) as string[]}
        onChange={ids => onChange('custom_tools', ids)}
        onRegistryChange={onRegistryChange}
        disabled={disabled}
      />
    </>
  );
}
