import { useMemo, useState } from 'react';
import { BookOpen, Code2, LoaderCircle, Plug, Plus, RefreshCw, ShieldCheck, Trash2, Wrench } from 'lucide-react';
import { api } from './api';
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

const BUILTIN_TOOL_META: Array<{ id: BuiltinToolName; label: string; description: string }> = [
  {
    id: 'search',
    label: 'search · Ricerca nell’indice',
    description: 'Cerca passaggi nell’indice collegato con il metodo configurato.',
  },
  {
    id: 'read_document',
    label: 'read_document · Lettura documenti',
    description: 'Legge il testo di un documento presente nell’indice collegato.',
  },
  {
    id: 'calculator',
    label: 'calculator · Calcolatrice',
    description: 'Valuta espressioni aritmetiche semplici in modo deterministico.',
  },
];

const SOURCE_LABELS: Record<'inline' | 'external' | 'merged' | 'skill', string> = {
  inline: 'inline',
  external: 'nodo collegato',
  merged: 'unito (deduplicato)',
  skill: 'skill on-demand',
};

export const agentKinds = ['agent', 'react_agent', 'self_rag', 'reflection_agent', 'agent_loop'];

export function AgentFields({
  kind,
  value,
  onChange,
  disabled,
  model,
  catalogs,
  connectedExternalTools = [],
  onRefreshCatalogs,
  onRegistryChange,
}: {
  kind: string;
  value: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  disabled: boolean;
  model: string;
  catalogs?: AgentResourceCatalogs;
  connectedExternalTools?: ExternalToolNodeSummary[];
  onRefreshCatalogs?: () => void;
  onRegistryChange?: () => void;
}) {
  const { tr } = useUIPreferences();
  const [modalKind, setModalKind] = useState<InlineResourceKind | null>(null);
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
    () => computeEffectiveAgentTools(value, connectedExternalTools, catalogs),
    [value, connectedExternalTools, catalogs],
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
    const builtins: PickerItem[] = BUILTIN_TOOL_META.map(b => ({
      id: `builtin:${b.id}`,
      label: b.label,
      description: b.description,
      category: 'builtin',
      categoryLabel: 'Integrati',
      badge: 'built-in',
    }));
    const endpoints: PickerItem[] = (catalogs?.endpoints ?? []).map(ep => ({
      id: `endpoint:${ep.id}`,
      label: ep.name,
      description: ep.description,
      meta: ep.url,
      category: 'endpoint',
      categoryLabel: 'Endpoint HTTP',
      badge: 'HTTP',
    }));
    const pythonItems: PickerItem[] = (catalogs?.pythonTools ?? []).map(py => ({
      id: `python:${py.id}`,
      label: py.name,
      description: py.description,
      category: 'python',
      categoryLabel: 'Script Python',
      badge: 'Python -I',
      badgeTone: 'green',
    }));
    return [...builtins, ...endpoints, ...pythonItems];
  }, [catalogs?.endpoints, catalogs?.pythonTools]);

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
            ? conn.command || 'Comando stdio locale'
            : conn.url || 'Server MCP HTTP',
        category: conn.transport === 'stdio' ? 'stdio' : 'http',
        categoryLabel: conn.transport === 'stdio' ? 'stdio' : 'HTTP',
        badge: conn.transport === 'stdio' ? 'stdio' : 'HTTP',
        badgeTone: conn.transport === 'stdio' ? 'orange' : 'default',
      })),
    [catalogs?.mcpConnections],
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
        [connectionId]: err instanceof Error ? err.message : 'Ispezione MCP non riuscita',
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
        onChange={e => onChange(key, Number(e.target.value))}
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
        placeholder="Nessun limite"
        disabled={disabled}
        onChange={e => onChange(key, e.target.value === '' ? null : Number(e.target.value))}
      />
    </label>
  );

  return (
    <>
      <label>
        Prompt dell’agente
        <textarea
          aria-label="Prompt dell’agente"
          rows={7}
          maxLength={12000}
          disabled={disabled}
          value={String(value.prompt ?? '')}
          onChange={e => onChange('prompt', e.target.value)}
        />
      </label>

      <fieldset className="agent-choices">
        <legend>{tr('Campi strutturati in uscita', 'Structured output fields')}</legend>
        <small>{tr('L’agente produce anche questi valori tipizzati. Collega l’uscita Data per passarli insieme a un altro nodo.', 'The agent also returns these typed values. Connect the Data output to pass them together to another node.')}</small>
        {((value.output_fields ?? []) as Array<{ name: string; type: string }>).map((field, index, fields) => (
          <div className="agent-output-field" key={`${index}:${field.name}`}>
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
            <button type="button" className="secondary-button" disabled={disabled} aria-label={tr(`Rimuovi campo ${index + 1}`, `Remove field ${index + 1}`)} onClick={() => onChange('output_fields', fields.filter((_, current) => current !== index))}><Trash2 size={14}/></button>
          </div>
        ))}
        <button type="button" className="secondary-button" disabled={disabled || ((value.output_fields ?? []) as unknown[]).length >= 16} onClick={() => {
          const fields = (value.output_fields ?? []) as Array<{ name: string; type: string }>;
          let name = `field_${fields.length + 1}`; let suffix = fields.length + 1;
          while (fields.some(field => field.name === name)) name = `field_${++suffix}`;
          onChange('output_fields', [...fields, { name, type: 'String' }]);
        }}><Plus size={14}/>{tr('Aggiungi campo', 'Add field')}</button>
      </fieldset>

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

      <ProviderOverrideField
        providerId={value.provider_id as string | null | undefined}
        modelValue={value.model as string | null | undefined}
        onProviderChange={v => onChange('provider_id', v)}
        onModelChange={v => onChange('model', v)}
        disabled={disabled}
        capability="chat"
        label="Profilo AI dell’agente"
      />

      <label>
        Modello dell’agente
        <input
          aria-label="Modello dell’agente"
          placeholder={model}
          disabled={disabled}
          value={String(value.model ?? '')}
          onChange={e => onChange('model', e.target.value || null)}
        />
      </label>
      <small>
        Se colleghi la porta modello a un Router facile / difficile, viene usato il modello scelto dal
        router.
      </small>

      {kind === 'agent_loop' && (
        <div className="loop-settings">
          <h3>Ciclo di lavoro e verifica</h3>
          <div className="loop-diagram">
            <span>Agente + strumenti</span>
            <span>→ Revisore</span>
            <span>↻ Feedback oppure uscita</span>
          </div>
          {number('max_iterations', 'Iterazioni massime del loop', 1, 8)}
          <label>
            Prompt del revisore
            <textarea
              aria-label="Prompt del revisore"
              rows={4}
              disabled={disabled}
              value={String(value.review_prompt ?? '')}
              onChange={e => onChange('review_prompt', e.target.value)}
            />
          </label>
          <label>
            Modello del revisore
            <input
              aria-label="Modello del revisore"
              placeholder="Come l’agente"
              disabled={disabled}
              value={String(value.reviewer_model ?? '')}
              onChange={e => onChange('reviewer_model', e.target.value || null)}
            />
          </label>
          <label>
            Al limite di iterazioni
            <select
              aria-label="Al limite del loop"
              disabled={disabled}
              value={String(value.on_limit ?? 'abstain')}
              onChange={e => onChange('on_limit', e.target.value)}
            >
              <option value="abstain">Astieniti se il revisore non approva</option>
              <option value="last_answer">Restituisci l’ultima risposta, segnalando il limite</option>
            </select>
          </label>
          <small>
            Ogni iterazione riceve risposta, evidenze e feedback del ciclo precedente. Il revisore può
            interrompere il loop prima del limite. Tutti i cicli e i tool compaiono nella trace.
          </small>
        </div>
      )}

      {/* Inline Skill configuration */}
      <section className="agent-inline-section" aria-label="Skill inline dell'agente">
        <div className="agent-inline-header">
          <div className="agent-inline-title">
            <BookOpen size={14} />
            <h3>Skill</h3>
          </div>
          <button
            type="button"
            className="text-button"
            aria-label="Crea nuova Skill"
            disabled={disabled}
            onClick={() => setModalKind('skill')}
          >
            <Plus size={13} />
            Crea nuovo
          </button>
        </div>
        <p className="agent-inline-hint">
          <code>on_demand</code> espone solo indice + tool <code>load_skill(name)</code>;{' '}
          <code>always_on</code> inietta le istruzioni nel prompt di sistema.
        </p>
        <SearchablePicker
          compact
          multi
          showCategories={false}
          ariaLabel="Skill dell'agente"
          searchPlaceholder="Cerca skill per nome o descrizione…"
          emptyText={
            catalogs?.loading
              ? 'Caricamento skill…'
              : 'Nessuna skill in libreria. Usa "+ Crea nuovo" per aggiungerne una.'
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
                      aria-label={`Modalità skill ${sk?.name ?? ref.skill_id}`}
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
                      <option value="always_on">always_on (nel prompt)</option>
                    </select>
                    <button
                      type="button"
                      className="text-button"
                      aria-label={`Rimuovi skill ${sk?.name ?? ref.skill_id}`}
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
      <section className="agent-inline-section" aria-label="Strumenti inline dell'agente">
        <div className="agent-inline-header">
          <div className="agent-inline-title">
            <Code2 size={14} />
            <h3>Strumenti built-in, HTTP e Python</h3>
          </div>
          <button
            type="button"
            className="text-button"
            aria-label="Crea nuovo strumento Python o HTTP"
            disabled={disabled}
            onClick={() => setModalKind('python')}
          >
            <Plus size={13} />
            Crea nuovo
          </button>
        </div>
        <p className="agent-inline-hint">
          Seleziona tool integrati, endpoint HTTP o script Python isolati (<code>python -I</code>). Si
          uniscono ai nodi esterni collegati alle porte dell’agente.
        </p>
        <SearchablePicker
          compact
          multi
          ariaLabel="Strumenti built-in, HTTP e Python"
          searchPlaceholder="Cerca search, calculator, Python o HTTP…"
          categoryOrder={['builtin', 'python', 'endpoint']}
          items={toolPickerItems}
          selectedIds={selectedToolPickerIds}
          disabled={disabled}
          onSelect={toggleInlineTool}
        />
      </section>

      {/* Inline MCP Connections */}
      <section className="agent-inline-section" aria-label="Server MCP inline dell'agente">
        <div className="agent-inline-header">
          <div className="agent-inline-title">
            <Plug size={14} />
            <h3>Server MCP (HTTP / stdio)</h3>
          </div>
          <button
            type="button"
            className="text-button"
            aria-label="Crea nuova connessione MCP"
            disabled={disabled}
            onClick={() => setModalKind('mcp')}
          >
            <Plus size={13} />
            Crea nuovo
          </button>
        </div>
        <p className="agent-inline-hint">
          Collega uno o più server MCP HTTP o stdio locale con filtro tool e controllo scritture.
        </p>
        <SearchablePicker
          compact
          multi
          showCategories={false}
          ariaLabel="Server MCP dell'agente"
          searchPlaceholder="Cerca connessione MCP…"
          emptyText={
            catalogs?.loading
              ? 'Caricamento connessioni MCP…'
              : 'Nessuna connessione MCP configurata. Usa "+ Crea nuovo".'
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
                        Ispeziona tool
                      </button>
                      <button
                        type="button"
                        className="text-button"
                        aria-label={`Rimuovi MCP ${meta?.name ?? ref.connection_id}`}
                        disabled={disabled}
                        onClick={() => toggleMcpConnection(ref.connection_id)}
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  </div>
                  <div className="agent-inline-mcp-controls">
                    <label>
                      Selezione tool MCP
                      <select
                        aria-label={`Selezione tool MCP ${meta?.name ?? ref.connection_id}`}
                        disabled={disabled}
                        value={ref.tools_selection}
                        onChange={e =>
                          patchMcpConnection(ref.connection_id, {
                            tools_selection: e.target.value === 'subset' ? 'subset' : 'all',
                          })
                        }
                      >
                        <option value="all">Tutti i tool consentiti</option>
                        <option value="subset">Solo subset selezionato</option>
                      </select>
                    </label>
                    <label className="studio-checkbox">
                      <input
                        type="checkbox"
                        aria-label={`Consenti scritture MCP ${meta?.name ?? ref.connection_id}`}
                        disabled={disabled}
                        checked={ref.allow_writes}
                        onChange={e =>
                          patchMcpConnection(ref.connection_id, { allow_writes: e.target.checked })
                        }
                      />
                      Consenti tool con scritture (<code>allow_writes</code>)
                    </label>
                  </div>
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
                                  {tool.name} {!readOnly && <small>(scrittura)</small>}
                                </span>
                              </label>
                            );
                          })}
                        </div>
                      )}
                      <StringListInput
                        label="Nomi tool MCP consentiti"
                        value={ref.allowed_tools}
                        placeholder="es. search_docs, read_issue"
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
      <section className="agent-inline-summary" aria-label="Strumenti effettivi attivi">
        <div className="agent-inline-header">
          <div className="agent-inline-title">
            <ShieldCheck size={14} />
            <h3>Strumenti effettivi attivi</h3>
          </div>
          <span className="tag">{effectiveSummary.items.length}</span>
        </div>
        <p className="agent-inline-hint">
          Riepilogo deduplicato tra configurazione inline e nodi esterni collegati (
          <code>tools</code>, <code>mcp_tools</code>, <code>tools_merge</code>).
        </p>
        {effectiveSummary.items.length === 0 ? (
          <p className="searchable-picker-empty">
            Nessuno strumento attivo. Seleziona strumenti inline o collega un nodo Strumenti / Server MCP.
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
                  {SOURCE_LABELS[item.source]}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {number('max_steps', kind === 'agent_loop' ? 'Passi agente per iterazione' : 'Passi massimi agente', 1, 8)}
      {number(
        'max_tool_calls',
        kind === 'agent_loop' ? 'Chiamate strumenti per iterazione' : 'Chiamate strumenti massime',
        0,
        16,
      )}
      {number('max_output_tokens', 'Token risposta agente', 128, 2048)}
      {number('context_tokens', 'Budget contesto agente', 128, 8000)}
      {number('top_k', 'Top-k agente', 1, 50)}
      <label>
        Metodo di retrieval agente
        <select
          aria-label="Metodo di retrieval agente"
          disabled={disabled}
          value={String(value.retrieval_mode ?? 'bm25')}
          onChange={e => onChange('retrieval_mode', e.target.value)}
        >
          <option value="bm25">Lessicale BM25</option>
          <option value="dense">Semantica densa</option>
          <option value="hybrid">Ibrida RRF</option>
        </select>
      </label>
      {number('candidate_k', 'Candidati per ricerca agente', 1, 200)}
      {number('rrf_k', 'Costante RRF agente', 1, 1000)}
      {optionalNumber('min_score', 'Score minimo agente', -1, 0.01)}
      <small>
        Usato da Self-RAG, dal tool search di ReAct/Loop e dalla nuova ricerca dell’agente revisore.
      </small>
      <label className="studio-checkbox">
        <input
          type="checkbox"
          disabled={disabled || kind === 'self_rag'}
          checked={value.require_sources === true || kind === 'self_rag'}
          onChange={e => onChange('require_sources', e.target.checked)}
        />
        Richiedi citazioni del corpus
      </label>
      {kind !== 'self_rag' && (
        <label>
          Citazioni per i calcoli
          <select
            aria-label="Citazioni per i calcoli"
            disabled={disabled}
            value={String(value.citation_policy ?? 'corpus')}
            onChange={e => onChange('citation_policy', e.target.value)}
          >
            <option value="corpus">Richiedi le fonti come per le altre risposte</option>
            <option value="corpus_or_calculator">Accetta il numero verificato dalla calcolatrice</option>
          </select>
          <small>
            Le risposte documentali mantengono l’obbligo di citazione. L’eccezione accetta soltanto il
            numero effettivamente restituito dal tool.
          </small>
        </label>
      )}
      <div className="architecture-note">
        <strong>
          {kind === 'self_rag'
            ? 'Self-RAG: retrieval → bozza → critica → eventuale nuova ricerca'
            : kind === 'react_agent'
              ? 'ReAct: decisione → strumento → osservazione → decisione'
              : 'Ingressi e uscita dell’agente'}
        </strong>
        <p>
          {kind === 'self_rag'
            ? 'Indice obbligatorio: recupera fonti automaticamente e verifica ogni bozza. Le porte condivise con ReAct permettono di sostituire l’architettura senza rifare i collegamenti.'
            : kind === 'react_agent'
              ? 'Indice opzionale: sceglie gli strumenti dalla lista collegata o configurata inline. Non esegue una ricerca automatica né una critica obbligatoria della risposta.'
              : 'La porta precedente riceve una risposta da un altro agente. Puoi configurare skill, tool e MCP direttamente qui o tramite nodi collegati.'}
        </p>
      </div>
      <details className="agent-memory-settings">
        <summary>Memoria dell’agente</summary>
        <p>
          Usa la memoria della chat attiva. Senza una chat selezionata non vengono inclusi turni
          precedenti. La memoria dà contesto conversazionale e non sostituisce le fonti citabili.
        </p>
        <label className="studio-checkbox">
          <input
            type="checkbox"
            aria-label="Memoria propria dell’agente"
            disabled={disabled}
            checked={value.memory != null}
            onChange={e => onChange('memory', e.target.checked ? {} : null)}
          />
          Impostazioni memoria proprie del nodo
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
    return <small>Collega i due gruppi alle porte A e B. L’uscita contiene gli strumenti di entrambi.</small>;
  }
  return (
    <>
      <h3 className="tool-section-heading">Strumenti integrati</h3>
      {[
        ['search', 'Ricerca nell’indice'],
        ['read_document', 'Lettura documenti'],
        ['calculator', 'Calcolatrice'],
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
        Ricerca e lettura usano l’indice collegato all’agente. La calcolatrice esegue solo operazioni
        aritmetiche.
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
