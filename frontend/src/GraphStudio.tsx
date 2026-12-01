import { api } from './api';
import { chunkingLabel, type ChunkConfig } from './ChunkingPanel';
import { ConnectionFields } from './ConnectionFields';
import { NodePalette } from './NodePalette';
import { displayEdges, EdgeFlowDetails, FlowIcon, FlowLegend, stateLabels } from './GraphFlow';
import { AgentFields, ToolFields, agentKinds } from './AgentFields';
import { RouterFields } from './DecisionFields';
import { LiveTrace, type LiveEvent } from './LiveTrace';
import { ExperimentPanel } from './ExperimentPanel';
import { TechnicalExport } from './TechnicalExport';
import { userStorage } from './userStorage';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Background, BackgroundVariant, Controls, MarkerType, MiniMap, ReactFlow, useEdgesState, useNodesState, type Connection, type Edge, type ReactFlowInstance } from '@xyflow/react';
import { Activity, ArrowDownToLine, ArrowLeftRight, ArrowRight, Check, ChevronDown, Code2, Copy, FileUp, GitBranch, Layers3, LoaderCircle, Maximize2, Pencil, Play, Plus, RotateCcw, Save, Settings2, ShieldCheck, Trash2, Undo2, X } from 'lucide-react';
import '@xyflow/react/dist/style.css';
import './graph-studio.css';
import './experiments.css';
import { RewriteFields } from './MemoryFields';
import { RewriteResult } from './RewriteResult';
import type { Conversation } from './memoryTypes';
import { GraphAgentFields } from './GraphAgentFields';
import { GraphAgentResult } from './GraphAgentResult';
import { KnowledgeFields } from './KnowledgeFields';
import { StudioNode, portColors, type StudioFlowNode } from './GraphNode';
import { arranged, duplicateNode, insertOptional, pipelineOrder, normalizeGraph, removeNode, swapPostprocessors, uniqueNodeId, type Graph, type GraphEdge, type GraphPlan, type GraphVersion, type NodeDefinition } from './graphTypes';
import type { Example, Run, Status } from './types';

export type StudioIndex = { id: string; documents: number; chunks: number; names: string[]; chunk_config: ChunkConfig };
const nodeTypes = { studio: StudioNode };
const draftKey = 'ragstudio.query-graph.v1';
const emptyGraph: Graph = { schema_version: 1, kind: 'query', nodes: [], edges: [], layout: {} };
const fmtCost = (value: number | null | undefined) => value == null ? 'non riportato' : `$${value.toFixed(6)}`;
const fmtVersionDate = (value?: string) => {
  if (!value) return '';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString('it-IT', { dateStyle: 'short', timeStyle: 'short' });
};
const edgeId = (e: GraphEdge) => `${e.source}.${e.source_port}-${e.target}.${e.target_port}`;
type ArtifactView = { input: unknown; output: unknown; event: { error?: string }; calls: unknown[] };

export function GraphStudio({ active = true, status, examples, locked, lastRun, conversation, onBusy, onRun, onOpenResult, onChunking, onPrepareDense, onKnowledge, loadRevision = 0, onDocuments, indexUpdate, experimentRevision = 0, incomingGraph = null, onGraphChange }: {
  active?: boolean; incomingGraph?: { graph: Graph; name: string; revision: number } | null; onGraphChange?: (graph: Graph) => void; experimentRevision?: number; loadRevision?: number; onDocuments: () => void; indexUpdate?: { nodeId: string; indexId: string; revision: number } | null;
  conversation: Conversation | null; status: Status; examples: Example[]; locked: boolean; lastRun: Run | null; onBusy: (busy: boolean) => void;
  onRun: (run: Run) => Promise<void>; onOpenResult: () => void; onChunking: (nodeId: string, index: StudioIndex) => void; onPrepareDense: () => void; onKnowledge: () => void;
}) {
  const [definitions, setDefinitions] = useState<NodeDefinition[]>([]);
  const [templates, setTemplates] = useState<{ id: string; label: string }[]>([]);
  const [editorLoaded, setEditorLoaded] = useState(false);
  const [nodes, setNodes, onNodesChange] = useNodesState<StudioFlowNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [selectedId, setSelectedId] = useState('');
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(() => window.innerWidth > 700);
  const [resultNode, setResultNode] = useState('generate');
  const [indexVersions, setIndexVersions] = useState<{ id: string; documents: number; chunks: number; config: ChunkConfig }[]>([]);
  const [indexDetails, setIndexDetails] = useState<Record<string, StudioIndex>>({});
  const [selectedEdge, setSelectedEdge] = useState<string | null>(null);
  const [name, setName] = useState('La mia pipeline');
  const [versions, setVersions] = useState<GraphVersion[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState('');
  const [renamingVersion, setRenamingVersion] = useState(false);
  const [renameVersionName, setRenameVersionName] = useState('');
  const [confirmDeleteVersion, setConfirmDeleteVersion] = useState(false);
  const [plan, setPlan] = useState<GraphPlan | null>(null);
  const [planBody, setPlanBody] = useState('');
  const [toolRevision, setToolRevision] = useState(0);
  const [validationError, setValidationError] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [question, setQuestion] = useState(lastRun?.question ?? '');
  const [exampleId, setExampleId] = useState('');
  const [generate, setGenerate] = useState(true);
  const [maxCalls, setMaxCalls] = useState(12);
  const [maxTokens, setMaxTokens] = useState(100000);
  const [running, setRunning] = useState(false);
  const [liveEvents, setLiveEvents] = useState<LiveEvent[]>([]);
  const [executionId, setExecutionId] = useState('');
  useEffect(() => {
    if (running) return;
    const identifier = lastRun?.execution_id;
    if (!identifier) { setLiveEvents([]); setExecutionId(''); return; }
    if (identifier === executionId) return;
    let cancelled = false;
    const controller = new AbortController();
    api.text(`/api/executions/${identifier}/logs`, {
      signal: controller.signal,
      fallbackMessage: 'Registro della run non disponibile.',
    }).then(raw => {
      const events = raw.trim().split('\n').filter(Boolean).map(line => JSON.parse(line) as LiveEvent);
      if (!cancelled) { setExecutionId(identifier); setLiveEvents(events); }
    }).catch(e => {
      if (!cancelled && !(e instanceof Error && e.name === 'AbortError')) setError((e as Error).message);
    });
    return () => { cancelled = true; controller.abort(); };
  }, [lastRun?.run_id]);
  const [saving, setSaving] = useState(false);
  const [artifacts, setArtifacts] = useState<ArtifactView | null>(null);
  const [artifactTab, setArtifactTab] = useState('output');
  const [artifactExpanded, setArtifactExpanded] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [showExperiments, setShowExperiments] = useState(false);
  useEffect(() => { if (experimentRevision > 0) setShowExperiments(true); }, [experimentRevision]);
  const [undoCount, setUndoCount] = useState(0);
  const rf = useRef<ReactFlowInstance<StudioFlowNode, Edge> | null>(null);
  const upload = useRef<HTMLInputElement>(null);
  const undo = useRef<Graph[]>([]);
  const index = status.index;
  const graph = useMemo<Graph>(() => ({ schema_version: 1, kind: 'query', result_node: resultNode || undefined, nodes: nodes.map(n => ({ id: n.id, type: n.data.kind, parameters: n.data.parameters })), edges: edges.map(e => ({ source: e.source, source_port: e.sourceHandle ?? '', target: e.target, target_port: e.targetHandle ?? '' })), layout: Object.fromEntries(nodes.map(n => [n.id, { ...n.position, reverse: n.data.reverse ?? false }])) }), [nodes, edges, resultNode]);
  useEffect(() => { if (graph.nodes.length) onGraphChange?.(graph); }, [JSON.stringify(graph)]);
  const graphRef = useRef(graph); graphRef.current = graph;
  const body = JSON.stringify({ graph, index_id: index?.id ?? null, generate, max_api_calls: maxCalls, conversation_id: conversation?.id ?? null, conversation_revision: conversation?.revision ?? null });
  const selected = nodes.find(n => n.id === selectedId);
  const activePlan = planBody === body ? plan : null;
  const matchingRun = !running && lastRun && lastRun.flow && activePlan && lastRun.graph_hash === activePlan.graph_hash
    && (lastRun.generation_enabled == null || lastRun.generation_enabled === generate)
    && Object.entries(activePlan?.index_refs ?? {}).every(([node, id]) => (lastRun.flow?.index_refs?.[node] ?? lastRun.index_id) === id) ? lastRun : null;
  const renderedEdges = displayEdges(edges, matchingRun, activePlan);
  const disabled = locked || running || saving;
  const openSettings = (id: string) => {
    setSelectedId(id); setSelectedEdge(null);
    setInspectorOpen(true);
  };
  useEffect(() => {
    if (!active || !inspectorOpen) return;
    const close = (event: KeyboardEvent) => { if (event.key === 'Escape') { setInspectorOpen(false); setSelectedEdge(null); } };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [active, inspectorOpen]);
  const renderedNodes: StudioFlowNode[] = nodes.map(n => {
    const event = matchingRun?.trace.find(e => e.node_id === n.id);
    const liveNode = running ? liveEvents.filter(e => e.node_id === n.id && ['node_started', 'node_finished'].includes(e.kind)).at(-1) : undefined;
    return { ...n, selected: n.id === selectedId, data: { ...n.data, status: liveNode ? liveNode.kind === 'node_started' ? 'running' : liveNode.status : matchingRun?.flow?.node_states[n.id] ?? event?.status ?? (activePlan && !activePlan.order.includes(n.id) ? 'excluded' : undefined), order: event ? event.sequence : undefined, reason: event?.error ?? (typeof event?.diagnostics?.reason === 'string' ? event.diagnostics.reason : undefined), availableTools: Array.isArray(event?.diagnostics?.available_tools) ? event.diagnostics.available_tools as string[] : undefined, runtimeSummary: event?.diagnostics?.configuration ? JSON.stringify(event.diagnostics.configuration) : undefined, duration: event?.duration_ms, disabled, indexSummary: n.data.kind === 'index_ref' ? (() => { const source = indexDetails[String(n.data.parameters.index_id ?? index?.id ?? '')] ?? (n.data.parameters.index_id ? null : index); return source ? { id: source.id, documents: source.documents, chunks: source.chunks, strategy: chunkingLabel(source.chunk_config.strategy), chunkTokens: source.chunk_config.max_tokens, pinned: !!n.data.parameters.index_id } : undefined; })() : undefined, onDuplicate: () => duplicate(n.id), onRemove: () => remove(n.id),
      onSettings: () => openSettings(n.id), onQuickChange: (key: string, value: unknown) => {
        if (disabled) return;
        remember(); setNodes(previous => previous.map(item => item.id === n.id ? { ...item, data: { ...item.data, parameters: { ...item.data.parameters, [key]: value } } } : item));
      } } };
  });
  const referencedIndexes = JSON.stringify(nodes.filter(n => n.data.kind === 'index_ref').map(n => String(n.data.parameters.index_id ?? index?.id ?? '')).filter(Boolean));
  useEffect(() => {
    let cancelled = false;
    api<{ versions: typeof indexVersions }>('/api/indexes').then(v => { if (!cancelled) setIndexVersions(v.versions); }).catch(e => setError(e.message));
    const ids = [...new Set(JSON.parse(referencedIndexes) as string[])];
    Promise.all(ids.map(id => api<StudioIndex>(`/api/indexes/${id}`))).then(values => { if (!cancelled) setIndexDetails(previous => ({ ...previous, ...Object.fromEntries(values.map(v => [v.id, v])) })); }).catch(e => { if (!cancelled) setError(e.message); });
    return () => { cancelled = true; };
  }, [referencedIndexes, indexUpdate?.revision]);
  useEffect(() => {
    if (!indexUpdate) return;
    remember(); setNodes(previous => previous.map(n => n.id === indexUpdate.nodeId ? { ...n, data: { ...n.data, parameters: { ...n.data.parameters, index_id: indexUpdate.indexId } } } : n));
    setMessage('Nuova versione collegata a questo nodo indice. Gli altri indici mantengono le loro impostazioni.');
  }, [indexUpdate?.revision]);
  function duplicate(id: string) {
    if (disabled) return;
    if (nodes.length >= 64) { setError('Limite di 64 nodi raggiunto.'); return; }
    const next = duplicateNode(graph, id, index?.id ?? '');
    if (next.edges.length > 192) { setError('Limite di 192 collegamenti raggiunto.'); return; }
    load(next, definitions, true);
    setSelectedId(next.nodes[next.nodes.length - 1].id);
  }
  function remove(id: string) { if (!disabled) { load(removeNode(graph, id), definitions, true); setInspectorOpen(false); } }
  useEffect(() => {
    if (!active) return;
    const removeSelection = (event: KeyboardEvent) => {
      if (!['Delete', 'Backspace'].includes(event.key) || disabled || (event.target as HTMLElement)?.closest('input,textarea,select,[contenteditable=true]')) return;
      if (selectedEdge) { event.preventDefault(); remember(); setEdges(previous => previous.filter(e => e.id !== selectedEdge)); setSelectedEdge(null); }
      else if (selectedId) { event.preventDefault(); remove(selectedId); }
    };
    window.addEventListener('keydown', removeSelection); return () => window.removeEventListener('keydown', removeSelection);
  }, [active, selectedEdge, selectedId, disabled, graph]);

  function remember() { undo.current = [...undo.current.slice(-29), graphRef.current]; setUndoCount(undo.current.length); }
  const load = useCallback((value: Graph, catalog: NodeDefinition[], rememberCurrent = false) => {
    value = normalizeGraph(value);
    if (value.kind !== 'query' || !Array.isArray(value.nodes) || !Array.isArray(value.edges) || value.nodes.length > 64 || value.edges.length > 192) throw new Error('Importa un Flowgraph query con massimo 64 nodi e 192 archi.');
    if (value.nodes.some(n => !catalog.some(d => d.type === n.type))) throw new Error('Il Flowgraph contiene un tipo di nodo non supportato.');
    if (rememberCurrent) { undo.current = [...undo.current.slice(-29), graphRef.current]; setUndoCount(undo.current.length); }
    const positioned = Object.keys(value.layout ?? {}).length ? value : arranged(value);
    const nextNodes: StudioFlowNode[] = positioned.nodes.map((n, i) => {
      const layout = positioned.layout?.[n.id];
      const position = layout && Number.isFinite(layout.x) && Number.isFinite(layout.y) ? { x: layout.x, y: layout.y } : { x: i * 230, y: 60 };
      return { id: n.id, type: 'studio', position, deletable: false, data: { kind: n.type, parameters: n.parameters, definition: catalog.find(d => d.type === n.type)!, reverse: layout?.reverse } };
    });
    setResultNode(positioned.result_node ?? positioned.nodes.find(n => n.type === 'generate')?.id ?? positioned.nodes.find(n => agentKinds.includes(n.type))?.id ?? '');
    setNodes(nextNodes);
    setEdges(positioned.edges.map(e => ({ id: edgeId(e), source: e.source, target: e.target, sourceHandle: e.source_port, targetHandle: e.target_port, type: 'smoothstep', markerEnd: { type: MarkerType.ArrowClosed, width: 16, height: 16 }, style: { stroke: portColors[catalog.find(d => d.type === positioned.nodes.find(n => n.id === e.source)?.type)?.outputs[e.source_port] ?? ''] ?? '#a0b4ae', strokeWidth: 1.6 } })));
    setSelectedId(positioned.nodes.find(n => n.id === selectedId)?.id ?? '');
    setSelectedEdge(null); setError('');
    window.setTimeout(() => { const focus = nextNodes.find(n => ['retrieve', 'graph_retrieve'].includes(n.data.kind)) ?? nextNodes[0]; if (window.innerWidth < 700 && focus) rf.current?.setCenter(focus.position.x + 115, focus.position.y + 80, { zoom: .85, duration: 200 }); else rf.current?.fitView({ padding: .16, duration: 250 }); }, 100);
  }, [setNodes, setEdges, selectedId]);

  useEffect(() => {
    if (!incomingGraph || !definitions.length) return;
    load(incomingGraph.graph, definitions, true); setName(incomingGraph.name);
    api<GraphVersion[]>('/api/graphs').then(setVersions).catch(e => setError(e.message));
  }, [incomingGraph?.revision, definitions.length]);
  useEffect(() => {
    let cancelled = false;
    setEditorLoaded(false);
    Promise.all([
      api<{ nodes: NodeDefinition[]; templates: { id: string; label: string }[] }>('/api/graphs/catalog'),
      status.index ? api<Graph>('/api/graphs/template/baseline') : Promise.resolve(emptyGraph),
      api<GraphVersion[]>('/api/graphs'),
    ]).then(([catalog, base, saved]) => {
      if (cancelled) return;
      setDefinitions(catalog.nodes); setTemplates(catalog.templates); setVersions(saved);
      let initial = base;
      try { const stored = JSON.parse(userStorage.getItem(draftKey) ?? 'null'); if (stored?.graph) {
        initial = stored.graph; setName(stored.name ?? 'La mia pipeline');
        if (typeof stored.generate === 'boolean') setGenerate(stored.generate);
        if (Number.isInteger(stored.maxCalls) && stored.maxCalls >= 1 && stored.maxCalls <= 30) setMaxCalls(stored.maxCalls);
        if (Number.isInteger(stored.maxTokens) && stored.maxTokens >= 1000 && stored.maxTokens <= 500000) setMaxTokens(stored.maxTokens);
        if (typeof stored.question === 'string' && stored.question.length <= 4000) setQuestion(stored.question);
        if (typeof stored.exampleId === 'string') setExampleId(stored.exampleId);
      } } catch { /* Il template resta disponibile se la bozza locale è corrotta. */ }
      try { load(initial, catalog.nodes); } catch { load(base, catalog.nodes); }
      setEditorLoaded(true);
    }).catch(e => { if (!cancelled) { setError(e.message); setEditorLoaded(true); } });
    return () => { cancelled = true; };
  }, [loadRevision, status.index?.id]);
  useEffect(() => {
    if (!editorLoaded) return;
    try { userStorage.setItem(draftKey, JSON.stringify({ name, graph, generate, maxCalls, maxTokens, question, exampleId })); } catch { /* Salvataggio server disponibile anche senza userStorage. */ }
  }, [editorLoaded, graph, name, generate, maxCalls, maxTokens, question, exampleId]);
  useEffect(() => {
    if (!index || !nodes.length) { setPlan(null); setPlanBody(''); setValidationError(''); return; }
    let cancelled = false; setValidationError('');
    const timer = window.setTimeout(() => {
      api<GraphPlan>('/api/graphs/validate', JSON.parse(body)).then(value => { if (!cancelled) { setPlan(value); setPlanBody(body); } }).catch(e => { if (!cancelled) { setPlan(null); setValidationError(e.message); setPlanBody(body); } });
    }, 350);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [body, nodes.length, conversation?.revision, toolRevision, index?.id]);
  useEffect(() => {
    setArtifacts(null);
    if (!matchingRun || !selectedId || !matchingRun.trace.some(e => e.node_id === selectedId)) return;
    let cancelled = false;
    api<ArtifactView>(`/api/runs/${matchingRun.run_id}/nodes/${encodeURIComponent(selectedId)}`).then(data => { if (!cancelled) setArtifacts(data); }).catch(e => { if (!cancelled) setError(e.message); });
    return () => { cancelled = true; };
  }, [matchingRun?.run_id, selectedId]);

  function changeParam(key: string, value: unknown) {
    if (!selected || disabled) return;
    remember(); setNodes(previous => previous.map(n => n.id === selected.id ? { ...n, data: { ...n.data, parameters: { ...n.data.parameters, [key]: value } } } : n));
  }
  function changeFilter(key: string, value: string) {
    const filters = { ...((selected?.data.parameters.filters ?? {}) as Record<string, string>) };
    if (value) filters[key] = value; else delete filters[key];
    changeParam('filters', filters);
  }
  function add(kind: string) {
    if (disabled) return;
    if (nodes.length >= 64) { setError('Limite di 64 nodi raggiunto.'); return; }
    const definition = definitions.find(d => d.type === kind)!;
    const id = uniqueNodeId(graph, kind);
    if (['rewrite', 'multi_query', 'hyde', 'graph_agent', 'mmr', 'rerank'].includes(kind) && !nodes.some(n => n.data.kind === kind)) {
      try { const next = insertOptional(graph, kind, definition); load(next, definitions, true); setSelectedId(kind); return; } catch { /* Complete partially edited graphs using manual connections. */ }
    }
    const at = selected?.position ?? { x: 0, y: 0 };
    const next = { ...graph, nodes: [...graph.nodes, { id, type: kind, parameters: structuredClone(definition.defaults) }], layout: { ...graph.layout, [id]: { x: at.x + 350, y: at.y + 230 } } };
    load(next, definitions, true); setSelectedId(id); setInspectorOpen(true);
  }
  function validConnection(connection: Connection | Edge) {
    if (!connection.source || !connection.target || connection.source === connection.target) return false;
    const source = nodes.find(n => n.id === connection.source), target = nodes.find(n => n.id === connection.target);
    const type = source?.data.definition.outputs[connection.sourceHandle ?? ''];
    return !!type && type === target?.data.definition.inputs[connection.targetHandle ?? ''];
  }
  function connect(connection: Connection) {
    if (disabled || !validConnection(connection)) return;
    remember();
    const edge: GraphEdge = { source: connection.source, target: connection.target, source_port: connection.sourceHandle ?? '', target_port: connection.targetHandle ?? '' };
    const next = { ...graph, edges: [...graph.edges.filter(e => !(e.target === edge.target && e.target_port === edge.target_port)), edge] };
    if (next.edges.length > 192) { setError('Limite di 192 collegamenti raggiunto.'); return; }
    load(next, definitions);
  }
  async function chooseTemplate(id: string) {
    if (!id || disabled || !index) return;
    try { load(arranged(await api<Graph>(`/api/graphs/template/${id}`)), definitions, true); setMessage('Template caricato. Puoi modificare nodi, collegamenti e parametri.'); } catch (e) { setError((e as Error).message); }
  }
  async function save() {
    setSaving(true); setError('');
    try { const result = await api<{ id: string }>('/api/graphs', { name, graph }); setVersions(await api<GraphVersion[]>('/api/graphs')); setSelectedVersionId(result.id); setRenamingVersion(false); setConfirmDeleteVersion(false); setMessage(`Versione salvata ${result.id.slice(0, 8)}. La bozza locale continua ad aggiornarsi automaticamente.`); }
    catch (e) { setError((e as Error).message); } finally { setSaving(false); }
  }
  async function chooseVersion(id: string) {
    setSelectedVersionId(id); setRenamingVersion(false); setConfirmDeleteVersion(false);
    if (!id || disabled) return;
    try { const saved = await api<{ name: string; graph: Graph }>(`/api/graphs/${id}`); load(saved.graph, definitions, true); setName(saved.name); setMessage('Versione del Flowgraph caricata.'); } catch (e) { setError((e as Error).message); }
  }
  async function renameSelectedVersion() {
    const clean = renameVersionName.trim();
    if (!selectedVersionId || !clean || disabled) return;
    setSaving(true); setError('');
    try {
      const updated = await api<GraphVersion>(`/api/graphs/${selectedVersionId}`, { name: clean }, { method: 'PATCH' });
      setVersions(prev => prev.map(v => v.id === selectedVersionId ? { ...v, name: updated.name } : v));
      setName(updated.name);
      setRenamingVersion(false);
      setMessage(`Versione rinominata in «${updated.name}».`);
    } catch (e) { setError((e as Error).message); } finally { setSaving(false); }
  }
  async function deleteSelectedVersion() {
    if (!selectedVersionId || disabled) return;
    setSaving(true); setError('');
    try {
      await api.delete<{ deleted: boolean }>(`/api/graphs/${selectedVersionId}`);
      setVersions(prev => prev.filter(v => v.id !== selectedVersionId));
      setSelectedVersionId('');
      setConfirmDeleteVersion(false);
      setRenamingVersion(false);
      setMessage('Versione Flowgraph eliminata.');
    } catch (e) { setError((e as Error).message); } finally { setSaving(false); }
  }
  async function importFile(file?: File) {
    if (!file) return;
    try {
      if (file.size > 200000) throw new Error('Il JSON deve essere più piccolo di 200 KB.');
      const value = JSON.parse(await file.text()); load(value.graph ?? value, definitions, true); setMessage('Flowgraph importato. Controlla la validazione prima di eseguirlo.');
    } catch (e) { setError((e as Error).message); }
    if (upload.current) upload.current.value = '';
  }
  function exportFile() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(graph, null, 2)], { type: 'application/json' }));
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = 'pipeline-query.json'; anchor.click(); URL.revokeObjectURL(url);
  }
  async function execute(event: React.FormEvent) {
    event.preventDefault(); if (!index) { setError('Prepara il laboratorio e indicizza i documenti prima di eseguire il Flowgraph.'); return; }
    if (!question.trim() || disabled || !activePlan?.can_run) return;
    setRunning(true); onBusy(true); setError(''); setMessage(''); setLiveEvents([]); setExecutionId('');
    try {
      const started = await api<{ id: string }>('/api/executions', { question, benchmark_id: exampleId || null, graph, index_id: index.id, generate, max_api_calls: maxCalls, max_estimated_tokens: maxTokens, conversation_id: conversation?.id ?? null, conversation_revision: conversation?.revision ?? null });
      setExecutionId(started.id);
      let cursor = 0;
      while (true) {
        const update = await api<{ status: string; events: LiveEvent[]; result: Run | null; error: string | null }>(`/api/executions/${started.id}?after=${cursor}`);
        cursor += update.events.length; setLiveEvents(events => [...events, ...update.events]);
        if (update.status !== 'running') {
          if (!update.result) throw new Error(update.error ?? 'Esecuzione interrotta senza risultato.');
          await onRun(update.result);
          if (!['completed', 'retrieval_only'].includes(update.result.status)) setError(update.result.error ?? 'Esecuzione non completata. Seleziona il nodo fallito per i dettagli.');
          break;
        }
        await new Promise(resolve => window.setTimeout(resolve, 350));
      }
    }
    catch (e) { setError((e as Error).message); } finally { setRunning(false); onBusy(false); }
  }
  const value = (key: string) => selected?.data.parameters[key] ?? selected?.data.definition.defaults[key];
  const text = (key: string, label: string, placeholder?: string) => <label>{label}<input disabled={disabled} aria-label={label} value={String(value(key) ?? '')} placeholder={placeholder} onChange={e => changeParam(key, e.target.value || null)}/></label>;
  const numeric = (key: string, label: string, min: number, max?: number, step = 1, optional = false) => <label>{label}<input disabled={disabled} type="number" aria-label={label} min={min} max={max} step={step} value={value(key) == null ? '' : Number(value(key))} placeholder={optional ? 'Nessun limite' : ''} onChange={e => changeParam(key, e.target.value === '' && optional ? null : Number(e.target.value))}/></label>;
  const choice = (key: string, label: string, options: [string, string][]) => <label>{label}<select disabled={disabled} aria-label={label} value={String(value(key) ?? '')} onChange={e => changeParam(key, e.target.value)}>{options.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>;
  const kind = selected?.data.kind;
  const selectedIndex = selected && kind === 'index_ref' ? indexDetails[String(selected.data.parameters.index_id ?? index?.id ?? '')] ?? (selected.data.parameters.index_id ? null : index) : null;
  const sourceEdge = selected && graph.edges.find(e => e.target === selected.id && e.target_port === 'index');
  const sourceNode = nodes.find(n => n.id === sourceEdge?.source);
  const sourceIndexId = sourceNode ? String(sourceNode.data.parameters.index_id ?? index?.id ?? '') : null;
  const sourceIndex = sourceIndexId ? indexDetails[sourceIndexId] ?? (sourceIndexId === index?.id ? index : null) : null;
  const selectedVersion = versions.find(v => v.id === selectedVersionId) ?? null;

  return <div className={`graph-studio ${fullscreen ? 'studio-fullscreen' : ''}`}>
    <section className="panel studio-toolbar"><div className="studio-name"><GitBranch size={20}/><label>FLOWGRAPH<input aria-label="Nome pipeline" value={name} maxLength={80} disabled={disabled} onChange={e => setName(e.target.value)}/></label></div><div className="studio-file-actions"><select aria-label="Carica versione Flowgraph" value={selectedVersionId} disabled={disabled} onChange={e => chooseVersion(e.target.value)}><option value="">Versioni salvate ({versions.length})</option>{versions.map(v => <option key={v.id} value={v.id}>{v.name} · {fmtVersionDate(v.created_at)} · {v.id.slice(0, 8)}</option>)}</select>{selectedVersion && !renamingVersion && !confirmDeleteVersion && <><button type="button" className="studio-icon-button" aria-label="Rinomina versione Flowgraph" title="Rinomina versione" disabled={disabled} onClick={() => { setRenameVersionName(selectedVersion.name); setRenamingVersion(true); }}><Pencil size={15}/></button><button type="button" className="studio-icon-button" aria-label="Elimina versione Flowgraph" title="Elimina versione" disabled={disabled} onClick={() => setConfirmDeleteVersion(true)}><Trash2 size={15}/></button></>}{selectedVersion && renamingVersion && <span className="studio-version-inline"><input aria-label="Nuovo nome versione Flowgraph" maxLength={80} disabled={disabled} value={renameVersionName} onChange={e => setRenameVersionName(e.target.value)}/><button type="button" className="secondary-button" disabled={disabled || !renameVersionName.trim()} onClick={renameSelectedVersion}>Salva nome</button><button type="button" className="text-button" disabled={disabled} onClick={() => setRenamingVersion(false)}>Annulla</button></span>}{selectedVersion && confirmDeleteVersion && <span className="studio-version-inline" role="group" aria-label="Conferma eliminazione versione Flowgraph"><small>Eliminare «{selectedVersion.name}»?</small><button type="button" className="studio-remove" disabled={disabled} onClick={deleteSelectedVersion}><Trash2 size={13}/>Conferma</button><button type="button" className="text-button" disabled={disabled} onClick={() => setConfirmDeleteVersion(false)}>Annulla</button></span>}<TechnicalExport graph={graph} indexId={index?.id ?? null} name={name} conversationId={conversation?.id} runId={lastRun?.run_id ?? null} generate={generate} maxCalls={maxCalls} maxTokens={maxTokens} disabled={disabled || !nodes.length}/><button className="secondary-button" disabled={disabled || !nodes.length} onClick={save}>{saving ? <LoaderCircle size={14} className="spin"/> : <Save size={14}/>}Salva versione</button><button className="studio-icon-button" aria-label="Importa Flowgraph JSON" title="Importa JSON" disabled={disabled} onClick={() => upload.current?.click()}><FileUp size={17}/></button><button className="studio-icon-button" aria-label="Esporta Flowgraph JSON" title="Esporta JSON" disabled={!nodes.length} onClick={exportFile}><ArrowDownToLine size={17}/></button><input ref={upload} type="file" accept=".json,application/json" hidden onChange={e => importFile(e.target.files?.[0])}/></div></section>
    <div className="studio-tools"><button className="secondary-button" aria-expanded={showExperiments} disabled={disabled || !index} onClick={() => setShowExperiments(!showExperiments)}><Activity size={15}/>Sperimenta parametri</button><button className="secondary-button" aria-expanded={paletteOpen} onClick={() => setPaletteOpen(!paletteOpen)}><Plus size={15}/>Libreria nodi</button><label>Parti da un template<select aria-label="Template Flowgraph" disabled={disabled || !index} value="" onChange={e => chooseTemplate(e.target.value)}><option value="">{index ? 'Scegli una pipeline…' : 'Template dopo il primo indice'}</option>{templates.map(t => <option value={t.id} key={t.id}>{t.label}</option>)}</select><ChevronDown size={13}/></label><div><button disabled={disabled || !undoCount} className="studio-icon-button" aria-label="Annulla modifica Flowgraph" title="Annulla modifica" onClick={() => { const previous = undo.current.pop(); setUndoCount(undo.current.length); if (previous) load(previous, definitions); }}><Undo2 size={16}/></button><button disabled={disabled} className="studio-icon-button" aria-label="Disponi nodi" title="Disponi nodi" onClick={() => load(arranged(graph), definitions, true)}><Layers3 size={16}/></button><button className="studio-icon-button" aria-label="Schermo intero Flowgraph" title="Schermo intero" onClick={() => { setFullscreen(!fullscreen); window.setTimeout(() => rf.current?.fitView({ minZoom: window.innerWidth < 700 ? .7 : .25, padding: .16 }), 100); }}>{fullscreen ? <X size={17}/> : <Maximize2 size={17}/>}</button></div></div>
    {(error || message) && <div role={error ? 'alert' : 'status'} className={error ? 'studio-alert error' : 'studio-alert'}>{error ? <Activity size={16}/> : <Check size={16}/>}<span>{error || message}</span><button aria-label="Chiudi messaggio Flowgraph" onClick={() => { setError(''); setMessage(''); }}><X size={14}/></button></div>}
    <section className={`studio-board panel ${paletteOpen ? 'with-palette' : ''} ${inspectorOpen ? 'with-inspector' : ''}`}>{paletteOpen && <NodePalette definitions={definitions} nodes={nodes} disabled={disabled} onAdd={add}/>}
      <div className="studio-canvas"><div className="canvas-caption"><span className="eyebrow">FLOWGRAPH</span><span>Trascina fra le porte per collegare · seleziona una freccia e premi Canc per rimuoverla</span></div><ReactFlow<StudioFlowNode, Edge> nodes={renderedNodes} edges={renderedEdges} nodeTypes={nodeTypes} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onNodeDragStart={remember} onNodeClick={(_, node) => { setSelectedId(node.id); setSelectedEdge(null); setInspectorOpen(false); if (window.innerWidth < 700) window.setTimeout(() => rf.current?.setCenter(node.position.x + 138, node.position.y + 150, { zoom: .85, duration: 200 }), 100); }} onEdgeClick={(_, edge) => { setSelectedEdge(edge.id); setInspectorOpen(true); }} onPaneClick={() => { setSelectedEdge(null); setSelectedId(''); setInspectorOpen(false); }} onConnect={connect} isValidConnection={validConnection} onInit={instance => { rf.current = instance; }} nodesDraggable={!disabled} nodesConnectable={!disabled} edgesReconnectable={!disabled} onReconnect={(old, connection) => { if (validConnection(connection)) { const base = { ...graph, edges: graph.edges.filter(e => edgeId(e) !== old.id) }; const edge = { source: connection.source, target: connection.target, source_port: connection.sourceHandle ?? '', target_port: connection.targetHandle ?? '' }; load({ ...base, edges: [...base.edges.filter(e => !(e.target === edge.target && e.target_port === edge.target_port)), edge] }, definitions, true); } }} deleteKeyCode={null} minZoom={.25} maxZoom={1.6} fitView fitViewOptions={{ minZoom: window.innerWidth < 700 ? .7 : .25 }} attributionPosition="bottom-right" aria-label="Editor della pipeline RAG"><Background variant={BackgroundVariant.Dots} gap={20} size={1} color="#d9dcef"/><Controls showInteractive={false}/><MiniMap pannable zoomable nodeColor={n => portColors[['retrieve', 'graph_retrieve'].includes(String(n.data.kind)) ? 'Evidence[]' : n.data.kind === 'index_ref' ? 'IndexRef' : 'Query']} maskColor="#f4f6fcbb"/></ReactFlow>{!editorLoaded ? <div className="studio-loading"><LoaderCircle className="spin" size={24}/>Caricamento dell’editor…</div> : !nodes.length && <div className="studio-loading">Canvas vuoto. Aggiungi i moduli dalla Libreria nodi.</div>}</div>
      <aside className="studio-inspector" hidden={!inspectorOpen} aria-label="Impostazioni complete del nodo"><div className="studio-inspector-title"><Settings2 size={16}/><h2>{selectedEdge ? 'Collegamento' : (kind === 'index_ref' ? 'Indice attivo' : selected?.data.definition.label) ?? 'Seleziona un nodo'}</h2><button aria-label="Chiudi impostazioni nodo" className="studio-icon-button" onClick={() => setInspectorOpen(false)}><X size={17}/></button></div>{selectedEdge ? <div className="studio-parameter-fields"><p><strong>{edges.find(e => e.id === selectedEdge)?.source}</strong> · {edges.find(e => e.id === selectedEdge)?.sourceHandle} → <strong>{edges.find(e => e.id === selectedEdge)?.target}</strong> · {edges.find(e => e.id === selectedEdge)?.targetHandle}</p><EdgeFlowDetails edge={matchingRun?.flow?.edges.find(e => edgeId(e) === selectedEdge)} onInspect={() => { const edge = edges.find(e => e.id === selectedEdge); if (edge) { setSelectedId(edge.target); setSelectedEdge(null); setArtifactTab('input'); setArtifactExpanded(true); } }}/><p>Puoi rimuovere o ricollegare questa freccia.</p><button className="studio-remove" disabled={disabled} onClick={() => { remember(); setEdges(previous => previous.filter(e => e.id !== selectedEdge)); setSelectedEdge(null); }}><Trash2 size={14}/>Rimuovi collegamento</button></div> : selected && <><p className="studio-node-description">{selected.data.definition.description}</p><div className="studio-parameter-fields">
        {kind === 'query' && <p>La domanda si inserisce sotto il canvas. Ogni nodo usa la versione ricevuta dalla propria freccia: collega Query Rewrite ai nodi che devono ricevere la domanda riscritta.</p>}
        {kind === 'index_ref' && <><label>Versione dell’indice<select aria-label="Versione indice del nodo" disabled={disabled} value={String(value('index_id') ?? '')} onChange={e => changeParam('index_id', e.target.value || null)}><option value="">Segui l’indice attivo del laboratorio</option>{indexVersions.map(v => <option key={v.id} value={v.id}>{chunkingLabel(v.config.strategy)} · {v.config.max_tokens} token · {v.chunks} chunk · {v.id.slice(0, 8)}</option>)}</select></label>{selectedIndex && <><dl className="index-snapshot"><div><dt>Documenti</dt><dd>{selectedIndex.documents}</dd></div><div><dt>Chunk</dt><dd>{selectedIndex.chunks}</dd></div><div><dt>Chunking</dt><dd>{chunkingLabel(selectedIndex.chunk_config.strategy)} · {selectedIndex.chunk_config.max_tokens} token</dd></div></dl><button className="secondary-button" disabled={disabled} onClick={() => onChunking(selected!.id, selectedIndex)}>Modifica chunking<Layers3 size={13}/></button></>}<button className="secondary-button" onClick={onDocuments}>Apri documenti indicizzati<ArrowRight size={13}/></button><small>Ogni nodo indice può usare una versione diversa. Duplicandolo, le due copie fissano la versione attuale; puoi poi modificarle separatamente.</small></>}
        {agentKinds.includes(kind ?? '') && selected && <AgentFields key={selected.id} kind={kind!} value={{ ...selected.data.definition.defaults, ...selected.data.parameters }} onChange={changeParam} disabled={disabled} model={status.model}/>}
        {['router', 'complexity_router', 'decision'].includes(kind ?? '') && selected && <RouterFields key={selected.id} kind={kind!} value={{ ...selected.data.definition.defaults, ...selected.data.parameters }} onChange={changeParam} disabled={disabled} model={status.model} onRegistryChange={() => { setPlanBody(''); setToolRevision(v => v + 1); }}/>}
        {['tools', 'mcp_tools', 'tools_merge'].includes(kind ?? '') && selected && <ToolFields key={selected.id} kind={kind!} value={{ ...selected.data.definition.defaults, ...selected.data.parameters }} onChange={changeParam} onRegistryChange={() => { setPlanBody(''); setToolRevision(v => v + 1); }} disabled={disabled}/>}
        {kind === 'evidence_merge' && numeric('top_k', 'Massimo risultati uniti', 1, 200)}
        {kind === 'answer_merge' && <small>Se entrambi i rami producono una risposta, viene scelta A. Con un router soltanto il ramo selezionato produce una risposta.</small>}
        {kind === 'retrieve' && <><small>Indice collegato: {sourceIndex ? `${sourceIndex.id.slice(0, 8)} · ${sourceIndex.chunks} chunk` : 'collega un nodo Indice'}</small>{choice('mode', 'Metodo di retrieval', [['bm25', 'Lessicale BM25'], ['dense', 'Semantica densa'], ['hybrid', 'Ibrida RRF']])}{numeric('top_k', 'Top-k retrieval', 1, 100)}{numeric('candidate_k', 'Candidati per ricerca', 1, 200)}{numeric('rrf_k', 'Costante RRF', 1, 1000)}{numeric('min_score', 'Score minimo', -1, undefined, .01, true)}<small>La soglia usa la scala del metodo: BM25, coseno o RRF. Multi-query filtra prima della fusione tra query.</small>{numeric('max_per_document', 'Massimo chunk per documento', 1, 100, 1, true)}<label>Filtro documento<select aria-label="Filtro documento Flowgraph" disabled={disabled} value={((value('filters') ?? {}) as Record<string, string>).name ?? ''} onChange={e => changeFilter('name', e.target.value)}><option value="">Tutti i documenti</option>{(sourceIndex?.names ?? []).map(n => <option key={n} value={n}>{n.replace(/^documents\//, '')}</option>)}</select></label><label>Formato<select aria-label="Filtro formato Flowgraph" disabled={disabled} value={((value('filters') ?? {}) as Record<string, string>).format ?? ''} onChange={e => changeFilter('format', e.target.value)}><option value="">Tutti</option><option value="markdown">Markdown</option><option value="pdf">PDF</option></select></label><label>Lingua documento<select aria-label="Filtro lingua Flowgraph" disabled={disabled} value={((value('filters') ?? {}) as Record<string, string>).language ?? ''} onChange={e => changeFilter('language', e.target.value)}><option value="">Tutte</option><option value="en">Inglese</option><option value="it">Italiano</option></select></label>{text('section_contains', 'La sezione contiene', 'Nessun filtro')}</>}
        {kind === 'graph_retrieve' && <>{graph.edges.some(e => e.target === selected.id && e.target_port === 'plan') && <small>Agent Graph guida questa ricerca. Il piano determina i parametri effettivi; li trovi nei dettagli della run.</small>}<KnowledgeFields value={{ ...selected.data.definition.defaults, ...selected.data.parameters }} onChange={changeParam} indexId={sourceIndex?.id ?? index?.id ?? ''} documentNames={sourceIndex?.names ?? []} disabled={disabled || !index} compact/><button className="secondary-button" disabled={disabled} onClick={onKnowledge}>Costruisci o esplora GraphRAG<ArrowRight size={13}/></button></>}
        {kind === 'graph_agent' && <GraphAgentFields value={{ ...selected.data.definition.defaults, ...selected.data.parameters }} onChange={changeParam} disabled={disabled} model={status.model} compact/>}
        {kind === 'rewrite' && <RewriteFields value={{ ...selected.data.definition.defaults, ...selected.data.parameters }} onChange={changeParam} disabled={disabled} model={status.model}/>}
        {kind === 'multi_query' && <>{numeric('count', 'Varianti generate', 1, 4)}<label className="studio-checkbox"><input type="checkbox" disabled={disabled} aria-label="Includi query originale" checked={value('include_original') !== false} onChange={e => changeParam('include_original', e.target.checked)}/>Includi domanda originale</label>{choice('language', 'Lingua delle varianti', [['en', 'Inglese'], ['it', 'Italiano'], ['auto', 'Come la domanda']])}{text('model', 'Modello multi-query', status.model)}<small>Campo vuoto: modello configurato nel backend. Le varianti sono fuse con la costante RRF del retrieval.</small></>}
        {kind === 'hyde' && <>{numeric('max_words', 'Lunghezza richiesta in parole', 40, 250)}{choice('language', 'Lingua dei passaggi HyDE', [['en', 'Inglese'], ['it', 'Italiano'], ['auto', 'Come la domanda']])}{text('model', 'Modello HyDE', status.model)}<small>I testi ipotetici guidano solo la ricerca densa. Le fonti della risposta restano i documenti reali.</small></>}
        {kind === 'mmr' && <>{numeric('top_k', 'Top-k MMR', 1, 20)}{numeric('lambda_mult', 'Peso rilevanza MMR', 0, 1, .05)}<small>λ alto privilegia la rilevanza in ingresso; λ basso aumenta la diversità. Gli score in ingresso sono normalizzati min–max sui candidati. Nessuna chiamata AI aggiuntiva.</small></>}
        {kind === 'rerank' && <>{text('model', 'Modello reranker', 'qwen/qwen3-reranker-8b')}{numeric('top_k', 'Top-k reranking', 1, 20)}{numeric('max_documents', 'Budget documenti rerank', 1, 100)}{numeric('max_input_bytes', 'Budget input rerank (byte)', 1000, 200000, 1000)}<small>Endpoint rerank OpenRouter, senza retry o fallback automatici. Il costo effettivo viene registrato.</small></>}
        {['mmr', 'rerank'].includes(kind ?? '') && nodes.some(n => n.data.kind === 'mmr') && nodes.some(n => n.data.kind === 'rerank') && <button className="secondary-button" disabled={disabled || swapPostprocessors(graph, selected?.id) === graph} title="Scambia solo due nodi consecutivi dello stesso ramo" onClick={() => load(swapPostprocessors(graph, selected?.id), definitions, true)}><ArrowLeftRight size={14}/>Scambia MMR e reranking</button>}
        {kind === 'context' && <>{numeric('context_tokens', 'Budget contesto Flowgraph', 128, 8000, 128)}{numeric('evidence_top_k', 'Top-k evidenze nel contesto', 1, 100, 1, true)}<small>Il retrieval decide quanti candidati recuperare. Qui puoi limitare quante evidenze distinte entrano nel prompt; vuoto significa nessun limite aggiuntivo. Il budget usa il conteggio E5 e include etichette, deduplica e contesto parent/window.</small></>}
        {kind === 'generate' && <>{text('model', 'Modello risposta', status.model)}{numeric('max_output_tokens', 'Token massimi risposta', 128, 2048, 128)}<small>Campo modello vuoto: configurazione del backend. In modalità solo retrieval questo nodo non chiama il modello.</small></>}
        <div className="studio-node-actions"><button className="secondary-button" disabled={disabled} onClick={() => duplicate(selected.id)}><Copy size={14}/>Duplica nodo</button><button className="studio-remove" disabled={disabled} onClick={() => remove(selected.id)}><Trash2 size={14}/>Rimuovi nodo</button></div>

      </div>{artifacts && <details className="studio-artifacts" open={artifactExpanded} onToggle={e => setArtifactExpanded(e.currentTarget.open)}><summary><Code2 size={14}/>Input e output della run</summary><div className="studio-artifact-tabs">{['input', 'output', 'calls'].map(t => <button key={t} className={artifactTab === t ? 'selected' : ''} onClick={() => setArtifactTab(t)}>{t === 'calls' ? 'API' : t}</button>)}</div>{artifacts.event.error && <p>{artifacts.event.error}</p>}<pre>{JSON.stringify(artifactTab === 'input' ? artifacts.input : artifactTab === 'calls' ? artifacts.calls : artifacts.output, null, 2)}</pre></details>}</>}</aside>
    </section>
    <FlowLegend run={matchingRun}/>
    <ConnectionFields nodes={nodes} disabled={disabled} onConnect={connect}/>
    <label className="studio-result-selector">Risultato della pipeline<select aria-label="Nodo risultato della pipeline" disabled={disabled} value={resultNode} onChange={e => { remember(); setResultNode(e.target.value); }}><option value="">Scegli l’uscita…</option>{nodes.filter(n => n.data.definition.outputs.answer === 'Answer').map(n => <option key={n.id} value={n.id}>{n.data.definition.label} · {n.id}</option>)}</select><small>Vengono eseguiti soltanto questo nodo e i suoi predecessori collegati.</small></label>
    <section className="studio-validation"><div className={validationError ? 'invalid' : activePlan ? 'valid' : 'pending'}>{validationError ? <X size={16}/> : activePlan ? <ShieldCheck size={16}/> : !index ? <GitBranch size={16}/> : <LoaderCircle size={15} className="spin"/>}<strong>{validationError ? 'Flowgraph da correggere' : activePlan ? 'Collegamenti validi' : !index ? 'Bozza Flowgraph' : 'Validazione in corso…'}</strong><span>{validationError || (activePlan ? `${graph.nodes.length} nodi · fino a ${activePlan.max_api_calls_estimate} richieste API · ${activePlan.max_search_queries} query di ricerca` : !index ? 'Aggiungi e collega i moduli dalla libreria. Per validare ed eseguire, indicizza i documenti quando vuoi.' : '')}</span></div>{activePlan && <p>Ordine previsto: {activePlan.order.map(id => nodes.find(n => n.id === id)?.data.definition.label ?? id).join(' → ')}</p>}{activePlan?.warnings.map((warning, i) => <p className="studio-warning" key={i}>{warning}</p>)}{activePlan && !activePlan.dense_ready && <button className="secondary-button" disabled={disabled} onClick={onPrepareDense}>Apri preparazione embedding<ArrowRight size={13}/></button>}{activePlan && (!activePlan.knowledge_ready || !activePlan.knowledge_vectors_ready) && <button className="secondary-button" disabled={disabled} onClick={onKnowledge}>Apri preparazione GraphRAG<ArrowRight size={13}/></button>}</section>
    {showExperiments && index && <ExperimentPanel graph={graph} indexId={index.id} documentNames={index.names} definitions={definitions} disabled={disabled} configured={status.llm_configured} onBusy={onBusy} onApply={next => { load(next, definitions, true); setMessage('Configurazione proposta applicata alla bozza. Puoi annullare o salvarla come versione.'); }} onInspect={id => { api<Run>(`/api/runs/${id}`).then(onRun).then(onOpenResult).catch(e => setError(e.message)); }}/>}
    <form className="studio-execution panel" onSubmit={execute}><fieldset disabled={!index} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}><div className="studio-execution-heading"><div><span className="eyebrow">ESEGUI LA PIPELINE</span><h2>Metti alla prova il tuo Flowgraph.</h2></div><select aria-label="Domanda Flowgraph di esempio" value={exampleId} disabled={disabled} onChange={e => { setExampleId(e.target.value); setQuestion(examples.find(q => q.id === e.target.value)?.question ?? question); }}><option value="">Scegli una domanda annotata</option>{examples.map(q => <option value={q.id} key={q.id}>{q.id} · {q.question}</option>)}</select></div><textarea aria-label="Domanda del Flowgraph" placeholder="Fai una domanda ai tuoi documenti…" value={question} disabled={disabled} maxLength={4000} onChange={e => { setQuestion(e.target.value); setExampleId(''); }}/><div className="studio-run-settings"><label className="studio-checkbox"><input type="checkbox" aria-label="Genera risposta del Flowgraph" checked={generate} disabled={disabled} onChange={e => setGenerate(e.target.checked)}/>Esegui nodi Risposta</label><label>Massimo richieste API<input aria-label="Massimo richieste API Flowgraph" type="number" min="1" max="30" disabled={disabled} value={maxCalls} onChange={e => setMaxCalls(Number(e.target.value))}/></label><label>Budget token stimati<input aria-label="Budget token stimati Flowgraph" type="number" min="1000" max="500000" step="1000" disabled={disabled} value={maxTokens} onChange={e => setMaxTokens(Number(e.target.value))}/></label><button className="primary-button" type="submit" disabled={disabled || !question.trim() || !activePlan?.can_run || ((activePlan.requires_llm ?? activePlan.max_api_calls_estimate > 0) && !status.llm_configured)}>{running ? <LoaderCircle size={15} className="spin"/> : <Play size={15}/>} {running ? 'Esecuzione del Flowgraph…' : 'Esegui Flowgraph'}</button></div><p className="studio-budget-note">Nessuna chiamata quando modifichi il Flowgraph. Eseguire avvia i nodi selezionati; cache e contesto vuoto possono ridurre le richieste. Disattivare la risposta finale mantiene attivi gli altri nodi del Flowgraph. Il limite token è una stima conservativa, distinta dai consumi fatturati.</p></fieldset></form>
    {(executionId || running) && <LiveTrace events={liveEvents} running={running} executionId={executionId} onNode={openSettings} onCancel={() => { api(`/api/executions/${executionId}/cancel`, {}).then(() => setMessage('Interruzione richiesta: attendo il completamento dell’azione in corso.')).catch(e => setError(e.message)); }}/>}
    {matchingRun && <section className="panel studio-run-result"><div className="studio-result-heading"><div><span className={`tag ${['completed', 'retrieval_only'].includes(matchingRun.status) ? 'green' : 'orange'}`}>{matchingRun.status === 'completed' ? 'Risposta completata' : matchingRun.status === 'retrieval_only' ? 'Solo retrieval' : 'Esecuzione non completata'}</span><h2>Risultato della pipeline</h2></div><button className="secondary-button" onClick={onOpenResult}>Apri risposta, chunk e metriche<ArrowRight size={14}/></button></div><RewriteResult value={matchingRun.rewrite}/><GraphAgentResult decision={matchingRun.agent_decision}/><p>{matchingRun.answer?.text ?? matchingRun.error ?? 'Recupero completato. Apri i risultati per leggere i passaggi selezionati.'}</p><div className="studio-result-metrics"><span>{matchingRun.retrieved.length} chunk finali</span><span>{matchingRun.pipeline?.requests_attempted ?? 0} richieste API</span><span>{matchingRun.metrics.api_total_tokens?.toLocaleString('it-IT') ?? '—'} token API</span><span>{fmtCost(matchingRun.metrics.query_cost_usd)} USD riportati</span><span>{((matchingRun.metrics.total_ms ?? 0) / 1000).toFixed(2)} s</span></div><div className="studio-run-steps">{matchingRun.trace.map(e => <button key={e.sequence} onClick={() => { setSelectedId(e.node_id ?? ''); setSelectedEdge(null); setInspectorOpen(true); }} className={e.status} title={String(e.diagnostics?.reason ?? stateLabels[e.status] ?? e.status)}><FlowIcon state={e.status}/><span>{e.sequence}. {definitions.find(d => d.type === e.node_type)?.label ?? e.node_type}</span><small>{stateLabels[e.status] ?? e.status} · {e.duration_ms.toFixed(0)} ms</small></button>)}</div><small className="studio-budget-note">Seleziona un nodo per ispezionare input, output e chiamate reali della run {matchingRun.run_id.slice(0, 8)}.</small></section>}
  </div>;
}
