import { memo, useEffect } from 'react';
import { Handle, Position, useUpdateNodeInternals, type Node, type NodeProps } from '@xyflow/react';
import {
  BrainCircuit,
  Check,
  Code2,
  Circle,
  Database,
  FileStack,
  GitBranch,
  Globe,
  Layers3,
  MessageSquare,
  Network,
  RefreshCw,
  ScanLine,
  Search,
  Settings,
  Sparkles,
  WandSparkles,
  Wrench,
  X,
} from 'lucide-react';
import { FlowIcon, getStateLabel } from './GraphFlow';
import { compatiblePortTypes, type NodeDefinition } from './graphTypes';
import { summarizeAgentBadges, type AgentConfigBadge } from './toolHelpers';
import { useUIPreferences } from './uiPreferences';

export type ConnectingPortInfo = {
  nodeId: string;
  handleId: string;
  handleType: 'source' | 'target';
  portType: string;
};

export type StudioNodeData = {
  kind: string;
  definition: NodeDefinition;
  parameters: Record<string, unknown>;
  libraryDefinitionId?: string;
  libraryRevisionId?: string;
  librarySourceRevisionId?: string;
  reverse?: boolean;
  status?: string;
  order?: number;
  reason?: string;
  duration?: number;
  step?: number;
  iteration?: number;
  maxIterations?: number;
  activeTool?: string;
  operation?: string;
  route?: string;
  hasError?: boolean;
  disabled?: boolean;
  connectingPort?: ConnectingPortInfo | null;
  indexSummary?: {
    id: string;
    name?: string;
    documents: number;
    chunks: number;
    strategy: string;
    chunkTokens: number;
    pinned?: boolean;
    mismatch?: boolean;
  };
  configBadges?: AgentConfigBadge[];
  onSettings?: (id: string) => void;
};

export type StudioFlowNode = Node<StudioNodeData, 'studio'>;

const icons = {
  decision: BrainCircuit,
  complexity_router: GitBranch,
  agent_loop: BrainCircuit,
  agent: BrainCircuit,
  react_agent: BrainCircuit,
  self_rag: Search,
  reflection_agent: WandSparkles,
  router: GitBranch,
  tools: Wrench,
  mcp_tools: Wrench,
  tools_merge: GitBranch,
  evidence_merge: Layers3,
  answer_merge: MessageSquare,
  query: MessageSquare,
  rewrite: WandSparkles,
  index_ref: Database,
  multi_query: GitBranch,
  hyde: Sparkles,
  retrieve: Search,
  graph_retrieve: Network,
  graph_agent: BrainCircuit,
  rerank: ScanLine,
  mmr: Layers3,
  context: FileStack,
  generate: MessageSquare,
  python: Code2,
  http: Globe,
  condition: GitBranch,
  repeat: RefreshCw,
};

export const portColors: Record<string, string> = {
  GraphSearchPlan: '#dd761b',
  Query: '#7047eb',
  IndexRef: '#009cba',
  'Evidence[]': '#dd761b',
  Context: '#0d9475',
  Answer: '#0d9475',
  Data: '#0d9475',
  Boolean: '#0d9475',
  Integer: '#0d9475',
  Number: '#0d9475',
  String: '#0d9475',
  Object: '#0d9475',
  Array: '#0d9475',
  Toolset: '#e26099',
  ModelRef: '#aa3fb8',
  Decision: '#d38316',
  Control: '#9a52d4',
};

export const portLabels: Record<string, string> = {
  plan: 'piano',
  data: 'dati',
  value: 'valore',
  control: 'controllo',
  model: 'modello',
  decision: 'decisione',
  query: 'domanda',
  index: 'indice',
  evidence: 'chunk',
  context: 'contesto',
  answer: 'risposta',
  previous: 'precedente',
  tools: 'strumenti',
  mcp: 'MCP',
  route_a: 'percorso A',
  route_b: 'percorso B',
  a: 'A',
  b: 'B',
  true: 'vero',
  false: 'falso',
  state: 'stato',
};

const portLabelsEn: Record<string, string> = {
  plan: 'plan',
  data: 'data',
  value: 'value',
  control: 'control',
  model: 'model',
  decision: 'decision',
  query: 'query',
  index: 'index',
  evidence: 'evidence',
  context: 'context',
  answer: 'answer',
  previous: 'previous',
  tools: 'tools',
  mcp: 'MCP',
  route_a: 'route A',
  route_b: 'route B',
  a: 'A',
  b: 'B',
  true: 'true',
  false: 'false',
  state: 'state',
};

export function isInputPortRequired(
  kind: string,
  definition: NodeDefinition,
  parameters: Record<string, unknown>,
  portName: string,
): boolean {
  if (!definition.optional_inputs?.includes(portName)) return true;
  if (kind === 'python' || kind === 'http') {
    const bindings = parameters.bindings;
    if (bindings && typeof bindings === 'object' && !Array.isArray(bindings)) {
      return Object.values(bindings as Record<string, unknown>).some(
        entry => Boolean(entry && typeof entry === 'object' && (entry as { port?: unknown }).port === portName),
      );
    }
  }
  return false;
}

function summarizeNode(
  data: StudioNodeData,
  p: Record<string, unknown>,
  isAgent: boolean,
  tr: (itText: string, enText: string) => string,
): string {
  switch (data.kind) {
    case 'agent_loop':
      return `${p.max_iterations ?? 3} ${tr('cicli · agente ↔ revisore', 'cycles · agent ↔ reviewer')}`;
    case 'complexity_router':
      return tr('Facile / difficile · scelta modello', 'Easy / hard · model routing');
    case 'decision':
      return `${String(p.mode ?? 'jev').toUpperCase()} · ${String(p.question_type ?? 'choice')}`;
    case 'router':
      return p.mode === 'keywords'
        ? tr('Parole chiave · percorsi A / B', 'Keywords · A / B paths')
        : tr('Scelta del modello · percorsi A / B', 'Model routing · A / B paths');
    case 'tools':
      return `${((p.enabled ?? []) as string[]).length} ${tr('integrati', 'built-in')} · ${((p.custom_tools ?? []) as string[]).length} ${tr('personalizzati', 'custom')}`;
    case 'mcp_tools':
      return p.connection_id
        ? tr('Connessione MCP configurata', 'MCP connection set')
        : tr('Scegli una connessione MCP', 'Select MCP connection');
    case 'answer_merge':
      return tr('Prima risposta disponibile · A precede B', 'First available answer · A before B');
    case 'condition':
      return tr('Booleano stretto · dirama su vero o falso', 'Strict Boolean · branches true or false');
    case 'repeat':
      return `${p.max_iterations ?? 3} ${tr('iterazioni max', 'max iterations')} · ${p.limit_outcome === 'error' ? tr('errore al limite', 'error at limit') : tr('ultimo risultato al limite', 'last result at limit')}`;
    case 'tools_merge':
    case 'evidence_merge':
      return tr('Ingressi A + B', 'Inputs A + B');
    case 'rewrite':
      return tr('Domanda autonoma · memoria della chat', 'Standalone query · chat memory');
    case 'graph_agent':
      return tr('Scelta dinamica · 1 decisione Provider AI', 'Dynamic choice · 1 AI Provider call');
    case 'graph_retrieve':
      return `${String(p.search_mode ?? 'local')} · ${String(p.traversal ?? 'bfs')} · top ${p.top_k ?? 10}`;
    case 'retrieve':
      return `${String(p.mode ?? 'bm25').toUpperCase()} · top ${p.top_k ?? 20}`;
    case 'multi_query':
      return `${p.count ?? 2} ${tr('varianti', 'variants')}${p.include_original === false ? '' : tr(' + originale', ' + original')}`;
    case 'hyde':
      return `${tr('Passaggi ipotetici', 'Hypothetical passages')} · ${p.max_words ?? 120} ${tr('parole', 'words')}`;
    case 'mmr':
      return `top ${p.top_k ?? 5} · λ ${p.lambda_mult ?? 0.7}`;
    case 'rerank':
      return `top ${p.top_k ?? 5} · ${tr('Provider AI', 'AI Provider')}`;
    case 'context':
      return `${p.context_tokens ?? 2400} ${tr('token di contesto', 'context tokens')}`;
    case 'generate':
      return tr('Risposta con fonti verificabili', 'Grounded answer with citations');
    case 'python': {
      const bindingCount =
        p.bindings && typeof p.bindings === 'object' && !Array.isArray(p.bindings)
          ? Object.keys(p.bindings as Record<string, unknown>).length
          : 0;
      return bindingCount === 0
        ? tr('Script isolato · nessun ingresso', 'Isolated script · no inputs')
        : bindingCount === 1
          ? tr('1 ingresso mappato · Python', '1 bound input · Python')
          : `${bindingCount} ${tr('ingressi mappati · Python', 'bound inputs · Python')}`;
    }
    case 'http':
      return p.endpoint_id
        ? tr('Endpoint POST configurato', 'POST endpoint configured')
        : tr('Seleziona un endpoint HTTP', 'Select an HTTP endpoint');
    case 'index_ref': {
      const docCount = data.indexSummary?.documents ?? '—';
      const chunkCount = data.indexSummary?.chunks ?? '—';
      const docLabel =
        docCount === 1 ? tr('documento', 'document') : tr('documenti', 'documents');
      const chunkLabel =
        chunkCount === 1 ? 'chunk' : tr('chunk', 'chunks');
      const base = `${docCount} ${docLabel} · ${chunkCount} ${chunkLabel}`;
      return data.indexSummary?.mismatch
        ? `${base} · ⚠ ${tr('diverso dall’attivo', '≠ active index')}`
        : base;
    }
    default:
      if (isAgent) {
        return `${p.max_steps ?? 3} ${tr('passi massimi', 'max steps')} · ${p.max_tool_calls ?? 3} ${tr('strumenti', 'tools')}`;
      }
      return tr('Domanda originale', 'Original query');
  }
}

export function areStudioNodePropsEqual(
  prev: NodeProps<StudioFlowNode>,
  next: NodeProps<StudioFlowNode>,
): boolean {
  if (prev.id !== next.id || prev.selected !== next.selected) return false;
  const a = prev.data;
  const b = next.data;
  if (
    a.kind !== b.kind ||
    a.reverse !== b.reverse ||
    a.status !== b.status ||
    a.order !== b.order ||
    a.reason !== b.reason ||
    a.duration !== b.duration ||
    a.step !== b.step ||
    a.iteration !== b.iteration ||
    a.maxIterations !== b.maxIterations ||
    a.activeTool !== b.activeTool ||
    a.operation !== b.operation ||
    a.route !== b.route ||
    a.hasError !== b.hasError ||
    a.disabled !== b.disabled ||
    a.parameters !== b.parameters ||
    a.definition !== b.definition ||
    a.onSettings !== b.onSettings
  ) {
    return false;
  }
  const cpA = a.connectingPort;
  const cpB = b.connectingPort;
  if (cpA !== cpB) {
    if (
      !cpA ||
      !cpB ||
      cpA.nodeId !== cpB.nodeId ||
      cpA.handleId !== cpB.handleId ||
      cpA.handleType !== cpB.handleType ||
      cpA.portType !== cpB.portType
    ) {
      return false;
    }
  }
  const idxA = a.indexSummary;
  const idxB = b.indexSummary;
  if (idxA !== idxB) {
    if (
      !idxA ||
      !idxB ||
      idxA.id !== idxB.id ||
      idxA.name !== idxB.name ||
      idxA.documents !== idxB.documents ||
      idxA.chunks !== idxB.chunks ||
      idxA.strategy !== idxB.strategy ||
      idxA.chunkTokens !== idxB.chunkTokens ||
      idxA.pinned !== idxB.pinned ||
      idxA.mismatch !== idxB.mismatch
    ) {
      return false;
    }
  }
  const cbA = a.configBadges ?? [];
  const cbB = b.configBadges ?? [];
  if (cbA.length !== cbB.length || cbA.some((item, i) => item.kind !== cbB[i].kind || item.label !== cbB[i].label)) {
    return false;
  }
  return true;
}

export const StudioNode = memo(function StudioNode({ id, data, selected }: NodeProps<StudioFlowNode>) {
  const { locale, tr } = useUIPreferences();
  const update = useUpdateNodeInternals();
  useEffect(() => {
    update(id);
  }, [data.reverse, data.kind, data.definition.outputs, id, update]);

  const Icon = icons[data.kind as keyof typeof icons] ?? Circle;
  const p = { ...data.definition.defaults, ...data.parameters };
  const isAgent = ['agent', 'react_agent', 'self_rag', 'reflection_agent', 'agent_loop'].includes(data.kind);
  const summary = summarizeNode(data, p, isAgent, tr);
  const configBadges = isAgent ? (data.configBadges ?? summarizeAgentBadges(p, [], locale)) : [];
  const portCount = Math.max(
    Object.keys(data.definition.inputs).length,
    Object.keys(data.definition.outputs).length,
  );
  const connecting = data.connectingPort;
  const hasRuntimeBadges =
    data.iteration != null ||
    data.step != null ||
    Boolean(data.activeTool) ||
    Boolean(data.operation && data.status === 'running') ||
    Boolean(data.route);

  return (
    <div
      className={`studio-node ${selected ? 'selected' : ''} ${data.status ?? ''} ${data.hasError ? 'has-error' : ''} ${data.reverse ? 'reverse' : ''}`}
      data-node-kind={data.kind}
      style={{ minHeight: Math.max(132, 92 + portCount * 20) }}
    >
      <div className="studio-node-title">
        <span className={`studio-node-icon ${data.definition.cost}`}>
          <Icon size={16} />
        </span>
        <div className="studio-node-heading">
          <strong>
            {data.kind === 'index_ref'
              ? data.indexSummary?.name
                ? `${data.indexSummary.name}${data.indexSummary.pinned ? ' 📌' : ''}`
                : data.indexSummary?.pinned
                  ? tr('Indice · versione fissata', 'Index · pinned version')
                  : tr('Indice attivo', 'Active index')
              : data.definition.label}
          </strong>
          <span className="studio-node-id" title={tr(`ID nodo: ${id}`, `Node ID: ${id}`)}>
            {id}
          </span>
        </div>
        {data.status === 'completed' ? (
          <Check size={14} className="node-ok" />
        ) : data.status === 'failed' ? (
          <X size={14} className="node-failed" />
        ) : null}
        <button
          type="button"
          className="node-settings nodrag nopan"
          aria-label={tr(`Impostazioni ${data.definition.label}`, `Settings ${data.definition.label}`)}
          title={tr('Apri ispettore nodo', 'Open node inspector')}
          onClick={e => {
            e.stopPropagation();
            data.onSettings?.(id);
          }}
        >
          <Settings size={15} />
        </button>
      </div>

      <p>{summary}</p>

      {configBadges.length > 0 && (
        <div className="node-config-badges" aria-label={tr('Risorse agente configurate', 'Configured agent resources')}>
          {configBadges.map(badge => (
            <span
              key={`${badge.kind}:${badge.label}`}
              className={`node-config-badge ${badge.kind}`}
              title={badge.title}
            >
              {badge.label}
            </span>
          ))}
        </div>
      )}

      {data.status && (
        <div className={`node-flow-status ${data.status}`} title={data.reason}>
          <FlowIcon state={data.status} size={11} />
          <span>
            {data.order != null ? `${data.order}. ` : ''}
            {getStateLabel(data.status, locale)}
          </span>
        </div>
      )}

      {hasRuntimeBadges && (
        <div className="node-live-badges">
          {data.iteration != null && (
            <span className="node-runtime-badge">
              {tr('ciclo', 'cycle')} {data.iteration}
              {data.maxIterations ? `/${data.maxIterations}` : ''}
            </span>
          )}
          {data.step != null && <span className="node-runtime-badge">{tr('passo', 'step')} {data.step}</span>}
          {data.activeTool && <span className="node-runtime-badge tool">tool: {data.activeTool}</span>}
          {!data.activeTool && data.operation && data.status === 'running' && (
            <span className="node-runtime-badge">{data.operation}</span>
          )}
          {data.route && (
            <span className="node-runtime-badge">{tr('percorso', 'route')} {data.route.toUpperCase()}</span>
          )}
        </div>
      )}

      <div className="studio-node-ports">
        {(['inputs', 'outputs'] as const).map(side => (
          <div key={side} className={`port-column ${side}`}>
            {Object.entries(data.definition[side]).map(([name, type]) => {
              const handleSide = side === 'inputs' ? 'target' : 'source';
              const isOrigin =
                connecting &&
                connecting.nodeId === id &&
                connecting.handleId === name &&
                connecting.handleType === handleSide;
              const isCompatible =
                connecting &&
                connecting.nodeId !== id &&
                connecting.handleType !== handleSide &&
                (connecting.handleType === 'source'
                  ? compatiblePortTypes(connecting.portType, type)
                  : compatiblePortTypes(type, connecting.portType));
              const isIncompatible = !!connecting && !isOrigin && !isCompatible;
              const portClass = isOrigin
                ? 'port-origin'
                : isCompatible
                  ? 'port-compatible'
                  : isIncompatible
                    ? 'port-incompatible'
                    : '';

              return (
                <div key={name} className={portClass} style={{ color: portColors[type] }}>
                  <Handle
                    type={handleSide}
                    id={name}
                    position={
                      side === 'inputs'
                        ? data.reverse
                          ? Position.Right
                          : Position.Left
                        : data.reverse
                          ? Position.Left
                          : Position.Right
                    }
                    className={portClass}
                    style={{ background: portColors[type] }}
                    aria-label={`${side === 'inputs' ? tr('Ingresso', 'Input') : tr('Uscita', 'Output')} ${name} ${id}`}
                  />
                  <span>
                    {isAgent && side === 'outputs' && name === 'query'
                      ? tr('domanda invariata', 'unchanged query')
                      : data.kind === 'complexity_router' && name === 'route_a'
                        ? tr('facile', 'easy')
                        : data.kind === 'complexity_router' && name === 'route_b'
                          ? tr('difficile', 'hard')
                          : ((locale === 'it' ? portLabels[name] : portLabelsEn[name]) ?? name) +
                            (side === 'inputs' && isInputPortRequired(data.kind, data.definition, p, name)
                              ? ' *'
                              : '')}
                  </span>
                </div>
              );
            })}
          </div>
        ))}
      </div>

      {data.duration != null && <span className="node-duration">{data.duration.toFixed(0)} ms</span>}
    </div>
  );
}, areStudioNodePropsEqual);
