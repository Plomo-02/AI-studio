import {
  Suspense,
  lazy,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
  type FormEvent,
} from 'react';
import {
  Background,
  BackgroundVariant,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  useEdgesState,
  useNodesState,
  type Connection,
  type Edge,
  type OnConnectStartParams,
  type ReactFlowInstance,
} from '@xyflow/react';
import {
  Activity,
  AlertTriangle,
  ArrowDownToLine,
  ArrowLeft,
  ArrowLeftRight,
  ArrowRight,
  Check,
  ChevronDown,
  Code2,
  Copy,
  FilePlus2,
  FileText,
  FileUp,
  FlaskConical,
  GitBranch,
  Layers3,
  LoaderCircle,
  Maximize2,
  Minimize2,
  PanelLeft,
  Sparkles,
  Workflow,
  Pencil,
  Play,
  Plus,
  Redo2,
  Rocket,
  Save,
  ScanSearch,
  Settings2,
  ShieldCheck,
  Square,
  Terminal,
  Trash2,
  Undo2,
  X,
} from 'lucide-react';
import './graph-studio.css';
import { ApiError, api } from './api';
import { AgentFields, ToolFields, agentKinds, type AgentResourceCatalogs } from './AgentFields';
import { chunkingLabel, type ChunkConfig } from './ChunkingPanel';
import { ConnectionFields } from './ConnectionFields';
import { RerankFields, RouterFields } from './DecisionFields';
import {
  clearActiveExecution,
  findActiveExecutionId,
  pollExecution,
  saveActiveExecution,
  type ExecutionPollUpdate,
} from './executionMonitor';
import {
  isRunOverlayModified,
  normalizePlanValidationErrors,
  projectLiveEdges,
  projectNodeStates,
} from './flowProjection';
import { GraphAgentFields } from './GraphAgentFields';
import { GraphAgentResult } from './GraphAgentResult';
import { EdgeFlowDetails, FlowIcon, FlowLegend, getStateLabel } from './GraphFlow';
import { GraphHistory } from './graphHistory';
import {
  StudioNode,
  portColors,
  type ConnectingPortInfo,
  type StudioFlowNode,
} from './GraphNode';
import {
  arranged,
  duplicateNode,
  graphSemanticSignature,
  graphSignature,
  compatiblePortTypes,
  effectiveNodeDefinition,
  incompatibleRevisionEdges,
  insertOptional,
  insertQuestionNode,
  isGraphDirty,
  isValidNodeId,
  normalizeGraph,
  removeNodeWithAutoSplice,
  renameNodeId,
  swapPostprocessors,
  uniqueNodeId,
  type Graph,
  type GraphEdge,
  type GraphPlan,
  type GraphNode,
  type GraphVersion,
  type NodeDefinition,
} from './graphTypes';
import { KnowledgeFields } from './KnowledgeFields';
import { LiveTrace, type LiveEvent } from './LiveTrace';
import { RewriteFields } from './MemoryFields';
import type { Conversation } from './memoryTypes';
import { NodePalette } from './NodePalette';
import { NodeRevisionFields } from './NodeRevisionFields';
import { SaveNodeToLibrary } from './SaveNodeToLibrary';
import { StrategyBindingsPanel } from './StrategyBindingsPanel';
import { RepeatNodeFields } from './RepeatNodeFields';
import { incompatibleRevisionBindings, strategyOwnerInputPorts } from './strategyBindings';
import {
  activeStrategyLevel,
  activeStrategyOwner,
  commitActiveStrategyGraph,
  createStrategySession,
  detachLibraryRevision,
  enterStrategy,
  leaveStrategy,
  rootStrategyGraph,
  strategyBreadcrumbs,
  strategyHistoryKey,
  visibleNodeDefinitions,
  splitStrategyTracePath,
  type GraphViewport,
  type StrategyEditorSession,
} from './strategyNavigation';
import {
  listNodeDefinitions,
  loadNodeDefinition,
  type NodeDefinitionSummary,
  type SavedNodeDefinition,
} from './nodeLibrary';
import { ProviderOverrideField } from './ProviderOverrideField';
import { PythonNodeFields } from './PythonNodeFields';
import { HttpNodeFields } from './HttpNodeFields';
import { RewriteResult } from './RewriteResult';
import {
  INITIAL_STUDIO_PANEL_STATE,
  closeStudioDrawer,
  closeStudioInspector,
  getDrawerWidthVariant,
  openStudioDrawer,
  openStudioInspector,
  toggleStudioDrawer,
  transitionOnRunComplete,
  transitionOnRunStart,
  type StudioPanelState,
} from './studioDrawer';
import { collectConnectedToolNodes, summarizeAgentBadges } from './toolHelpers';
import type { Example, Run, Status } from './types';
import { useUIPreferences } from './uiPreferences';
import { userStorage } from './userStorage';
import { nodeRevisionKey, redactRunConfig, repeatExitSummary, resolveRunGraphNode } from './runRevisions';

const ExperimentPanel = lazy(() => import('./ExperimentPanel').then(m => ({ default: m.ExperimentPanel })));
const TechnicalExport = lazy(() => import('./TechnicalExport').then(m => ({ default: m.TechnicalExport })));
const DeployExportModal = lazy(() => import('./DeployExportModal').then(m => ({ default: m.DeployExportModal })));

export type StudioIndex = {
  id: string;
  name?: string;
  documents: number;
  chunks: number;
  names: string[];
  chunk_config: ChunkConfig;
};

const nodeTypes = { studio: StudioNode };
const draftKey = 'ragstudio.query-graph.v1';
const emptyGraph: Graph = { schema_version: 1, kind: 'query', nodes: [], edges: [], layout: {} };
const fmtCost = (value: number | null | undefined, locale: 'it' | 'en' = 'en') =>
  value == null ? (locale === 'it' ? 'non riportato' : 'not reported') : `$${value.toFixed(6)}`;
const fmtVersionDate = (value?: string, locale: 'it' | 'en' = 'en') => {
  if (!value) return '';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : parsed.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US', { dateStyle: 'short', timeStyle: 'short' });
};
const traceBranchRoute = (event: { diagnostics?: Record<string, unknown> }) =>
  typeof event.diagnostics?.selected_route === 'string' ? event.diagnostics.selected_route : undefined;
const edgeId = (e: GraphEdge) => `${e.source}.${e.source_port}-${e.target}.${e.target_port}`;

type ArtifactView = { input: unknown; output: unknown; event: { error?: string }; calls: unknown[] };

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  return Boolean(target.closest('input, textarea, select, [contenteditable="true"], [contenteditable=""], dialog'));
}

function actionBindingProblems(
  graph: Graph,
  nodeId: string,
  bindings: unknown,
  definition: NodeDefinition,
  externalPorts: Set<string>,
): string[] {
  if (!bindings || typeof bindings !== 'object' || Array.isArray(bindings)) return ['Bindings must be an object.'];
  const problems: string[] = [];
  for (const [argument, raw] of Object.entries(bindings as Record<string, unknown>)) {
    const binding = raw && typeof raw === 'object' ? raw as { port?: unknown } : {};
    if (typeof binding.port !== 'string' || !definition.inputs[binding.port]) {
      problems.push(`Binding “${argument}” targets an inactive input.`);
      continue;
    }
    const connected = graph.edges.some(edge => edge.target === nodeId && edge.target_port === binding.port);
    if (!connected && !externalPorts.has(`${nodeId}.${binding.port}`)) {
      problems.push(`Input “${binding.port}” is not connected.`);
    }
  }
  return problems;
}

export function GraphStudio({
  active = true,
  status,
  examples,
  locked,
  lastRun,
  conversation,
  onBusy,
  onRun,
  onOpenResult,
  onChunking,
  onPrepareDense,
  onKnowledge,
  onGoldenDatasets,
  loadRevision = 0,
  onDocuments,
  indexUpdate,
  indexesRevision = 0,
  onStatusChanged,
  experimentRevision = 0,
  incomingGraph = null,
  onGraphChange,
}: {
  active?: boolean;
  incomingGraph?: { graph: Graph; name: string; revision: number } | null;
  onGraphChange?: (graph: Graph) => void;
  experimentRevision?: number;
  loadRevision?: number;
  indexesRevision?: number;
  onStatusChanged?: () => Promise<void>;
  onDocuments: () => void;
  indexUpdate?: { nodeId: string; indexId: string; revision: number } | null;
  conversation: Conversation | null;
  status: Status;
  examples: Example[];
  locked: boolean;
  lastRun: Run | null;
  onBusy: (busy: boolean) => void;
  onRun: (run: Run) => Promise<void>;
  onOpenResult: () => void;
  onChunking: (nodeId: string, index: StudioIndex) => void;
  onPrepareDense: () => void;
  onKnowledge: () => void;
  onGoldenDatasets?: () => void;
}) {
  const { locale, tr } = useUIPreferences();
  const localeRef = useRef(locale);
  localeRef.current = locale;
  const catalogLocaleRef = useRef<string | null>(null);
  const [definitions, setDefinitions] = useState<NodeDefinition[]>([]);
  const [savedDefinitions, setSavedDefinitions] = useState<NodeDefinitionSummary[]>([]);
  const [libraryWorkspaceId, setLibraryWorkspaceId] = useState('');
  const [templates, setTemplates] = useState<{ id: string; label: string }[]>([]);
  const [editorLoaded, setEditorLoaded] = useState(false);
  const [nodes, setNodes, onNodesChange] = useNodesState<StudioFlowNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [selectedId, setSelectedId] = useState('');
  const [artifactScope, setArtifactScope] = useState<string[]>([]);
  const [traceIteration, setTraceIteration] = useState<string | null>(null);
  const [historicalNode, setHistoricalNode] = useState<{ run: Run; path: string[]; revisionPath: string[]; node: GraphNode | null } | null>(null);
  const [panelState, setPanelState] = useState<StudioPanelState>(INITIAL_STUDIO_PANEL_STATE);
  const [strategySession, setStrategySession] = useState<StrategyEditorSession | null>(null);
  const { drawerTab, inspectorOpen } = panelState;
  const [paletteOpen, setPaletteOpen] = useState(() => window.innerWidth > 900);
  const [resultNode, setResultNode] = useState('generate');
  const [indexVersions, setIndexVersions] = useState<
    { id: string; name?: string; documents: number; chunks: number; config: ChunkConfig }[]
  >([]);
  const [indexDetails, setIndexDetails] = useState<Record<string, StudioIndex>>({});
  const [selectedEdge, setSelectedEdge] = useState<string | null>(null);
  const [connectingPort, setConnectingPort] = useState<ConnectingPortInfo | null>(null);
  const [name, setName] = useState(() => tr('La mia pipeline', 'My pipeline'));
  useEffect(() => {
    setName(prev => (prev === 'La mia pipeline' || prev === 'My pipeline' ? tr('La mia pipeline', 'My pipeline') : prev));
  }, [locale]);
  const [savedBaseline, setSavedBaseline] = useState<{ graph: Graph; name: string } | null>(null);
  const [versions, setVersions] = useState<GraphVersion[]>([]);
  const knownVersionIdsRef = useRef<Set<string>>(new Set());
  const versionsSignatureRef = useRef<string>('');
  const [externalGraphNotice, setExternalGraphNotice] = useState<GraphVersion | null>(null);
  const [graphsRevision, setGraphsRevision] = useState(0);
  const [selectedVersionId, setSelectedVersionId] = useState('');
  const [renamingVersion, setRenamingVersion] = useState(false);
  const [renameVersionName, setRenameVersionName] = useState('');
  const [confirmDeleteVersion, setConfirmDeleteVersion] = useState(false);
  const [plan, setPlan] = useState<GraphPlan | null>(null);
  const [planBody, setPlanBody] = useState('');
  const [toolRevision, setToolRevision] = useState(0);
  const [resourceCatalogs, setResourceCatalogs] = useState<AgentResourceCatalogs>({
    skills: [],
    endpoints: [],
    pythonTools: [],
    mcpConnections: [],
    loading: true,
  });
  const [validationError, setValidationError] = useState<unknown>(null);
  const [dismissedRunId, setDismissedRunId] = useState<string | null>(null);
  const [highlightedErrorNodeId, setHighlightedErrorNodeId] = useState<string | null>(null);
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
  const [saving, setSaving] = useState(false);
  const [artifacts, setArtifacts] = useState<ArtifactView | null>(null);
  const [artifactTab, setArtifactTab] = useState('output');
  const [artifactExpanded, setArtifactExpanded] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [pipelineMenuOpen, setPipelineMenuOpen] = useState(false);
  const [saveAsOpen, setSaveAsOpen] = useState(false);
  const [saveAsName, setSaveAsName] = useState('');
  const [confirmNewCanvas, setConfirmNewCanvas] = useState(false);
  const [techExportSignal, setTechExportSignal] = useState(0);
  const [deployModalOpen, setDeployModalOpen] = useState(false);
  const [nodeIdDraft, setNodeIdDraft] = useState('');
  const [renameError, setRenameError] = useState('');
  const [historyState, setHistoryState] = useState({ canUndo: false, canRedo: false });

  useEffect(() => {
    setSavedDefinitions([]);
    if (!active || !libraryWorkspaceId) return;
    const controller = new AbortController();
    listNodeDefinitions('', controller.signal)
      .then(items => {
        if (!controller.signal.aborted) setSavedDefinitions(items);
      })
      .catch(() => {
        if (!controller.signal.aborted) setSavedDefinitions([]);
      });
    return () => controller.abort();
  }, [active, libraryWorkspaceId]);

  const rf = useRef<ReactFlowInstance<StudioFlowNode, Edge> | null>(null);
  const canvasRef = useRef<HTMLDivElement>(null);
  const upload = useRef<HTMLInputElement>(null);
  const pipelineMenuRef = useRef<HTMLDivElement>(null);
  const saveAsRef = useRef<HTMLDivElement>(null);
  const newCanvasRef = useRef<HTMLDivElement>(null);
  const executionAbortRef = useRef<AbortController | null>(null);
  const reconnectCheckedRef = useRef(false);
  const workspaceIdRef = useRef<string | null>(null);
  const strategySessionRef = useRef<StrategyEditorSession | null>(null);
  const strategyCacheRef = useRef<StrategyEditorSession['cachedLevels']>({});
  const activeHistoryKeyRef = useRef('root');
  const historyManagersRef = useRef(new Map<string, GraphHistory<Graph>>());
  const hydratingDraftRef = useRef(false);
  const syncLocalDraftOnHydrateRef = useRef(false);
  const draftSaveTimerRef = useRef<number | null>(null);

  function createHistoryManager(key: string, initial: Graph) {
    const manager = new GraphHistory<Graph>(initial, {
      maxSize: 50,
      isEqual: (a, b) => graphSignature(a) === graphSignature(b),
      onChange: () => {
        if (activeHistoryKeyRef.current !== key) return;
        const activeManager = historyManagersRef.current.get(key);
        if (activeManager) setHistoryState({ canUndo: activeManager.canUndo, canRedo: activeManager.canRedo });
      },
    });
    historyManagersRef.current.set(key, manager);
    return manager;
  }

  const historyRef = useRef<GraphHistory<Graph> | null>(null);
  if (!historyRef.current) {
    historyRef.current = createHistoryManager('root', emptyGraph);
  }

  function activateHistory(key: string, initial: Graph) {
    const manager = historyManagersRef.current.get(key) ?? createHistoryManager(key, initial);
    activeHistoryKeyRef.current = key;
    historyRef.current = manager;
    setHistoryState({ canUndo: manager.canUndo, canRedo: manager.canRedo });
  }

  const setStrategyNavigation = useCallback((next: StrategyEditorSession | null) => {
    if (next) strategyCacheRef.current = next.cachedLevels;
    strategySessionRef.current = next;
    setStrategySession(next);
  }, []);

  useEffect(() => {
    return () => {
      if (draftSaveTimerRef.current !== null) window.clearTimeout(draftSaveTimerRef.current);
      historyManagersRef.current.forEach(manager => manager.dispose());
      executionAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (lastRun?.run_id) {
      setDismissedRunId(null);
    }
  }, [lastRun?.run_id]);

  useEffect(() => {
    if (experimentRevision > 0) {
      setPanelState(s => openStudioDrawer(s, 'experiments'));
    }
  }, [experimentRevision]);

  useEffect(() => {
    if (running) return;
    const identifier = lastRun?.execution_id;
    if (!identifier) {
      setLiveEvents([]);
      setExecutionId('');
      return;
    }
    if (identifier === executionId) return;
    let cancelled = false;
    const controller = new AbortController();
    api
      .text(`/api/executions/${identifier}/logs`, {
        signal: controller.signal,
        fallbackMessage:
          localeRef.current === 'it'
            ? 'Registro della run non disponibile.'
            : 'Execution log unavailable.',
      })
      .then(raw => {
        const events = raw
          .trim()
          .split('\n')
          .filter(Boolean)
          .map(line => JSON.parse(line) as LiveEvent);
        if (!cancelled) {
          setExecutionId(identifier);
          setLiveEvents(events);
        }
      })
      .catch(e => {
        if (!cancelled && !(e instanceof Error && e.name === 'AbortError')) {
          setError((e as Error).message);
        }
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [lastRun?.run_id]);

  const index = status.index;
  const canvasGraph = useMemo<Graph>(
    () => ({
      schema_version: 1,
      kind: 'query',
      result_node: resultNode || undefined,
      nodes: nodes.map(n => ({
        id: n.id,
        type: n.data.kind,
        parameters: n.data.parameters,
        ...(n.data.libraryDefinitionId ? { library_definition_id: n.data.libraryDefinitionId } : {}),
        ...(n.data.libraryRevisionId ? { library_revision_id: n.data.libraryRevisionId } : {}),
        ...(n.data.librarySourceRevisionId ? { library_source_revision_id: n.data.librarySourceRevisionId } : {}),
      })),
      edges: edges.map(e => ({
        source: e.source,
        source_port: e.sourceHandle ?? '',
        target: e.target,
        target_port: e.targetHandle ?? '',
      })),
      layout: Object.fromEntries(
        nodes.map(n => [n.id, { ...n.position, reverse: n.data.reverse ?? false }]),
      ),
    }),
    [nodes, edges, resultNode],
  );
  const graph = useMemo<Graph>(() => {
    if (!strategySession) return canvasGraph;
    const active = activeStrategyLevel(strategySession, locale);
    return rootStrategyGraph(commitActiveStrategyGraph(
      strategySession,
      canvasGraph,
      selectedId,
      active.viewport,
    ));
  }, [canvasGraph, strategySession, selectedId, locale]);

  const graphSig = useMemo(() => graphSignature(graph), [graph]);
  useEffect(() => {
    if (graph.nodes.length) onGraphChange?.(graph);
  }, [graphSig]);

  const graphRef = useRef(graph);
  graphRef.current = canvasGraph;
  const definitionsRef = useRef(definitions);
  definitionsRef.current = definitions;
  const rootDefinitionsRef = useRef<NodeDefinition[]>([]);
  const strategyCatalogActiveRef = useRef(false);

  const isDirty = useMemo(() => {
    if (!editorLoaded) return false;
    return isGraphDirty(graph, savedBaseline?.graph ?? null, {
      draftName: name,
      savedName: savedBaseline?.name,
    });
  }, [editorLoaded, graph, savedBaseline, name]);

  const semanticSig = useMemo(() => graphSemanticSignature(graph), [graph]);
  const validationKey = useMemo(
    () =>
      JSON.stringify({
        semanticSig,
        index_id: index?.id ?? null,
        generate,
        maxCalls,
        conversation_id: conversation?.id ?? null,
        conversation_revision: conversation?.revision ?? null,
        toolRevision,
        locale,
      }),
    [semanticSig, index?.id, generate, maxCalls, conversation?.id, conversation?.revision, toolRevision, locale],
  );

  const selected = nodes.find(n => n.id === selectedId);
  const strategyCrumbs = strategySession
    ? strategyBreadcrumbs(strategySession, Object.fromEntries(strategySession.levels.flatMap(level => {
        const ownerId = level.ownerNodeId;
        if (!ownerId) return [];
        const parentIndex = strategySession.levels.indexOf(level) - 1;
        const owner = strategySession.levels[parentIndex]?.graph.nodes.find(node => node.id === ownerId);
        const definition = owner && definitions.find(item => item.type === owner.type);
        return [[ownerId, definition?.label ?? ownerId]];
      })))
    : [];
  const strategyOwner = activeStrategyOwner(strategySession);
  const selectedIdRef = useRef(selectedId);
  selectedIdRef.current = selectedId;
  useEffect(() => {
    setNodeIdDraft(selected?.id ?? '');
    setRenameError('');
  }, [selected?.id]);

  const refreshResourceCatalogs = useCallback(async () => {
    try {
      const [skills, endpoints, pythonTools, mcpConnections] = await Promise.all([
        api<AgentResourceCatalogs['skills']>('/api/skills'),
        api<AgentResourceCatalogs['endpoints']>('/api/tools/endpoints'),
        api<AgentResourceCatalogs['pythonTools']>('/api/tools/python'),
        api<AgentResourceCatalogs['mcpConnections']>('/api/mcp/connections'),
      ]);
      setResourceCatalogs({
        skills,
        endpoints,
        pythonTools,
        mcpConnections,
        loading: false,
      });
    } catch (err) {
      setResourceCatalogs(prev => ({
        ...prev,
        loading: false,
        error: err instanceof Error ? err.message : tr('Errore caricamento risorse agente', 'Failed to load agent resources'),
      }));
    }
  }, []);

  useEffect(() => {
    if (!active) return;
    void refreshResourceCatalogs();
  }, [active, toolRevision, refreshResourceCatalogs]);

  const activePlan = planBody === validationKey ? plan : null;
  const validationErrors = useMemo(
    () => normalizePlanValidationErrors(activePlan, validationError),
    [activePlan, validationError],
  );
  const hasValidationErrors = validationErrors.length > 0 || (activePlan !== null && !activePlan.valid);
  const errorNodeIds = useMemo(
    () => new Set(validationErrors.map(e => e.node_id).filter((id): id is string => Boolean(id))),
    [validationErrors],
  );

  const displayedRun =
    !running && lastRun && lastRun.flow && dismissedRunId !== lastRun.run_id ? lastRun : null;
  const displayedRunRef = useRef<Run | null>(null);
  displayedRunRef.current = displayedRun;
  const runOverlayModified = useMemo(
    () => isRunOverlayModified(graph, displayedRun, activePlan, generate),
    [graph, displayedRun, activePlan, generate],
  );

  const projectedNodeStates = useMemo(
    () => projectNodeStates({ nodes, liveEvents, running, displayedRun, plan: activePlan }),
    [nodes, liveEvents, running, displayedRun, activePlan],
  );

  const renderedEdges = useMemo(
    () =>
      projectLiveEdges({
        edges,
        nodeStates: projectedNodeStates,
        running,
        displayedRun,
        plan: activePlan,
        locale,
      }),
    [edges, projectedNodeStates, running, displayedRun, activePlan, locale],
  );
  const disabled = locked || running || saving;
  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;

  const openSettings = useCallback((id: string) => {
    setSelectedId(id);
    setSelectedEdge(null);
    setPanelState(openStudioInspector);
  }, []);

  const inspectNodeArtifacts = useCallback((id: string, nodePath?: string[], configurationPath?: string[]) => {
    if (!id) return;
    const run = displayedRunRef.current;
    const eventPath = nodePath?.length ? nodePath : configurationPath;
    if (eventPath?.length && !run) {
      navigateToNodePath(eventPath, configurationPath);
      return;
    }
    const tracePath = eventPath?.length ? eventPath : run?.trace.some(event => event.node_id === id) ? [id] : null;
    if (tracePath?.length && run) {
      const split = run.graph ? splitStrategyTracePath(run.graph, tracePath, configurationPath) : null;
      setHistoricalNode({
        run,
        path: tracePath,
        revisionPath: configurationPath ?? [...(split?.ownerIds ?? []), id],
        node: resolveRunGraphNode(run.graph, tracePath, configurationPath),
      });
      setSelectedId(id);
      setSelectedEdge(null);
      setArtifactScope(tracePath.slice(0, -1));
      setTraceIteration(split?.iteration ?? null);
      setPanelState(openStudioInspector);
      setArtifactExpanded(true);
      return;
    }
    setHistoricalNode(null);
    setSelectedId(id);
    setSelectedEdge(null);
    setArtifactScope(strategySessionRef.current?.levels.slice(1).map(level => level.ownerNodeId ?? '').filter(Boolean) ?? []);
    setTraceIteration(null);
    setPanelState(openStudioInspector);
    setArtifactExpanded(true);
  }, []);

  const focusNodeOnCanvas = useCallback(
    (nodeId: string) => {
      if (!nodeId) return;
      setSelectedId(nodeId);
      setSelectedEdge(null);
      setPanelState(openStudioInspector);
      setHighlightedErrorNodeId(nodeId);
      const target = nodes.find(n => n.id === nodeId) ?? rf.current?.getNode(nodeId);
      if (target && rf.current) {
        const currentZoom = rf.current.getZoom();
        rf.current.setCenter(target.position.x + 115, target.position.y + 70, {
          zoom: Math.max(currentZoom, 0.85),
          duration: 240,
        });
      }
    },
    [nodes],
  );

  const fitCanvasView = useCallback((targetNodes?: StudioFlowNode[]) => {
    window.setTimeout(() => {
      const rect = canvasRef.current?.getBoundingClientRect();
      if (!rect || rect.width <= 0 || rect.height <= 0) return;
      const list = targetNodes ?? [];
      const focus = list.find(n => ['retrieve', 'graph_retrieve'].includes(n.data.kind)) ?? list[0];
      if (window.innerWidth < 700 && focus) {
        rf.current?.setCenter(focus.position.x + 115, focus.position.y + 80, { zoom: 0.85, duration: 200 });
      } else {
        rf.current?.fitView({ minZoom: window.innerWidth < 700 ? 0.65 : 0.25, padding: 0.16, duration: 220 });
      }
    }, 60);
  }, []);

  const load = useCallback(
    (
      value: Graph,
      catalog: NodeDefinition[],
      options: { historyMode?: 'push' | 'reset' | 'none'; fitView?: boolean } = {},
    ): Graph => {
      const normalized = normalizeGraph(value);
      if (
        normalized.kind !== 'query' ||
        !Array.isArray(normalized.nodes) ||
        !Array.isArray(normalized.edges) ||
        normalized.nodes.length > 64 ||
        normalized.edges.length > 192
      ) {
        throw new Error(tr('Importa un Flowgraph query con massimo 64 nodi e 192 archi.', 'Import a query Flowgraph with at most 64 nodes and 192 edges.'));
      }
      if (normalized.nodes.some(n => !catalog.some(d => d.type === n.type))) {
        throw new Error(tr('Il Flowgraph contiene un tipo di nodo non supportato.', 'Flowgraph contains an unsupported node type.'));
      }

      const positioned = Object.keys(normalized.layout ?? {}).length ? normalized : arranged(normalized);
      const nextNodes: StudioFlowNode[] = positioned.nodes.map((n, i) => {
        const layout = positioned.layout?.[n.id];
        const position =
          layout && Number.isFinite(layout.x) && Number.isFinite(layout.y)
            ? { x: layout.x, y: layout.y }
            : { x: i * 240, y: 60 };
        return {
          id: n.id,
          type: 'studio',
          position,
          deletable: false,
          data: {
            kind: n.type,
            parameters: n.parameters,
            libraryDefinitionId: n.library_definition_id,
            libraryRevisionId: n.library_revision_id,
            librarySourceRevisionId: n.library_source_revision_id,
            definition: effectiveNodeDefinition(catalog.find(d => d.type === n.type)!, n.parameters),
            reverse: layout?.reverse,
          },
        };
      });

      const nextResultNode =
        positioned.result_node ??
        positioned.nodes.find(n => n.type === 'generate')?.id ??
        positioned.nodes.find(n => agentKinds.includes(n.type))?.id ??
        '';
      const canonicalGraph: Graph = {
        ...positioned,
        result_node: nextResultNode || undefined,
      };
      graphRef.current = canonicalGraph;
      const activeSession = strategySessionRef.current;
      if (activeSession) {
        const viewport = rf.current?.getViewport() ?? activeStrategyLevel(activeSession, localeRef.current).viewport;
        const activeSelection = canonicalGraph.nodes.some(node => node.id === selectedIdRef.current)
          ? selectedIdRef.current
          : '';
        setStrategyNavigation(commitActiveStrategyGraph(activeSession, canonicalGraph, activeSelection, viewport));
      }

      setResultNode(nextResultNode);
      setNodes(nextNodes);
      setEdges(
        canonicalGraph.edges.map(e => ({
          id: edgeId(e),
          source: e.source,
          target: e.target,
          sourceHandle: e.source_port,
          targetHandle: e.target_port,
          type: 'smoothstep',
          markerEnd: { type: MarkerType.ArrowClosed, width: 16, height: 16 },
          style: {
            stroke:
              portColors[
                (() => {
                  const sourceNode = canonicalGraph.nodes.find(n => n.id === e.source);
                  const definition = sourceNode && catalog.find(d => d.type === sourceNode.type);
                  return sourceNode && definition
                    ? effectiveNodeDefinition(definition, sourceNode.parameters).outputs[e.source_port] ?? ''
                    : '';
                })()
              ] ?? '#a0b4ae',
            strokeWidth: 1.6,
          },
        })),
      );
      setSelectedId(prev => (canonicalGraph.nodes.some(n => n.id === prev) ? prev : ''));
      setSelectedEdge(null);
      setError('');

      const historyMode = options.historyMode ?? 'none';
      if (historyMode === 'reset') {
        historyRef.current?.reset(canonicalGraph);
      } else if (historyMode === 'push') {
        historyRef.current?.pushSnapshot(canonicalGraph);
      }

      if (options.fitView) {
        fitCanvasView(nextNodes);
      }

      return canonicalGraph;
    },
    [setNodes, setEdges, fitCanvasView, setStrategyNavigation],
  );

  const indexSummaryMap = useMemo(() => {
    const map = new Map<string, { id: string; name?: string; documents: number; chunks: number; strategy: string; chunkTokens: number }>();
    const entries: StudioIndex[] = [];
    if (index) entries.push(index);
    for (const item of Object.values(indexDetails)) {
      if (item) entries.push(item);
    }
    for (const item of entries) {
      if (!map.has(item.id)) {
        map.set(item.id, {
          id: item.id,
          name: item.name,
          documents: item.documents,
          chunks: item.chunks,
          strategy: chunkingLabel(item.chunk_config.strategy, locale),
          chunkTokens: item.chunk_config.max_tokens,
        });
      }
    }
    return map;
  }, [index, indexDetails, locale]);

  const renderedNodes: StudioFlowNode[] = useMemo(
    () =>
      nodes.map(n => {
        const projected = projectedNodeStates[n.id];
        const pinned = !!n.data.parameters.index_id;
        const targetIndexId = String(n.data.parameters.index_id ?? index?.id ?? '');
        const baseSummary = n.data.kind === 'index_ref' && targetIndexId ? indexSummaryMap.get(targetIndexId) : undefined;
        const isAgentNode = agentKinds.includes(n.data.kind);
        const configBadges = isAgentNode
          ? summarizeAgentBadges(
              { ...n.data.definition.defaults, ...n.data.parameters },
              collectConnectedToolNodes(canvasGraph, n.id),
              locale,
            )
          : undefined;
        return {
          ...n,
          selected: n.id === selectedId,
          data: {
            ...n.data,
            status: projected?.status,
            order: projected?.order,
            reason: projected?.reason,
            duration: projected?.duration,
            step: projected?.step,
            iteration: projected?.iteration,
            maxIterations: projected?.maxIterations,
            activeTool: projected?.activeTool,
            operation: projected?.operation,
            route: projected?.route,
            hasError: errorNodeIds.has(n.id) || highlightedErrorNodeId === n.id,
            disabled,
            connectingPort,
            indexSummary: baseSummary
              ? { ...baseSummary, pinned, mismatch: pinned && Boolean(index?.id) && targetIndexId !== index?.id }
              : undefined,
            configBadges,
            onSettings: openSettings,
          },
        };
      }),
    [
      nodes,
      graph,
      projectedNodeStates,
      errorNodeIds,
      highlightedErrorNodeId,
      selectedId,
      disabled,
      connectingPort,
      indexSummaryMap,
      index?.id,
      openSettings,
      locale,
    ],
  );

  const referencedIndexes = JSON.stringify(
    nodes
      .filter(n => n.data.kind === 'index_ref')
      .map(n => String(n.data.parameters.index_id ?? index?.id ?? ''))
      .filter(Boolean),
  );

  useEffect(() => {
    let cancelled = false;
    api<{ versions: typeof indexVersions }>('/api/indexes')
      .then(v => {
        if (!cancelled) setIndexVersions(v.versions);
      })
      .catch(e => setError(e.message));
    const ids = [...new Set(JSON.parse(referencedIndexes) as string[])];
    Promise.allSettled(ids.map(id => api<StudioIndex>(`/api/indexes/${id}`)))
      .then(results => {
        if (cancelled) return;
        const fulfilled = results
          .filter((r): r is PromiseFulfilledResult<StudioIndex> => r.status === 'fulfilled')
          .map(r => r.value);
        if (fulfilled.length > 0) {
          setIndexDetails(previous => ({
            ...previous,
            ...Object.fromEntries(fulfilled.map(v => [v.id, v])),
          }));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [referencedIndexes, indexUpdate?.revision, indexesRevision, active]);

  useEffect(() => {
    if (!indexUpdate) return;
    const nextGraph: Graph = {
      ...graphRef.current,
      nodes: graphRef.current.nodes.map(n =>
        n.id === indexUpdate.nodeId
          ? { ...n, parameters: { ...n.parameters, index_id: indexUpdate.indexId } }
          : n,
      ),
    };
    load(nextGraph, definitionsRef.current, { historyMode: 'push' });
    setMessage(tr('Nuova versione collegata a questo nodo indice. Gli altri indici mantengono le loro impostazioni.', 'New version linked to this index node. Other index nodes keep their settings.'));
  }, [indexUpdate?.revision, load]);

  useEffect(() => {
    if (!incomingGraph || !definitions.length) return;
    load(incomingGraph.graph, definitions, { historyMode: 'push', fitView: true });
    setName(incomingGraph.name);
    api<GraphVersion[]>('/api/graphs')
      .then(list => {
        list.forEach(v => knownVersionIdsRef.current.add(v.id));
        versionsSignatureRef.current = list.map(v => `${v.id}:${v.name}`).join('|');
        setVersions(list);
      })
      .catch(e => setError(e.message));
  }, [incomingGraph?.revision, definitions.length, load]);

  useEffect(() => {
    if (!editorLoaded || disabled) return;
    let active = true;
    const syncExternalGraphs = () => {
      if (!active || document.visibilityState !== 'visible' || strategySessionRef.current) return;
      api<GraphVersion[]>('/api/graphs')
        .then(latest => {
          if (!active) return;
          const signature = latest.map(v => `${v.id}:${v.name}`).join('|');
          const unseen = latest.filter(v => !knownVersionIdsRef.current.has(v.id));
          if (unseen.length > 0) {
            latest.forEach(v => knownVersionIdsRef.current.add(v.id));
            versionsSignatureRef.current = signature;
            setVersions(latest);
            setGraphsRevision(r => r + 1);
            setExternalGraphNotice(unseen[0]);
            return;
          }
          if (signature !== versionsSignatureRef.current) {
            latest.forEach(v => knownVersionIdsRef.current.add(v.id));
            versionsSignatureRef.current = signature;
            setVersions(latest);
            setGraphsRevision(r => r + 1);
          }
        })
        .catch(() => {});
    };
    const timer = window.setInterval(syncExternalGraphs, 5000);
    window.addEventListener('focus', syncExternalGraphs);
    return () => {
      active = false;
      window.clearInterval(timer);
      window.removeEventListener('focus', syncExternalGraphs);
    };
  }, [editorLoaded, disabled]);

  useEffect(() => {
    let cancelled = false;
    setEditorLoaded(false);
    const initialLocale = localeRef.current;
    Promise.all([
      api<{ nodes: NodeDefinition[]; templates: { id: string; label: string }[] }>(
        `/api/graphs/catalog?locale=${initialLocale}`,
      ),
      status.index ? api<Graph>('/api/graphs/template/baseline') : Promise.resolve(emptyGraph),
      api<GraphVersion[]>('/api/graphs'),
      api<{ workspace_id?: string; draft: Record<string, unknown> | null }>('/api/graphs/draft').catch(() => ({
        workspace_id: undefined,
        draft: null,
      })),
    ])
      .then(async ([catalog, base, saved, draftResp]) => {
        if (cancelled) return;
        catalogLocaleRef.current = initialLocale;
        setDefinitions(catalog.nodes);
        rootDefinitionsRef.current = catalog.nodes;
        definitionsRef.current = catalog.nodes;
        setTemplates(catalog.templates);
        saved.forEach(v => knownVersionIdsRef.current.add(v.id));
        versionsSignatureRef.current = saved.map(v => `${v.id}:${v.name}`).join('|');
        setVersions(saved);
        workspaceIdRef.current = draftResp.workspace_id ?? null;
        setLibraryWorkspaceId(draftResp.workspace_id ?? '');

        const isMeaningfulDraft = (d: unknown): d is Record<string, unknown> & { graph: Graph } => {
          if (!d || typeof d !== 'object') return false;
          const obj = d as Record<string, unknown>;
          const g = obj.graph as Graph | undefined;
          if (!g || !Array.isArray(g.nodes)) return false;
          return g.nodes.length > 0 || (typeof obj.question === 'string' && obj.question.trim().length > 0);
        };

        let localStored: unknown = null;
        try {
          localStored = JSON.parse(userStorage.getItem(draftKey) ?? 'null');
        } catch {
          localStored = null;
        }
        const localObj = localStored && typeof localStored === 'object' ? (localStored as Record<string, unknown>) : null;
        const localMatchesWorkspace =
          !draftResp.workspace_id || !localObj?.workspace_id || localObj.workspace_id === draftResp.workspace_id;

        const serverCand = isMeaningfulDraft(draftResp.draft) ? draftResp.draft : null;
        const localCand = localMatchesWorkspace && isMeaningfulDraft(localStored) ? localStored : null;

        let chosenDraft: (Record<string, unknown> & { graph: Graph }) | null = null;
        if (serverCand && localCand) {
          const localTs = typeof localCand.updated_at === 'number' ? localCand.updated_at : null;
          const serverTs = typeof serverCand.updated_at === 'number' ? serverCand.updated_at : 0;
          chosenDraft = localTs === null || localTs >= serverTs ? localCand : serverCand;
        } else {
          chosenDraft = serverCand ?? localCand;
        }

        const defaultName = initialLocale === 'it' ? 'La mia pipeline' : 'My pipeline';
        hydratingDraftRef.current = true;
        syncLocalDraftOnHydrateRef.current = Boolean(localCand && chosenDraft === localCand && !serverCand);

        const normGraph = (g: Graph) => {
          const norm = normalizeGraph(g);
          return Object.keys(norm.layout ?? {}).length ? norm : arranged(norm);
        };

        if (chosenDraft) {
          const draftName =
            typeof chosenDraft.name === 'string' && chosenDraft.name.trim() ? chosenDraft.name : defaultName;
          setName(draftName);
          if (typeof chosenDraft.generate === 'boolean') setGenerate(chosenDraft.generate);
          const draftMaxCalls = chosenDraft.maxCalls ?? chosenDraft.max_calls;
          if (typeof draftMaxCalls === 'number' && Number.isInteger(draftMaxCalls) && draftMaxCalls >= 1 && draftMaxCalls <= 30) {
            setMaxCalls(draftMaxCalls);
          }
          const draftMaxTokens = chosenDraft.maxTokens ?? chosenDraft.max_tokens;
          if (typeof draftMaxTokens === 'number' && Number.isInteger(draftMaxTokens) && draftMaxTokens >= 1000 && draftMaxTokens <= 500000) {
            setMaxTokens(draftMaxTokens);
          }
          if (typeof chosenDraft.question === 'string' && chosenDraft.question.length <= 4000) {
            setQuestion(chosenDraft.question);
          }
          const draftExampleId = chosenDraft.exampleId ?? chosenDraft.example_id;
          if (typeof draftExampleId === 'string') setExampleId(draftExampleId);

          const rawVerId = chosenDraft.selectedVersionId ?? chosenDraft.selected_version_id;
          const verId = typeof rawVerId === 'string' && saved.some(v => v.id === rawVerId) ? rawVerId : '';
          const verDetail = verId
            ? await api<{ name: string; graph: Graph }>(`/api/graphs/${verId}`).catch(() => null)
            : null;
          if (cancelled) return;

          let loadedGraph: Graph;
          let restoredValid = true;
          try {
            loadedGraph = load(chosenDraft.graph, catalog.nodes, { historyMode: 'reset', fitView: true });
          } catch {
            loadedGraph = load(base, catalog.nodes, { historyMode: 'reset', fitView: true });
            restoredValid = false;
          }
          if (restoredValid && verDetail) {
            setSelectedVersionId(verId);
            setSavedBaseline({ graph: normGraph(verDetail.graph), name: verDetail.name });
          } else {
            setSelectedVersionId('');
            setSavedBaseline({ graph: restoredValid ? normGraph(base) : loadedGraph, name: defaultName });
          }
        } else if (saved.length > 0) {
          const latest = await api<{ name: string; graph: Graph }>(`/api/graphs/${saved[0].id}`).catch(() => null);
          if (cancelled) return;
          if (latest) {
            const loadedLatest = load(latest.graph, catalog.nodes, { historyMode: 'reset', fitView: true });
            setName(latest.name);
            setSelectedVersionId(saved[0].id);
            setSavedBaseline({ graph: structuredClone(loadedLatest), name: latest.name });
          } else {
            const fallbackLoaded = load(base, catalog.nodes, { historyMode: 'reset', fitView: true });
            setSelectedVersionId('');
            setSavedBaseline({ graph: fallbackLoaded, name: defaultName });
          }
        } else {
          const initialLoaded = load(base, catalog.nodes, { historyMode: 'reset', fitView: true });
          setSelectedVersionId('');
          setSavedBaseline({ graph: initialLoaded, name: defaultName });
        }
        setEditorLoaded(true);
      })
      .catch(e => {
        if (!cancelled) {
          setError(e.message);
          setEditorLoaded(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [loadRevision, status.index?.id, load]);

  useEffect(() => {
    if (!editorLoaded || catalogLocaleRef.current === locale) return;
    let cancelled = false;
    api<{ nodes: NodeDefinition[]; templates: { id: string; label: string }[] }>(
      `/api/graphs/catalog?locale=${locale}${strategyCatalogActiveRef.current ? '&scope=strategy' : ''}`,
    )
      .then(catalog => {
        if (cancelled) return;
        catalogLocaleRef.current = locale;
        setDefinitions(catalog.nodes);
        if (strategyCatalogActiveRef.current) definitionsRef.current = catalog.nodes;
        else {
          rootDefinitionsRef.current = catalog.nodes;
          definitionsRef.current = catalog.nodes;
        }
        setTemplates(catalog.templates);
        const byType = new Map(catalog.nodes.map(d => [d.type, d]));
        setNodes(prev =>
          prev.map(node => {
            const nextDef = byType.get(node.data.kind);
            return nextDef
              ? {
                  ...node,
                  data: {
                    ...node.data,
                    definition: effectiveNodeDefinition(nextDef, node.data.parameters),
                  },
                }
              : node;
          }),
        );
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [locale, editorLoaded, setNodes]);

  useEffect(() => {
    if (!editorLoaded) return;
    if (graph.nodes.length === 0 && !question.trim()) return;
    const now = Date.now();
    try {
      userStorage.setItem(
        draftKey,
        JSON.stringify({
          workspace_id: workspaceIdRef.current,
          name,
          graph,
          selectedVersionId: selectedVersionId || null,
          generate,
          maxCalls,
          maxTokens,
          question,
          exampleId,
          updated_at: now,
        }),
      );
    } catch {
      /* Salvataggio server disponibile anche senza userStorage. */
    }
    if (hydratingDraftRef.current) {
      hydratingDraftRef.current = false;
      const shouldSyncLocal = syncLocalDraftOnHydrateRef.current;
      syncLocalDraftOnHydrateRef.current = false;
      if (!shouldSyncLocal) return;
    }
    if (draftSaveTimerRef.current !== null) window.clearTimeout(draftSaveTimerRef.current);
    draftSaveTimerRef.current = window.setTimeout(() => {
      draftSaveTimerRef.current = null;
      api
        .put('/api/graphs/draft', {
          name,
          graph,
          selected_version_id: selectedVersionId || null,
          generate,
          max_calls: maxCalls,
          max_tokens: maxTokens,
          question,
          example_id: exampleId,
          updated_at: now,
        })
        .catch(() => {});
    }, 300);
    return () => {
      if (draftSaveTimerRef.current !== null) {
        window.clearTimeout(draftSaveTimerRef.current);
        draftSaveTimerRef.current = null;
      }
    };
  }, [editorLoaded, graph, name, selectedVersionId, generate, maxCalls, maxTokens, question, exampleId]);

  useEffect(() => {
    if (!nodes.length) {
      setPlan(null);
      setPlanBody('');
      setValidationError(null);
      setHighlightedErrorNodeId(null);
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setValidationError(null);
    const payload = {
      graph,
      index_id: index?.id ?? null,
      generate,
      max_api_calls: maxCalls,
      conversation_id: conversation?.id ?? null,
      conversation_revision: conversation?.revision ?? null,
      locale,
    };
    const timer = window.setTimeout(() => {
      api<GraphPlan>('/api/graphs/validate', payload, { signal: controller.signal })
        .then(value => {
          if (!cancelled) {
            setPlan(value);
            setPlanBody(validationKey);
            setHighlightedErrorNodeId(prev =>
              prev && value.errors?.some(err => err.node_id === prev) ? prev : null,
            );
          }
        })
        .catch(e => {
          if (!cancelled && !(e instanceof Error && e.name === 'AbortError')) {
            setPlan(null);
            setValidationError(e);
            setPlanBody(validationKey);
          }
        });
    }, 350);
    return () => {
      cancelled = true;
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [validationKey, nodes.length, index?.id, generate, maxCalls, conversation?.id, conversation?.revision, locale]);

  const artifactRun = historicalNode?.run ?? displayedRun;
  useEffect(() => {
    setArtifacts(null);
    if (!artifactRun || !selectedId || !artifactRun.trace.some(e => e.node_id === selectedId)) return;
    let cancelled = false;
    const scope = artifactScope.map(value => `scope=${encodeURIComponent(value)}`).join('&');
    const query = scope ? `?${scope}` : '';
    api<ArtifactView>(`/api/runs/${artifactRun.run_id}/nodes/${encodeURIComponent(selectedId)}${query}`)
      .then(data => {
        if (!cancelled) setArtifacts(data);
      })
      .catch(e => {
        if (!cancelled) setError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [artifactRun?.run_id, selectedId, artifactScope]);

  const handleUndo = useCallback(() => {
    if (disabled) return;
    const previous = historyRef.current?.undo();
    if (previous) {
      load(previous, definitionsRef.current, { historyMode: 'none', fitView: false });
    }
  }, [disabled, load]);

  const handleRedo = useCallback(() => {
    if (disabled) return;
    const next = historyRef.current?.redo();
    if (next) {
      load(next, definitionsRef.current, { historyMode: 'none', fitView: false });
    }
  }, [disabled, load]);

  const duplicate = useCallback(
    (id: string) => {
      if (disabled) return;
      const current = graphRef.current;
      if (current.nodes.length >= 64) {
        setError(tr('Limite di 64 nodi raggiunto.', 'Limit of 64 nodes reached.'));
        return;
      }
      const next = duplicateNode(current, id, index?.id ?? '');
      if (next.edges.length > 192) {
        setError(tr('Limite di 192 collegamenti raggiunto.', 'Limit of 192 connections reached.'));
        return;
      }
      load(next, definitionsRef.current, { historyMode: 'push', fitView: false });
      const copyId = next.nodes[next.nodes.length - 1]?.id ?? '';
      setSelectedId(copyId);
      setPanelState(openStudioInspector);
    },
    [disabled, index?.id, load],
  );

  const remove = useCallback(
    (id: string) => {
      if (disabled) return;
      const current = graphRef.current;
      const next = removeNodeWithAutoSplice(current, id, definitionsRef.current);
      load(next, definitionsRef.current, { historyMode: 'push', fitView: false });
      if (selectedId === id) {
        setSelectedId('');
        setPanelState(closeStudioInspector);
      }
    },
    [disabled, load, selectedId],
  );

  const deleteSelectedEdge = useCallback(() => {
    if (!selectedEdge || disabled) return;
    const edgeToDelete = selectedEdge;
    setSelectedEdge(null);
    setPanelState(closeStudioInspector);
    const next: Graph = {
      ...graphRef.current,
      edges: graphRef.current.edges.filter(e => edgeId(e) !== edgeToDelete),
    };
    load(next, definitionsRef.current, { historyMode: 'push', fitView: false });
  }, [selectedEdge, disabled, load]);

  const getViewportCenterFlowPosition = useCallback((): { x: number; y: number } => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (rect && rf.current) {
      const center = rf.current.screenToFlowPosition({
        x: rect.left + rect.width / 2,
        y: rect.top + rect.height / 2,
      });
      const base = { x: Math.round(center.x - 115), y: Math.round(center.y - 68) };
      let offset = 0;
      while (
        Object.values(graphRef.current.layout).some(
          pos => Math.abs(pos.x - (base.x + offset)) < 28 && Math.abs(pos.y - (base.y + offset)) < 28,
        )
      ) {
        offset += 36;
      }
      return { x: base.x + offset, y: base.y + offset };
    }
    return { x: 120, y: 120 };
  }, []);

  const addAtPosition = useCallback(
    (kind: string, position?: { x: number; y: number }, allowAutoWire = false) => {
      if (disabled) return;
      if (['condition', 'repeat'].includes(kind) && !strategySessionRef.current) return;
      const current = graphRef.current;
      if (current.nodes.length >= 64) {
        setError(tr('Limite di 64 nodi raggiunto.', 'Limit of 64 nodes reached.'));
        return;
      }
      const definition = definitionsRef.current.find(d => d.type === kind);
      if (!definition) return;

      const targetPos = position ?? getViewportCenterFlowPosition();

      if (
        allowAutoWire &&
        ['rewrite', 'multi_query', 'hyde', 'graph_agent', 'mmr', 'rerank'].includes(kind) &&
        !current.nodes.some(n => n.type === kind)
      ) {
        try {
          const inserted = insertOptional(current, kind, definition, localeRef.current);
          const nextLayout = Object.keys(current.layout).length
            ? { ...current.layout, [kind]: { ...targetPos } }
            : inserted.layout;
          const next = { ...inserted, layout: nextLayout };
          load(next, definitionsRef.current, { historyMode: 'push', fitView: false });
          setSelectedId(kind);
          rememberStrategySelection(kind);
          setSelectedEdge(null);
          setPanelState(openStudioInspector);
          return;
        } catch {
          /* Complete partially edited graphs using manual connections. */
        }
      }

      const id = uniqueNodeId(current, kind);
      const next: Graph = {
        ...current,
        nodes: [...current.nodes, { id, type: kind, parameters: structuredClone(definition.defaults) }],
        layout: { ...current.layout, [id]: { x: Math.round(targetPos.x), y: Math.round(targetPos.y) } },
      };
      load(next, definitionsRef.current, { historyMode: 'push', fitView: false });
      setSelectedId(id);
      rememberStrategySelection(id);
      setSelectedEdge(null);
      setPanelState(openStudioInspector);
    },
    [disabled, getViewportCenterFlowPosition, load],
  );

  const add = useCallback((kind: string) => addAtPosition(kind, undefined, true), [addAtPosition]);

  const addOrConnectQuestionNode = useCallback(() => {
    if (disabled || strategySessionRef.current) return;
    const current = graphRef.current;
    if (!current.nodes.some(n => n.type === 'query') && current.nodes.length >= 64) {
      setError(tr('Limite di 64 nodi raggiunto.', 'Limit of 64 nodes reached.'));
      return;
    }
    const { graph: next, created, connectedTargets } = insertQuestionNode(
      current,
      definitionsRef.current,
      getViewportCenterFlowPosition(),
    );
    if (!created && connectedTargets.length === 0) {
      setMessage(
        tr(
          'Il nodo Domanda è già sul canvas: collegalo manualmente alla porta query di un nodo.',
          'A Question node is already on the canvas: connect it manually to a node’s query port.',
        ),
      );
      return;
    }
    load(next, definitionsRef.current, { historyMode: 'push', fitView: false });
    setError('');
    if (created && connectedTargets.length > 0) {
      setMessage(
        tr(
          'Nodo Domanda aggiunto e collegato automaticamente.',
          'Question node added and connected automatically.',
        ),
      );
    } else if (created) {
      setMessage(
        tr(
          'Nodo Domanda aggiunto: collegalo alla porta query del nodo di destinazione.',
          'Question node added: connect it to your target node’s query port.',
        ),
      );
    } else {
      setMessage(
        tr(
          'Nodo Domanda collegato automaticamente alle porte query libere.',
          'Question node connected automatically to available query ports.',
        ),
      );
    }
  }, [disabled, getViewportCenterFlowPosition, load, tr]);

  function currentCanvasViewport(): GraphViewport {
    return rf.current?.getViewport() ?? strategySessionRef.current?.levels.at(-1)?.viewport ?? { x: 0, y: 0, zoom: 1 };
  }

  function rememberStrategySelection(nodeId: string) {
    const session = strategySessionRef.current;
    if (!session) return;
    setStrategyNavigation(commitActiveStrategyGraph(
      session, graphRef.current, nodeId, currentCanvasViewport(),
    ));
  }

  function rememberStrategyViewport(viewport: GraphViewport) {
    const session = strategySessionRef.current;
    if (!session) return;
    setStrategyNavigation(commitActiveStrategyGraph(
      session, graphRef.current, selectedIdRef.current, viewport,
    ));
  }

  async function enterStrategyEditor(nodeId: string) {
    if (disabled) return;
    const viewport = currentCanvasViewport();
    const current = strategySessionRef.current
      ? commitActiveStrategyGraph(
          strategySessionRef.current, graphRef.current, selectedIdRef.current, viewport,
        )
      : createStrategySession(graphRef.current, nodeId, viewport, strategyCacheRef.current);
    try {
      const next = enterStrategy(current, nodeId, viewport, localeRef.current);
      const catalog = await api<{ nodes: NodeDefinition[] }>(`/api/graphs/catalog?locale=${localeRef.current}&scope=strategy`);
      if (disabledRef.current || selectedIdRef.current !== nodeId) return;
      strategyCatalogActiveRef.current = true;
      definitionsRef.current = catalog.nodes;
      setDefinitions(catalog.nodes);
      setStrategyNavigation(next);
      const level = activeStrategyLevel(next, localeRef.current);
      activateHistory(strategyHistoryKey(next), level.graph);
      setSelectedId('');
      setSelectedEdge(null);
      setPanelState(openStudioInspector);
      load(level.graph, catalog.nodes, { historyMode: 'none', fitView: false });
      window.requestAnimationFrame(() => {
        rf.current?.setViewport(level.viewport, { duration: 0 });
      });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }

  async function returnToStrategyLevel(targetLevel: number) {
    const current = strategySessionRef.current;
    if (!current || targetLevel < 0 || targetLevel >= current.levels.length - 1) return;
    setTraceIteration(null);
    let next = commitActiveStrategyGraph(
      current, graphRef.current, selectedIdRef.current, currentCanvasViewport(),
    );
    historyRef.current?.commitPending(false);
    while (next.levels.length - 1 > targetLevel) {
      next = leaveStrategy(next) ?? next;
      const parent = activeStrategyLevel(next, localeRef.current);
      activateHistory(strategyHistoryKey(next), parent.graph);
      historyRef.current?.pushSnapshot(parent.graph);
    }
    const target = activeStrategyLevel(next, localeRef.current);
    const exitingToRoot = targetLevel === 0;
    let catalog = definitionsRef.current;
    if (exitingToRoot) {
      try {
        catalog = rootDefinitionsRef.current.length
          ? rootDefinitionsRef.current
          : (await api<{ nodes: NodeDefinition[] }>(`/api/graphs/catalog?locale=${localeRef.current}`)).nodes;
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : String(cause));
        return;
      }
      strategyCatalogActiveRef.current = false;
      definitionsRef.current = catalog;
      setDefinitions(catalog);
    }
    if (exitingToRoot) {
      strategyCacheRef.current = next.cachedLevels;
      setStrategyNavigation(null);
      activateHistory('root', target.graph);
    } else {
      next = commitActiveStrategyGraph(next, target.graph, target.selectedNodeId, target.viewport);
      setStrategyNavigation(next);
      activateHistory(strategyHistoryKey(next), target.graph);
    }
    load(target.graph, catalog, { historyMode: 'none', fitView: false });
    setSelectedId(target.selectedNodeId);
    setSelectedEdge(null);
    setPanelState(target.selectedNodeId ? openStudioInspector : closeStudioInspector);
    if (!exitingToRoot) {
      setStrategyNavigation(commitActiveStrategyGraph(next, target.graph, target.selectedNodeId, target.viewport));
    }
    window.requestAnimationFrame(() => {
      rf.current?.setViewport(target.viewport, { duration: 0 });
    });
  }

  async function navigateToNodePath(path: string[], configurationPath?: string[]) {
    const nodeId = path.at(-1);
    if (!nodeId) return;
    const active = strategySessionRef.current;
    const committed = active
      ? commitActiveStrategyGraph(active, graphRef.current, selectedIdRef.current, currentCanvasViewport())
      : null;
    const rootGraph = committed ? rootStrategyGraph(committed) : graphRef.current;
    const rootLevel = committed?.levels[0];
    const viewport = rootLevel?.viewport ?? currentCanvasViewport();
    const cached = committed?.cachedLevels ?? strategyCacheRef.current;
    const tracePath = splitStrategyTracePath(rootGraph, path, configurationPath);
    const ancestors = tracePath.ownerIds;
    try {
      const catalog = ancestors.length
        ? (await api<{ nodes: NodeDefinition[] }>(`/api/graphs/catalog?locale=${localeRef.current}&scope=strategy`)).nodes
        : rootDefinitionsRef.current.length
          ? rootDefinitionsRef.current
          : (await api<{ nodes: NodeDefinition[] }>(`/api/graphs/catalog?locale=${localeRef.current}`)).nodes;
      strategyCatalogActiveRef.current = ancestors.length > 0;
      definitionsRef.current = catalog;
      setDefinitions(catalog);
      let nested: StrategyEditorSession | null = null;
      if (ancestors.length) {
        nested = createStrategySession(rootGraph, rootLevel?.selectedNodeId ?? selectedIdRef.current, viewport, cached);
        for (const ownerId of ancestors) nested = enterStrategy(nested, ownerId, activeStrategyLevel(nested, localeRef.current).viewport, localeRef.current);
        nested = commitActiveStrategyGraph(
          nested,
          activeStrategyLevel(nested, localeRef.current).graph,
          nodeId,
          activeStrategyLevel(nested, localeRef.current).viewport,
        );
        setStrategyNavigation(nested);
        const level = activeStrategyLevel(nested, localeRef.current);
        activateHistory(strategyHistoryKey(nested), level.graph);
        load(level.graph, catalog, { historyMode: 'none', fitView: false });
      } else {
        setStrategyNavigation(null);
        activateHistory('root', rootGraph);
        load(rootGraph, catalog, { historyMode: 'none', fitView: false });
      }
      setSelectedId(nodeId);
      setSelectedEdge(null);
      setArtifactScope(tracePath.artifactScopes);
      setTraceIteration(tracePath.iteration);
      setPanelState(openStudioInspector);
      setArtifactExpanded(true);
      setHighlightedErrorNodeId(nodeId);
      window.requestAnimationFrame(() => {
        const target = rf.current?.getNode(nodeId);
        if (target) {
          const zoom = Math.max(rf.current?.getZoom() ?? 1, 0.85);
          rf.current?.setCenter(target.position.x + 115, target.position.y + 70, { zoom, duration: 240 });
        }
      });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }

  function focusPlanError(error: { node_id: string | null } & { node_path?: string[] }) {
    if (error.node_path?.length) navigateToNodePath(error.node_path, error.node_path);
    else if (error.node_id) focusNodeOnCanvas(error.node_id);
  }

  function changeStrategyOwnerParam(key: string, value: unknown) {
    const current = strategySessionRef.current;
    const owner = activeStrategyOwner(current);
    if (!current || !owner || JSON.stringify(owner.parameters[key]) === JSON.stringify(value)) return;
    const levels = current.levels.map(level => ({ ...level, graph: { ...level.graph } }));
    const parent = levels.at(-2)!;
    parent.graph = {
      ...parent.graph,
      nodes: parent.graph.nodes.map(node => node.id === owner.id
        ? detachLibraryRevision({ ...node, parameters: { ...node.parameters, [key]: value } })
        : node),
    };
    const next = commitActiveStrategyGraph(
      { ...current, levels }, graphRef.current, selectedIdRef.current, currentCanvasViewport(),
    );
    setStrategyNavigation(next);
    const parentLevels = next.levels.slice(0, -1);
    const parentKey = parentLevels.length <= 1
      ? 'root'
      : `strategy:${parentLevels.slice(1).map(level => level.ownerNodeId ?? '').join('/')}`;
    historyManagersRef.current.get(parentKey)?.pushSnapshot(next.levels.at(-2)!.graph);
  }

  const addSavedDefinition = useCallback(async (identifier: string, position?: { x: number; y: number }) => {
    if (disabled) return;
    try {
      const saved = await loadNodeDefinition(identifier);
      if (!definitionsRef.current.some(definition => definition.type === saved.node_type)) {
        setError(tr('Il tipo di questo agente non è disponibile in questo workspace.', 'This agent type is not available in this workspace.'));
        return;
      }
      const current = graphRef.current;
      const id = uniqueNodeId(current, saved.node_type);
      const target = position ?? getViewportCenterFlowPosition();
      const next: Graph = {
        ...current,
        nodes: [...current.nodes, {
          id,
          type: saved.node_type,
          parameters: structuredClone(saved.parameters),
          library_definition_id: saved.definition_id,
          library_revision_id: saved.id,
        }],
        layout: { ...current.layout, [id]: { x: Math.round(target.x), y: Math.round(target.y) } },
      };
      if (next.nodes.length > 64) {
        setError(tr('Limite di 64 nodi raggiunto.', 'Limit of 64 nodes reached.'));
        return;
      }
      load(next, definitionsRef.current, { historyMode: 'push', fitView: false });
      setSelectedId(id);
      rememberStrategySelection(id);
      setSelectedEdge(null);
      setPanelState(openStudioInspector);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }, [disabled, getViewportCenterFlowPosition, load, tr]);

  async function pinSelectedDefinition(nodeId: string, saved: SavedNodeDefinition) {
    try {
      setSavedDefinitions(await listNodeDefinitions());
    } catch {
      /* The saved revision is available through the API on the next palette refresh. */
    }
    if (disabledRef.current || selectedIdRef.current !== nodeId) return;
    const currentNode = graphRef.current.nodes.find(node => node.id === nodeId);
    if (currentNode?.library_revision_id || currentNode?.library_source_revision_id) {
      setMessage(tr(
        'Nuova revisione pubblicata. Adottala esplicitamente per aggiornare questa istanza.',
        'New revision published. Adopt it explicitly to update this instance.',
      ));
      return;
    }
    const next: Graph = {
      ...graphRef.current,
      nodes: graphRef.current.nodes.map(node => node.id === nodeId
        ? {
            ...node,
            parameters: structuredClone(saved.parameters),
            library_definition_id: saved.definition_id,
            library_revision_id: saved.id,
            library_source_revision_id: undefined,
          }
        : node),
    };
    load(next, definitionsRef.current, { historyMode: 'push', fitView: false });
    setMessage(tr('Nodo salvato come revisione immutabile nella libreria.', 'Node saved as an immutable library revision.'));
  }

  async function adoptNodeRevision(nodeId: string, revisionId: string): Promise<string[]> {
    const node = graphRef.current.nodes.find(item => item.id === nodeId);
    const scope = strategyHistoryKey(strategySessionRef.current);
    if (!node || disabledRef.current) {
      return [tr('Nodo non disponibile.', 'Node is unavailable.')];
    }
    const sourceRevisionId = node.library_revision_id ?? node.library_source_revision_id;
    const source = sourceRevisionId ? await loadNodeDefinition(sourceRevisionId) : undefined;
    const definitionId = node.library_definition_id ?? source?.definition_id;
    if (!definitionId) return [tr('Definizione di origine non disponibile.', 'Source definition is unavailable.')];
    const saved = await loadNodeDefinition(revisionId);
    if (saved.definition_id !== definitionId || saved.node_type !== node.type) {
      return [tr('La revisione non appartiene a questo nodo.', 'Revision does not belong to this node.')];
    }
    const graph = graphRef.current;
    const session = strategySessionRef.current;
    const currentNode = graph.nodes.find(item => item.id === nodeId);
    if (disabledRef.current || selectedIdRef.current !== nodeId || !currentNode ||
        scope !== strategyHistoryKey(session) || currentNode.parameters !== node.parameters ||
        currentNode.library_definition_id !== node.library_definition_id || currentNode.library_revision_id !== node.library_revision_id ||
        currentNode.library_source_revision_id !== node.library_source_revision_id) {
      return [tr('Il nodo è cambiato durante il caricamento.', 'The node changed while loading the revision.')];
    }
    const owner = activeStrategyOwner(session);
    const catalog = definitionsRef.current;
    const base = catalog.find(definition => definition.type === node.type);
    if (!base) return [tr('Tipo di nodo non disponibile.', 'Node type is unavailable.')];
    let preservedBindings: unknown;
    if (node.type === 'python' || node.type === 'http') {
      const currentBindings = node.parameters.bindings;
      const originalBindings = source?.parameters.bindings;
      if (JSON.stringify(currentBindings ?? {}) !== JSON.stringify(originalBindings ?? {})) {
        const bindingProblems = actionBindingProblems(
          graph,
          nodeId,
          currentBindings,
          base,
          strategyOwnerInputPorts(owner),
        );
        const bindingNames = Object.keys(
          currentBindings && typeof currentBindings === 'object' && !Array.isArray(currentBindings)
            ? currentBindings as Record<string, unknown>
            : {},
        ).sort();
        const candidateNames = Object.keys(
          saved.parameters.bindings && typeof saved.parameters.bindings === 'object'
            ? saved.parameters.bindings as Record<string, unknown>
            : {},
        ).sort();
        if (bindingProblems.length || (node.type === 'python' && JSON.stringify(bindingNames) !== JSON.stringify(candidateNames))) {
          return [tr(
            'I binding personalizzati non sono compatibili con questa revisione.',
            'The custom bindings are incompatible with this revision.',
          )];
        }
        if (node.type === 'http') {
          const schema = (saved.parameters.endpoint_manifest as { input_schema?: { properties?: Record<string, unknown>; required?: string[]; additionalProperties?: boolean } } | undefined)?.input_schema;
          const properties = schema?.properties ?? {};
          const missing = (schema?.required ?? []).filter(name => !bindingNames.includes(name));
          const unknown = bindingNames.filter(name => !(name in properties));
          if (missing.length || (schema?.additionalProperties === false && unknown.length)) {
            return [tr(
              'I binding personalizzati non corrispondono allo schema HTTP della revisione.',
              'The custom bindings do not match this revision’s HTTP schema.',
            )];
          }
        }
        preservedBindings = structuredClone(currentBindings ?? {});
      }
    }
    const candidate: GraphNode = {
      ...currentNode,
      parameters: {
        ...structuredClone(saved.parameters),
        ...(preservedBindings === undefined ? {} : { bindings: preservedBindings }),
      },
      library_definition_id: saved.definition_id,
      library_revision_id: saved.id,
      library_source_revision_id: undefined,
    };
    const problems = incompatibleRevisionEdges(graph, nodeId, base, candidate.parameters, catalog)
      .map(problem => problem.message);
    if (owner) problems.push(...incompatibleRevisionBindings(owner, candidate, catalog));
    if (problems.length) return problems;
    const next: Graph = {
      ...graph,
      nodes: graph.nodes.map(item => item.id === nodeId ? candidate : item),
    };
    load(next, catalog, { historyMode: 'push', fitView: false });
    setMessage(
      tr(
        `Revisione ${saved.id.slice(0, 8)} adottata per questo nodo.`,
        `Revision ${saved.id.slice(0, 8)} adopted for this node.`,
      ),
    );
    return [];
  }

  const handleCanvasDragOver = useCallback((event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
  }, []);

  const handleCanvasDrop = useCallback(
    (event: DragEvent<HTMLDivElement>) => {
      event.preventDefault();
      if (disabled || !rf.current) return;
      const flow = rf.current;
      const savedId = event.dataTransfer.getData('application/node-library');
      if (savedId) {
        const flowPos = flow.screenToFlowPosition({ x: event.clientX, y: event.clientY });
        void addSavedDefinition(savedId, { x: flowPos.x - 115, y: flowPos.y - 68 });
        return;
      }
      const kind =
        event.dataTransfer.getData('application/reactflow') ||
        event.dataTransfer.getData('text/plain');
      if (!kind) return;
      const flowPos = flow.screenToFlowPosition({ x: event.clientX, y: event.clientY });
      addAtPosition(kind, { x: flowPos.x - 115, y: flowPos.y - 68 }, false);
    },
    [disabled, addAtPosition, addSavedDefinition],
  );

  const validConnection = useCallback(
    (connection: Connection | Edge) => {
      if (!connection.source || !connection.target || connection.source === connection.target) return false;
      const currentNodes = graphRef.current.nodes;
      const source = currentNodes.find(n => n.id === connection.source);
      const target = currentNodes.find(n => n.id === connection.target);
      const sourceBase = source ? definitionsRef.current.find(d => d.type === source.type) : undefined;
      const targetBase = target ? definitionsRef.current.find(d => d.type === target.type) : undefined;
      const sourceDef = source && sourceBase ? effectiveNodeDefinition(sourceBase, source.parameters) : undefined;
      const targetDef = target && targetBase ? effectiveNodeDefinition(targetBase, target.parameters) : undefined;
      const type = sourceDef?.outputs[connection.sourceHandle ?? ''];
      return !!type && compatiblePortTypes(type, targetDef?.inputs[connection.targetHandle ?? ''] ?? '');
    },
    [],
  );

  const connect = useCallback(
    (connection: Connection) => {
      if (disabled || !validConnection(connection)) return;
      const current = graphRef.current;
      const edge: GraphEdge = {
        source: connection.source,
        target: connection.target,
        source_port: connection.sourceHandle ?? '',
        target_port: connection.targetHandle ?? '',
      };
      const next: Graph = {
        ...current,
        edges: [
          ...current.edges.filter(e => !(e.target === edge.target && e.target_port === edge.target_port)),
          edge,
        ],
      };
      if (next.edges.length > 192) {
        setError(tr('Limite di 192 collegamenti raggiunto.', 'Limit of 192 connections reached.'));
        return;
      }
      load(next, definitionsRef.current, { historyMode: 'push', fitView: false });
    },
    [disabled, validConnection, load],
  );

  const handleConnectStart = useCallback(
    (_: unknown, params: OnConnectStartParams) => {
      if (!params.nodeId || !params.handleId || !params.handleType) return;
      const node = graphRef.current.nodes.find(n => n.id === params.nodeId);
      const baseDef = node ? definitionsRef.current.find(d => d.type === node.type) : undefined;
      const def = baseDef && node ? effectiveNodeDefinition(baseDef, node.parameters) : baseDef;
      const portType =
        params.handleType === 'source'
          ? def?.outputs[params.handleId]
          : def?.inputs[params.handleId];
      if (!portType) return;
      setConnectingPort({
        nodeId: params.nodeId,
        handleId: params.handleId,
        handleType: params.handleType,
        portType,
      });
    },
    [],
  );

  const changeParam = useCallback(
    (key: string, value: unknown, debounce = typeof value === 'string' || typeof value === 'number') => {
      if (!selectedId || disabled) return;
      const selectedNode = graphRef.current.nodes.find(node => node.id === selectedId);
      if (!selectedNode || JSON.stringify(selectedNode.parameters[key]) === JSON.stringify(value)) return;
      const actionBindings = key === 'bindings' && (selectedNode.type === 'python' || selectedNode.type === 'http');
      const keepBindingPin = actionBindings && Boolean(selectedNode.library_revision_id || selectedNode.library_source_revision_id);
      if (actionBindings) {
        const definition = definitionsRef.current.find(item => item.type === selectedNode.type);
        if (!definition) return;
        const owner = activeStrategyOwner(strategySessionRef.current);
        const problems = actionBindingProblems(graphRef.current, selectedId, value, definition, strategyOwnerInputPorts(owner));
        if (problems.length) {
          setError(tr('Controlla i binding: ogni campo deve puntare a un ingresso attivo e collegato.', 'Check the bindings: each field must target an active, connected input.'));
          return;
        }
      }
      const edited = { ...selectedNode, parameters: { ...selectedNode.parameters, [key]: value } };
      const updatedNode = keepBindingPin ? edited : detachLibraryRevision(edited);
      const nextGraph: Graph = {
        ...graphRef.current,
        nodes: graphRef.current.nodes.map(node => node.id === selectedId ? updatedNode : node),
      };
      graphRef.current = nextGraph;
      const activeSession = strategySessionRef.current;
      if (activeSession) {
        const viewport = rf.current?.getViewport() ?? activeStrategyLevel(activeSession, localeRef.current).viewport;
        setStrategyNavigation(commitActiveStrategyGraph(activeSession, nextGraph, selectedId, viewport));
      }
      const base = definitionsRef.current.find(definition => definition.type === updatedNode.type);
      setNodes(previous =>
        previous.map(n =>
          n.id === selectedId
            ? {
                ...n,
                data: {
                  ...n.data,
                  parameters: updatedNode.parameters,
                  definition: effectiveNodeDefinition(base ?? n.data.definition, updatedNode.parameters),
                  libraryDefinitionId: updatedNode.library_definition_id,
                  libraryRevisionId: updatedNode.library_revision_id,
                  librarySourceRevisionId: updatedNode.library_source_revision_id,
                },
              }
            : n,
        ),
      );
      historyRef.current?.pushCoalesced(nextGraph, `param:${selectedId}:${key}`, debounce, 400);
    },
    [selectedId, disabled, setNodes, setStrategyNavigation],
  );

  function changeFilter(key: string, value: string) {
    const filters = { ...((selected?.data.parameters.filters ?? {}) as Record<string, string>) };
    if (value) filters[key] = value;
    else delete filters[key];
    changeParam('filters', filters, false);
  }

  function applyNodeRename(rawValue = nodeIdDraft) {
    if (!selected || disabled) return;
    const trimmed = rawValue.trim();
    if (trimmed === selected.id) {
      setNodeIdDraft(selected.id);
      setRenameError('');
      return;
    }
    if (!isValidNodeId(trimmed)) {
      setRenameError(tr('Usa 1-80 caratteri validi: lettere, numeri, "_" o "-".', 'Use 1-80 valid characters: letters, digits, "_" or "-".'));
      return;
    }
    try {
      const next = renameNodeId(graphRef.current, selected.id, trimmed, localeRef.current);
      setRenameError('');
      load(next, definitionsRef.current, { historyMode: 'push', fitView: false });
      setSelectedId(trimmed);
      setMessage(tr(`Nodo rinominato in "${trimmed}".`, `Node renamed to "${trimmed}".`));
    } catch (e) {
      setRenameError((e as Error).message);
    }
  }

  async function chooseTemplate(id: string) {
    if (!id || disabled || strategySessionRef.current) return;
    if (
      isDirty &&
      nodes.length > 0 &&
      !window.confirm(
        tr(
          'Scartare le modifiche non salvate e caricare questo template?',
          'Discard unsaved changes and load this template?',
        ),
      )
    ) {
      return;
    }
    try {
      load(arranged(await api<Graph>(`/api/graphs/template/${id}`)), definitions, {
        historyMode: 'push',
        fitView: true,
      });
      const tplLabel = templates.find(t => t.id === id)?.label;
      if (tplLabel) setName(tplLabel);
      setSelectedVersionId('');
      setSavedBaseline(null);
      setRenamingVersion(false);
      setConfirmDeleteVersion(false);
      setMessage(tr('Template caricato. Puoi modificare nodi, collegamenti e parametri.', 'Template loaded. You can edit nodes, connections, and parameters.'));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const persistDraftNow = useCallback(
    (nextName: string, nextGraph: Graph, nextVersionId: string | null) => {
      const now = Date.now();
      try {
        userStorage.setItem(
          draftKey,
          JSON.stringify({
            workspace_id: workspaceIdRef.current,
            name: nextName,
            graph: nextGraph,
            selectedVersionId: nextVersionId,
            generate,
            maxCalls,
            maxTokens,
            question,
            exampleId,
            updated_at: now,
          }),
        );
      } catch {
        /* ignore localStorage failure */
      }
      api
        .put('/api/graphs/draft', {
          name: nextName,
          graph: nextGraph,
          selected_version_id: nextVersionId,
          generate,
          max_calls: maxCalls,
          max_tokens: maxTokens,
          question,
          example_id: exampleId,
          updated_at: now,
        })
        .catch(() => {});
    },
    [generate, maxCalls, maxTokens, question, exampleId],
  );

  const save = useCallback(async (overrideName?: string) => {
    if (disabled || !nodes.length) return;
    historyRef.current?.commitPending(false);
    const targetName = (overrideName ?? name).trim() || tr('Flowgraph senza nome', 'Untitled Flowgraph');
    setSaving(true);
    setError('');
    try {
      const current = graph;
      const result = await api<{ id: string }>('/api/graphs', { name: targetName, graph: current });
      knownVersionIdsRef.current.add(result.id);
      const updatedVersions = await api<GraphVersion[]>('/api/graphs');
      updatedVersions.forEach(v => knownVersionIdsRef.current.add(v.id));
      versionsSignatureRef.current = updatedVersions.map(v => `${v.id}:${v.name}`).join('|');
      setVersions(updatedVersions);
      setGraphsRevision(v => v + 1);
      setName(targetName);
      setSelectedVersionId(result.id);
      setRenamingVersion(false);
      setConfirmDeleteVersion(false);
      setSaveAsOpen(false);
      setSavedBaseline({ graph: structuredClone(current), name: targetName });
      persistDraftNow(targetName, current, result.id);
      setMessage(
        tr(
          `Canvas salvato come «${targetName}» (${result.id.slice(0, 8)}).`,
          `Canvas saved as «${targetName}» (${result.id.slice(0, 8)}).`,
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }, [disabled, nodes.length, name, persistDraftNow, graph, tr]);

  const createNewCanvas = useCallback(() => {
    if (disabled || strategySessionRef.current) return;
    const freshName = tr('Nuovo canvas', 'New canvas');
    load(emptyGraph, definitions, { historyMode: 'push' });
    setSelectedVersionId('');
    setSavedBaseline(null);
    setRenamingVersion(false);
    setConfirmDeleteVersion(false);
    setConfirmNewCanvas(false);
    setSaveAsOpen(false);
    setName(freshName);
    persistDraftNow(freshName, emptyGraph, '');
    setMessage(tr('Nuovo canvas vuoto creato.', 'New empty canvas created.'));
  }, [disabled, definitions, load, persistDraftNow, tr]);

  async function chooseVersion(id: string) {
    if (strategySessionRef.current) return;
    if (
      id &&
      id !== selectedVersionId &&
      isDirty &&
      nodes.length > 0 &&
      !window.confirm(
        tr(
          'Scartare le modifiche non salvate e caricare la versione selezionata?',
          'Discard unsaved changes and load the selected version?',
        ),
      )
    ) {
      return;
    }
    setSelectedVersionId(id);
    setRenamingVersion(false);
    setConfirmDeleteVersion(false);
    if (!id || disabled) return;
    try {
      const saved = await api<{ name: string; graph: Graph }>(`/api/graphs/${id}`);
      const loaded = load(saved.graph, definitions, { historyMode: 'push', fitView: true });
      setName(saved.name);
      setSavedBaseline({ graph: structuredClone(loaded), name: saved.name });
      persistDraftNow(saved.name, loaded, id);
      setMessage(tr('Versione del Flowgraph caricata.', 'Flowgraph version loaded.'));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function renameSelectedVersion() {
    const clean = renameVersionName.trim();
    if (!selectedVersionId || !clean || disabled) return;
    setSaving(true);
    setError('');
    try {
      const updated = await api<GraphVersion>(`/api/graphs/${selectedVersionId}`, { name: clean }, { method: 'PATCH' });
      setVersions(prev => {
        const next = prev.map(v => (v.id === selectedVersionId ? { ...v, name: updated.name } : v));
        versionsSignatureRef.current = next.map(v => `${v.id}:${v.name}`).join('|');
        return next;
      });
      setGraphsRevision(v => v + 1);
      setName(updated.name);
      setSavedBaseline(prev => (prev ? { ...prev, name: updated.name } : prev));
      persistDraftNow(updated.name, graph, selectedVersionId);
      setRenamingVersion(false);
      setMessage(tr(`Versione rinominata in «${updated.name}».`, `Version renamed to "${updated.name}".`));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function deleteSelectedVersion() {
    if (!selectedVersionId || disabled) return;
    setSaving(true);
    setError('');
    try {
      await api.delete<{ deleted: boolean }>(`/api/graphs/${selectedVersionId}`);
      setVersions(prev => {
        const next = prev.filter(v => v.id !== selectedVersionId);
        versionsSignatureRef.current = next.map(v => `${v.id}:${v.name}`).join('|');
        return next;
      });
      setGraphsRevision(v => v + 1);
      setSelectedVersionId('');
      setSavedBaseline(null);
      setConfirmDeleteVersion(false);
      setRenamingVersion(false);
      setMessage(tr('Versione Flowgraph eliminata.', 'Flowgraph version deleted.'));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }
  async function importFile(file?: File) {
    if (!file) return;
    try {
      if (file.size > 200000) {
        throw new Error(tr('Il JSON deve essere più piccolo di 200 KB.', 'JSON must be smaller than 200 KB.'));
      }
      const value = JSON.parse(await file.text());
      load(value.graph ?? value, definitions, { historyMode: 'push', fitView: true });
      setMessage(
        tr(
          'Flowgraph importato. Controlla la validazione prima di eseguirlo.',
          'Flowgraph imported. Check validation before running.',
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    }
    if (upload.current) upload.current.value = '';
  }

  function exportFile() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(graph, null, 2)], { type: 'application/json' }));
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = 'pipeline-query.json';
    anchor.click();
    URL.revokeObjectURL(url);
  }

  const requiresIndex =
    activePlan?.requires_index ??
    nodes.some(n =>
      ['index_ref', 'retrieve', 'graph_retrieve', 'self_rag', 'graph_agent', 'mmr', 'context'].includes(
        n.data.kind,
      ),
    );
  const requiresQuestion = activePlan?.requires_question ?? nodes.some(n => n.data.kind === 'query');
  const hasQuestionNode = nodes.some(n => n.data.kind === 'query');

  const canRunNow =
    (!requiresIndex || Boolean(index)) &&
    (!requiresQuestion || Boolean(question.trim())) &&
    !disabled &&
    !strategySession &&
    Boolean(activePlan?.can_run);
  const runBlockedReason = !nodes.length
    ? tr('Aggiungi almeno un nodo al Flowgraph.', 'Add at least one node to the Flowgraph.')
    : strategySession
      ? tr('Ritorna al Flowgraph principale per eseguire la strategia.', 'Return to the main Flowgraph to run this strategy.')
    : hasValidationErrors
      ? validationErrors[0]?.message ||
        tr('Correggi gli errori di validazione del Flowgraph.', 'Fix Flowgraph validation errors.')
      : requiresIndex && !index
        ? tr(
            'Questa pipeline usa documenti: indicizza almeno un file per eseguire.',
            'This pipeline uses documents: index at least one file to run.',
          )
        : requiresQuestion && !question.trim()
          ? tr('Inserisci una domanda prima di eseguire.', 'Enter a question before running.')
          : activePlan && !activePlan.can_run
            ? activePlan.warnings?.[0] ||
              tr('Pipeline non pronta per l’esecuzione.', 'Pipeline is not ready to run.')
            : '';

  const applyExecutionOutcome = useCallback(
    async (update: ExecutionPollUpdate) => {
      if (!update.result) {
        if (update.status === 'cancelled') {
          setMessage(update.error ?? tr('Esecuzione interrotta dall’utente.', 'Execution stopped by user.'));
          return;
        }
        throw new Error(update.error ?? tr('Esecuzione interrotta senza risultato.', 'Execution aborted with no result.'));
      }
      await onRun(update.result);
      setPanelState(transitionOnRunComplete);
      if (update.result.status === 'cancelled') {
        setMessage(update.result.error ?? tr('Esecuzione interrotta dall’utente.', 'Execution stopped by user.'));
      } else if (!['completed', 'retrieval_only'].includes(update.result.status)) {
        setError(
          update.result.error ??
            tr('Esecuzione non completata. Seleziona il nodo fallito per i dettagli.', 'Execution incomplete. Select the failed node for details.'),
        );
      }
    },
    [onRun],
  );

  const monitorExecution = useCallback(
    async (id: string, initialEvents: LiveEvent[] = []) => {
      executionAbortRef.current?.abort();
      const controller = new AbortController();
      executionAbortRef.current = controller;
      saveActiveExecution(id);
      setExecutionId(id);
      setLiveEvents(initialEvents);
      setRunning(true);
      onBusy(true);
      try {
        const update = await pollExecution(id, {
          initialCursor: initialEvents.length,
          signal: controller.signal,
          onEvents: incoming => setLiveEvents(prev => [...prev, ...incoming]),
          onTransientError: attempt => {
            setMessage(tr(`Connessione temporaneamente persa, riconnessione in corso (tentativo ${attempt})…`, `Connection temporarily lost, reconnecting (attempt ${attempt})…`));
          },
          onRecovered: () => {
            setMessage(tr('Connessione live ripristinata.', 'Live connection restored.'));
          },
        });
        await applyExecutionOutcome(update);
      } catch (e) {
        if (!(e instanceof Error && e.name === 'AbortError')) {
          setError((e as Error).message);
        }
      } finally {
        if (!controller.signal.aborted) {
          setRunning(false);
          onBusy(false);
        }
      }
    },
    [applyExecutionOutcome, onBusy],
  );

  const cancelActiveExecution = useCallback(() => {
    if (!executionId) return;
    api(`/api/executions/${executionId}/cancel`, {})
      .then(() =>
        setMessage(tr('Interruzione richiesta: attendo il completamento dell’azione in corso.', 'Stop requested: waiting for active action to complete.')),
      )
      .catch(e => setError((e as Error).message));
  }, [executionId]);

  const applyExecutionOutcomeRef = useRef(applyExecutionOutcome);
  applyExecutionOutcomeRef.current = applyExecutionOutcome;
  const monitorExecutionRef = useRef(monitorExecution);
  monitorExecutionRef.current = monitorExecution;

  useEffect(() => {
    if (!editorLoaded || reconnectCheckedRef.current) return;
    reconnectCheckedRef.current = true;
    const controller = new AbortController();
    findActiveExecutionId(controller.signal)
      .then(async activeId => {
        if (!activeId || controller.signal.aborted) return;
        const snapshot = await api.get<ExecutionPollUpdate>(
          `/api/executions/${encodeURIComponent(activeId)}?after=0`,
          { signal: controller.signal },
        );
        if (controller.signal.aborted) return;
        if (snapshot.status === 'running') {
          setPanelState(transitionOnRunStart);
          setMessage(tr('Riconnesso all’esecuzione attiva.', 'Reconnected to active execution.'));
          await monitorExecutionRef.current(activeId, snapshot.events);
        } else {
          clearActiveExecution();
          setExecutionId(activeId);
          setLiveEvents(snapshot.events);
          if (snapshot.result) {
            await applyExecutionOutcomeRef.current(snapshot);
          }
        }
      })
      .catch(e => {
        if (e instanceof Error && e.name === 'AbortError') {
          reconnectCheckedRef.current = false;
        } else {
          clearActiveExecution();
        }
      });
    return () => {
      controller.abort();
    };
  }, [editorLoaded]);

  const runExecution = useCallback(async () => {
    if (strategySession) return;
    if (requiresIndex && !index) {
      setError(
        tr(
          'Questo Flowgraph usa documenti: carica e indicizza almeno un documento prima di eseguire.',
          'This Flowgraph uses documents: upload and index at least one document before running.',
        ),
      );
      return;
    }
    if (requiresQuestion && !question.trim()) {
      setError(
        tr(
          'Inserisci una domanda prima di eseguire questo Flowgraph.',
          'Enter a question before running this Flowgraph.',
        ),
      );
      return;
    }
    if (disabled || !activePlan?.can_run) return;
    historyRef.current?.commitPending(false);
    setError('');
    setMessage('');
    setPanelState(transitionOnRunStart);
    try {
      const started = await api<{ id: string }>('/api/executions', {
        question: requiresQuestion ? question.trim() : '',
        benchmark_id: requiresQuestion ? (exampleId || null) : null,
        graph,
        index_id: index?.id ?? null,
        generate,
        max_api_calls: maxCalls,
        max_estimated_tokens: maxTokens,
        conversation_id: conversation?.id ?? null,
        conversation_revision: conversation?.revision ?? null,
      });
      await monitorExecution(started.id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        try {
          const activeId = await findActiveExecutionId();
          if (activeId) {
            const snapshot = await api.get<ExecutionPollUpdate>(
              `/api/executions/${encodeURIComponent(activeId)}?after=0`,
            );
            if (snapshot.status === 'running') {
              setPanelState(transitionOnRunStart);
              setMessage(tr('Un’esecuzione era già in corso: riconnessione automatica attiva.', 'An execution was already running: auto-reconnect active.'));
              await monitorExecution(activeId, snapshot.events);
              return;
            }
            clearActiveExecution();
            if (snapshot.result) {
              await applyExecutionOutcome(snapshot);
              return;
            }
          }
        } catch (reconnectErr) {
          setError((reconnectErr as Error).message);
          return;
        }
      }
      setError((e as Error).message);
    }
  }, [
    index,
    requiresIndex,
    requiresQuestion,
    question,
    disabled,
    strategySession,
    graph,
    activePlan,
    exampleId,
    generate,
    maxCalls,
    maxTokens,
    conversation?.id,
    conversation?.revision,
    monitorExecution,
    applyExecutionOutcome,
    tr,
  ]);

  function execute(event: FormEvent) {
    event.preventDefault();
    void runExecution();
  }

  const closePipelineMenu = useCallback(() => {
    setPipelineMenuOpen(false);
    setRenamingVersion(false);
    setConfirmDeleteVersion(false);
  }, []);

  useEffect(() => {
    if (!pipelineMenuOpen && !saveAsOpen && !confirmNewCanvas) return;
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (pipelineMenuOpen && !pipelineMenuRef.current?.contains(target)) {
        closePipelineMenu();
      }
      if (saveAsOpen && !saveAsRef.current?.contains(target)) {
        setSaveAsOpen(false);
      }
      if (confirmNewCanvas && !newCanvasRef.current?.contains(target)) {
        setConfirmNewCanvas(false);
      }
    };
    window.addEventListener('mousedown', onPointerDown);
    return () => window.removeEventListener('mousedown', onPointerDown);
  }, [pipelineMenuOpen, saveAsOpen, confirmNewCanvas, closePipelineMenu]);

  // Scoped keyboard shortcuts: ONLY active when Flowgraph is active view and focus is not in editable fields or open dialog
  useEffect(() => {
    if (!active) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (document.querySelector('dialog[open], [role="dialog"][aria-modal="true"]')) return;

      if (event.key === 'Escape') {
        if (saveAsOpen) {
          event.preventDefault();
          setSaveAsOpen(false);
          return;
        }
        if (confirmNewCanvas) {
          event.preventDefault();
          setConfirmNewCanvas(false);
          return;
        }
        if (pipelineMenuOpen && !(event.target instanceof HTMLSelectElement)) {
          event.preventDefault();
          closePipelineMenu();
          return;
        }
        if (drawerTab && !(event.target instanceof HTMLSelectElement)) {
          event.preventDefault();
          setPanelState(closeStudioDrawer);
          return;
        }
        if (!isEditableElement(event.target) && (inspectorOpen || selectedEdge)) {
          setPanelState(closeStudioInspector);
          setSelectedEdge(null);
        }
        return;
      }

      if (isEditableElement(event.target)) return;

      const mod = event.metaKey || event.ctrlKey;
      if (mod && !event.altKey) {
        const key = event.key.toLowerCase();
        if (key === 'z' && event.shiftKey) {
          event.preventDefault();
          handleRedo();
          return;
        }
        if (key === 'y' && !event.shiftKey && !event.metaKey) {
          event.preventDefault();
          handleRedo();
          return;
        }
        if (key === 'z' && !event.shiftKey) {
          event.preventDefault();
          handleUndo();
          return;
        }
        if (key === 's') {
          event.preventDefault();
          if (saveAsOpen) {
            void save(saveAsName);
          } else if (selectedVersionId) {
            void save();
          } else if (nodes.length) {
            setSaveAsName(name);
            setSaveAsOpen(true);
          }
          return;
        }
        if (event.key === 'Enter') {
          event.preventDefault();
          if (canRunNow) void runExecution();
          return;
        }
      }

      if (!mod && (event.key === 'Delete' || event.key === 'Backspace')) {
        if (disabled) return;
        if (selectedEdge) {
          event.preventDefault();
          deleteSelectedEdge();
        } else if (selectedId) {
          event.preventDefault();
          remove(selectedId);
        }
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [
    active,
    pipelineMenuOpen,
    saveAsOpen,
    saveAsName,
    selectedVersionId,
    name,
    nodes.length,
    confirmNewCanvas,
    closePipelineMenu,
    drawerTab,
    inspectorOpen,
    selectedEdge,
    selectedId,
    disabled,
    canRunNow,
    handleUndo,
    handleRedo,
    save,
    runExecution,
    deleteSelectedEdge,
    remove,
  ]);

  const value = (key: string) => selected?.data.parameters[key] ?? selected?.data.definition.defaults[key];
  const text = (key: string, label: string, placeholder?: string) => (
    <label>
      {label}
      <input
        disabled={disabled}
        aria-label={label}
        value={String(value(key) ?? '')}
        placeholder={placeholder}
        onChange={e => changeParam(key, e.target.value || null, true)}
      />
    </label>
  );
  const numeric = (key: string, label: string, min: number, max?: number, step = 1, optional = false) => (
    <label>
      {label}
      <input
        disabled={disabled}
        type="number"
        aria-label={label}
        min={min}
        max={max}
        step={step}
        value={value(key) == null ? '' : Number(value(key))}
        placeholder={optional ? tr('Nessun limite', 'No limit') : ''}
        onChange={e => {
          const raw = e.target.value;
          if (raw === '') {
            if (optional) changeParam(key, null, true);
            return;
          }
          const parsed = Number(raw);
          if (Number.isFinite(parsed)) changeParam(key, parsed, true);
        }}
      />
    </label>
  );
  const choice = (key: string, label: string, options: [string, string][]) => (
    <label>
      {label}
      <select
        disabled={disabled}
        aria-label={label}
        value={String(value(key) ?? '')}
        onChange={e => changeParam(key, e.target.value, false)}
      >
        {options.map(([id, optLabel]) => (
          <option key={id} value={id}>
            {optLabel}
          </option>
        ))}
      </select>
    </label>
  );

  const kind = selected?.data.kind;
  const selectedIndex =
    selected && kind === 'index_ref'
      ? indexDetails[String(selected.data.parameters.index_id ?? index?.id ?? '')] ??
        (selected.data.parameters.index_id ? null : index)
      : null;
  const sourceEdge = selected && graph.edges.find(e => e.target === selected.id && e.target_port === 'index');
  const sourceNode = nodes.find(n => n.id === sourceEdge?.source);
  const sourceIndexId = sourceNode ? String(sourceNode.data.parameters.index_id ?? index?.id ?? '') : null;
  const sourceIndex = sourceIndexId
    ? indexDetails[sourceIndexId] ?? (sourceIndexId === index?.id ? index : null)
    : null;
  const selectedVersion = versions.find(v => v.id === selectedVersionId) ?? null;

  const boardClass = [
    'studio-board panel',
    paletteOpen ? 'with-palette' : '',
    inspectorOpen ? 'with-inspector' : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <div className={`graph-studio ${fullscreen ? 'studio-fullscreen' : ''}`}>
      <header className="panel studio-toolbar">
        <div className="studio-toolbar-left">
          <div className="studio-name">
            <GitBranch size={16} />
            <input
              aria-label={tr('Nome pipeline', 'Pipeline name')}
              value={name}
              maxLength={80}
              disabled={disabled}
              onChange={e => setName(e.target.value)}
            />
            {isDirty && (
              <span
                className="studio-dirty-badge"
                role="status"
                title={tr('La bozza ha modifiche non ancora salvate in una versione', 'Draft has unsaved changes')}
              >
                {tr('Modificata', 'Modified')}
              </span>
            )}
          </div>

          <button
            type="button"
            className={`secondary-button studio-compact-btn ${paletteOpen ? 'is-active' : ''}`}
            aria-expanded={paletteOpen}
            aria-label={tr('Libreria nodi', 'Node library')}
            title={tr('Mostra o nascondi libreria nodi', 'Toggle node library')}
            onClick={() => setPaletteOpen(!paletteOpen)}
          >
            <PanelLeft size={14} />
            <span className="studio-btn-label-md">{tr('Libreria nodi', 'Node library')}</span>
          </button>

          <div className="studio-pipeline-menu-wrap" ref={pipelineMenuRef}>
            <button
              type="button"
              className={`secondary-button studio-compact-btn ${pipelineMenuOpen ? 'is-active' : ''}`}
              aria-expanded={pipelineMenuOpen}
              aria-controls="studio-pipeline-popover"
              onClick={() => (pipelineMenuOpen ? closePipelineMenu() : setPipelineMenuOpen(true))}
            >
              <span>Pipeline</span>
              <ChevronDown size={13} />
            </button>

            {pipelineMenuOpen && (
              <div
                id="studio-pipeline-popover"
                className="panel studio-pipeline-menu"
                role="region"
                aria-label={tr('Azioni pipeline Flowgraph', 'Flowgraph pipeline actions')}
              >
                <label className="studio-pipeline-menu-field">
                  <span>{tr('Template', 'Templates')}</span>
                  <select
                    aria-label={tr('Template Flowgraph', 'Flowgraph templates')}
                    disabled={disabled}
                    value=""
                    onChange={e => {
                      void chooseTemplate(e.target.value);
                      setPipelineMenuOpen(false);
                    }}
                  >
                    <option value="">{tr('Template pipeline…', 'Pipeline templates…')}</option>
                    {templates.map(t => (
                      <option value={t.id} key={t.id}>
                        {t.label}
                      </option>
                    ))}
                  </select>
                </label>

                <div className="studio-pipeline-menu-field">
                  <span>{tr('Versioni salvate', 'Saved versions')} ({versions.length})</span>
                  <div className="studio-pipeline-version-row">
                    <select
                      aria-label={tr('Carica versione Flowgraph', 'Load Flowgraph version')}
                      value={selectedVersionId}
                      disabled={disabled}
                      onChange={e => {
                        void chooseVersion(e.target.value);
                        setPipelineMenuOpen(false);
                      }}
                    >
                      <option value="">{tr('Seleziona versione…', 'Select version…')}</option>
                      {versions.map(v => (
                        <option key={v.id} value={v.id}>
                          {v.name} · {fmtVersionDate(v.created_at)} · {v.id.slice(0, 8)}
                        </option>
                      ))}
                    </select>
                    {selectedVersion && !renamingVersion && !confirmDeleteVersion && (
                      <>
                        <button
                          type="button"
                          className="studio-icon-button"
                          aria-label={tr('Rinomina versione Flowgraph', 'Rename Flowgraph version')}
                          title={tr('Rinomina versione', 'Rename version')}
                          disabled={disabled}
                          onClick={() => {
                            setRenameVersionName(selectedVersion.name);
                            setRenamingVersion(true);
                          }}
                        >
                          <Pencil size={15} />
                        </button>
                        <button
                          type="button"
                          className="studio-icon-button"
                          aria-label={tr('Elimina versione Flowgraph', 'Delete Flowgraph version')}
                          title={tr('Elimina versione', 'Delete version')}
                          disabled={disabled}
                          onClick={() => setConfirmDeleteVersion(true)}
                        >
                          <Trash2 size={15} />
                        </button>
                      </>
                    )}
                  </div>
                </div>

                {selectedVersion && renamingVersion && (
                  <div className="studio-version-inline">
                    <input
                      aria-label={tr('Nuovo nome versione Flowgraph', 'New Flowgraph version name')}
                      maxLength={80}
                      disabled={disabled}
                      value={renameVersionName}
                      onChange={e => setRenameVersionName(e.target.value)}
                    />
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={disabled || !renameVersionName.trim()}
                      onClick={() => void renameSelectedVersion()}
                    >
                      {tr('Salva nome', 'Save name')}
                    </button>
                    <button
                      type="button"
                      className="text-button"
                      disabled={disabled}
                      onClick={() => setRenamingVersion(false)}
                    >
                      {tr('Annulla', 'Cancel')}
                    </button>
                  </div>
                )}

                {selectedVersion && confirmDeleteVersion && (
                  <div
                    className="studio-version-inline"
                    role="group"
                    aria-label={tr('Conferma eliminazione versione Flowgraph', 'Confirm delete Flowgraph version')}
                  >
                    <small>{tr(`Eliminare «${selectedVersion.name}»?`, `Delete «${selectedVersion.name}»?`)}</small>
                    <button
                      type="button"
                      className="studio-remove"
                      disabled={disabled}
                      onClick={() => void deleteSelectedVersion()}
                    >
                      <Trash2 size={13} />
                      {tr('Conferma', 'Confirm')}
                    </button>
                    <button
                      type="button"
                      className="text-button"
                      disabled={disabled}
                      onClick={() => setConfirmDeleteVersion(false)}
                    >
                      {tr('Annulla', 'Cancel')}
                    </button>
                  </div>
                )}

                <div className="studio-pipeline-menu-divider" />

                <button
                  type="button"
                  className="studio-pipeline-menu-item"
                  disabled={disabled || !nodes.length}
                  onClick={() => {
                    closePipelineMenu();
                    setDeployModalOpen(true);
                  }}
                >
                  <Rocket size={14} />
                  {tr('Esporta / Deploy (Docker & Python)', 'Export / Deploy (Docker & Python)')}
                </button>
                <button
                  type="button"
                  className="studio-pipeline-menu-item"
                  disabled={disabled || !nodes.length}
                  onClick={() => {
                    closePipelineMenu();
                    setTechExportSignal(n => n + 1);
                  }}
                >
                  <FileText size={14} />
                  {tr('Scheda tecnica', 'Technical Sheet')}
                </button>
                <button
                  type="button"
                  className="studio-pipeline-menu-item"
                  disabled={disabled}
                  onClick={() => {
                    closePipelineMenu();
                    upload.current?.click();
                  }}
                >
                  <FileUp size={14} />
                  {tr('Importa JSON', 'Import JSON')}
                </button>
                <button
                  type="button"
                  className="studio-pipeline-menu-item"
                  disabled={!nodes.length}
                  onClick={() => {
                    closePipelineMenu();
                    exportFile();
                  }}
                >
                  <ArrowDownToLine size={14} />
                  {tr('Esporta JSON', 'Export JSON')}
                </button>
              </div>
            )}
          </div>
        </div>

        <div className="studio-toolbar-actions">
          <div className="studio-tool-cluster" role="group" aria-label={tr('Azioni canvas', 'Canvas actions')}>
            <button
              type="button"
              disabled={disabled || !historyState.canUndo}
              className="studio-icon-button"
              aria-label={tr('Annulla modifica Flowgraph', 'Undo Flowgraph change')}
              title={tr('Annulla (Cmd/Ctrl+Z)', 'Undo (Cmd/Ctrl+Z)')}
              onClick={handleUndo}
            >
              <Undo2 size={15} />
            </button>
            <button
              type="button"
              disabled={disabled || !historyState.canRedo}
              className="studio-icon-button"
              aria-label={tr('Ripristina modifica Flowgraph', 'Redo Flowgraph change')}
              title={tr('Ripristina (Cmd/Ctrl+Shift+Z)', 'Redo (Cmd/Ctrl+Shift+Z)')}
              onClick={handleRedo}
            >
              <Redo2 size={15} />
            </button>
            <button
              type="button"
              disabled={disabled || !nodes.length}
              className="studio-icon-button"
              aria-label={tr('Disponi nodi', 'Layout nodes')}
              title={tr('Auto-layout nodi', 'Auto-layout nodes')}
              onClick={() => load(arranged(graphRef.current), definitions, { historyMode: 'push', fitView: true })}
            >
              <Layers3 size={15} />
            </button>
            <button
              type="button"
              disabled={!nodes.length}
              className="studio-icon-button"
              aria-label={tr('Adatta vista canvas', 'Fit canvas view')}
              title={tr('Adatta vista (Fit View)', 'Fit View')}
              onClick={() => fitCanvasView(nodes)}
            >
              <ScanSearch size={15} />
            </button>
          </div>

          <div className="studio-new-canvas-wrap" ref={newCanvasRef}>
            <button
              type="button"
              className="secondary-button studio-compact-btn"
              disabled={disabled || Boolean(strategySession)}
              aria-label={tr('Nuovo canvas', 'New canvas')}
              title={tr('Crea un nuovo canvas vuoto', 'Create a new empty canvas')}
              onClick={() => {
                if (isDirty && nodes.length > 0) {
                  setConfirmNewCanvas(prev => !prev);
                  setSaveAsOpen(false);
                } else {
                  createNewCanvas();
                }
              }}
            >
              <FilePlus2 size={14} />
              <span className="studio-btn-label-md">{tr('Nuovo canvas', 'New canvas')}</span>
            </button>

            {confirmNewCanvas && (
              <div
                className="panel studio-save-as-popover"
                role="dialog"
                aria-label={tr('Conferma nuovo canvas', 'Confirm new canvas')}
              >
                <p className="studio-save-as-hint">
                  {tr(
                    'Scartare le modifiche non salvate e creare un nuovo canvas vuoto?',
                    'Discard unsaved changes and create a new empty canvas?',
                  )}
                </p>
                <div className="studio-save-as-actions">
                  <button
                    type="button"
                    className="primary-button"
                    disabled={disabled}
                    onClick={createNewCanvas}
                  >
                    {tr('Conferma', 'Confirm')}
                  </button>
                  <button
                    type="button"
                    className="text-button"
                    onClick={() => setConfirmNewCanvas(false)}
                  >
                    {tr('Annulla', 'Cancel')}
                  </button>
                </div>
              </div>
            )}
          </div>

          <div className="studio-save-as-wrap" ref={saveAsRef}>
            <button
              type="button"
              className={`secondary-button studio-compact-btn studio-save-btn ${isDirty ? 'is-dirty' : ''}`}
              disabled={disabled || !nodes.length}
              aria-expanded={saveAsOpen}
              aria-label={tr('Salva con nome', 'Save as')}
              title={tr('Salva canvas con nome (Cmd/Ctrl+S)', 'Save canvas as (Cmd/Ctrl+S)')}
              onClick={() => {
                setSaveAsName(name);
                setSaveAsOpen(prev => !prev);
                setConfirmNewCanvas(false);
              }}
            >
              {saving ? <LoaderCircle size={14} className="spin" /> : <Save size={14} />}
              <span className="studio-btn-label-md">{tr('Salva con nome', 'Save as')}</span>
            </button>

            {saveAsOpen && (
              <form
                className="panel studio-save-as-popover"
                onSubmit={e => {
                  e.preventDefault();
                  void save(saveAsName);
                }}
              >
                <label className="studio-pipeline-menu-field">
                  <span>{tr('Nome canvas', 'Canvas name')}</span>
                  <input
                    type="text"
                    autoFocus
                    maxLength={80}
                    disabled={saving}
                    placeholder={tr('es. RAG Contratti v1', 'e.g. Contracts RAG v1')}
                    value={saveAsName}
                    onChange={e => setSaveAsName(e.target.value)}
                  />
                </label>
                <div className="studio-save-as-actions">
                  <button
                    type="submit"
                    className="primary-button"
                    disabled={saving || !saveAsName.trim()}
                  >
                    <Save size={13} />
                    {tr('Salva', 'Save')}
                  </button>
                  <button
                    type="button"
                    className="text-button"
                    disabled={saving}
                    onClick={() => setSaveAsOpen(false)}
                  >
                    {tr('Annulla', 'Cancel')}
                  </button>
                </div>
              </form>
            )}
          </div>

          <span className="studio-toolbar-divider" aria-hidden="true" />

          <button
            type="button"
            className={`studio-status-trigger ${hasValidationErrors ? 'invalid' : activePlan ? 'valid' : 'draft'} ${drawerTab === 'validation' ? 'active' : ''}`}
            aria-pressed={drawerTab === 'validation'}
            aria-label={tr('Validazione Flowgraph', 'Flowgraph Validation')}
            title={tr('Apri o chiudi Validazione & Collegamenti', 'Toggle Validation & Connections')}
            onClick={() => setPanelState(s => toggleStudioDrawer(s, 'validation'))}
          >
            <ShieldCheck size={13} />
            <span>
              {hasValidationErrors
                ? tr(`Errori (${validationErrors.length || 1})`, `Errors (${validationErrors.length || 1})`)
                : activePlan?.draft
                  ? tr('Bozza valida', 'Valid draft')
                  : activePlan
                    ? tr('Valido', 'Valid')
                    : tr('Bozza', 'Draft')}
            </span>
          </button>

          <button
            type="button"
            className={`secondary-button studio-compact-btn studio-trigger-btn ${drawerTab === 'trace' ? 'active' : ''}`}
            aria-pressed={drawerTab === 'trace'}
            aria-label="Live Trace"
            title={tr('Apri o chiudi Live Trace', 'Toggle Live Trace')}
            onClick={() => setPanelState(s => toggleStudioDrawer(s, 'trace'))}
          >
            <Terminal size={14} />
            <span className="studio-btn-label-md">Live Trace</span>
            {(liveEvents.length > 0 || running) && (
              <span className="count-pill">{liveEvents.length}</span>
            )}
          </button>

          <button
            type="button"
            className={`secondary-button studio-compact-btn studio-trigger-btn ${drawerTab === 'experiments' ? 'active' : ''}`}
            data-testid="flowgraph-autotune-btn"
            aria-pressed={drawerTab === 'experiments'}
            aria-label={tr('Apri Esperimenti e Auto-Tune', 'Toggle Experiments & Auto-Tune')}
            title={tr('Esperimenti e Auto-Tune sul dataset', 'Experiments and Auto-Tune on your dataset')}
            disabled={disabled || !nodes.length}
            onClick={() => setPanelState(s => toggleStudioDrawer(s, 'experiments'))}
          >
            <FlaskConical size={14} />
            <span className="studio-btn-label-md">{tr('Esperimenti', 'Experiments')}</span>
          </button>

          <button
            type="button"
            className="secondary-button studio-compact-btn studio-trigger-btn"
            data-testid="flowgraph-deploy-btn"
            aria-label={tr('Esporta o Deploy Flowgraph', 'Export or Deploy Flowgraph')}
            title={tr('Esporta Snapshot Docker Compose o Codice Python Standalone', 'Export Docker Compose Snapshot or Standalone Python Code')}
            disabled={disabled || !nodes.length}
            onClick={() => setDeployModalOpen(true)}
          >
            <Rocket size={14} />
            <span className="studio-btn-label-md">{tr('Esporta / Deploy', 'Export / Deploy')}</span>
          </button>

          <button
            type="button"
            className={`secondary-button studio-compact-btn studio-run-trigger ${drawerTab === 'run' ? 'active' : ''}`}
            aria-pressed={drawerTab === 'run'}
            aria-label={tr('Apri Risultati & Opzioni', 'Toggle Results & Options')}
            title={tr('Apri risultati e opzioni di esecuzione', 'Open run results and options')}
            onClick={() => setPanelState(s => toggleStudioDrawer(s, 'run'))}
          >
            {running ? <LoaderCircle size={14} className="spin" /> : <Layers3 size={14} />}
            <span>{running ? tr('In corso…', 'Running…') : tr('Risultati', 'Results')}</span>
          </button>

          <button
            type="button"
            className="studio-icon-button"
            aria-label={tr('Schermo intero Flowgraph', 'Fullscreen Flowgraph')}
            title={
              fullscreen
                ? tr('Esci da schermo intero', 'Exit fullscreen')
                : tr('Schermo intero', 'Fullscreen')
            }
            onClick={() => {
              setFullscreen(!fullscreen);
              fitCanvasView(nodes);
            }}
          >
            {fullscreen ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
          </button>
        </div>

        <input
          ref={upload}
          type="file"
          accept=".json,application/json"
          hidden
          onChange={e => importFile(e.target.files?.[0])}
        />
      </header>

      <form className="panel studio-quickrun" onSubmit={execute} aria-label={tr('Barra esecuzione rapida Flowgraph', 'Flowgraph quick-run bar')}>
        {requiresQuestion ? (
          <input
            type="text"
            className="studio-quickrun-input"
            aria-label={tr('Domanda rapida Flowgraph', 'Quick Flowgraph question')}
            placeholder={tr(
              'Scrivi la domanda e premi Invio o ▶ Esegui…',
              'Ask a question and press Enter or ▶ Run…',
            )}
            value={question}
            disabled={disabled}
            maxLength={4000}
            onChange={e => {
              setQuestion(e.target.value);
              setExampleId('');
            }}
          />
        ) : (
          <div className="studio-quickrun-prompt-mode">
            <span className="studio-quickrun-pill">
              {hasQuestionNode
                ? tr(
                    'Nodo Domanda non collegato · esecuzione solo da prompt',
                    'Question node disconnected · prompt-only execution',
                  )
                : tr(
                    'Esecuzione da prompt · nessuna domanda in ingresso',
                    'Prompt-driven execution · no question input',
                  )}
            </span>
            {!strategySession && nodes.length > 0 && (
              <button
                type="button"
                className="secondary-button studio-compact-btn"
                data-testid="flowgraph-quickrun-add-question"
                disabled={disabled}
                onClick={addOrConnectQuestionNode}
              >
                <Plus size={13} />
                <span>
                  {hasQuestionNode
                    ? tr('Collega nodo Domanda', 'Connect Question node')
                    : tr('Aggiungi nodo Domanda', 'Add Question node')}
                </span>
              </button>
            )}
          </div>
        )}
        <div className="studio-quickrun-actions">
          {!canRunNow && !running && runBlockedReason && (
            <span className="studio-quickrun-hint" title={runBlockedReason}>
              {runBlockedReason}
            </span>
          )}
          {running && executionId ? (
            <button
              type="button"
              className="secondary-button studio-compact-btn"
              onClick={cancelActiveExecution}
            >
              <Square size={13} />
              <span>{tr('Interrompi', 'Stop')}</span>
            </button>
          ) : (
            <button
              type="submit"
              className="primary-button studio-compact-btn"
              data-testid="flowgraph-quickrun-submit"
              disabled={!canRunNow}
              title={runBlockedReason || tr('Esegui subito (Cmd/Ctrl+Enter)', 'Run now (Cmd/Ctrl+Enter)')}
            >
              <Play size={14} />
              <span>{tr('Esegui subito', 'Run now')}</span>
            </button>
          )}
        </div>
      </form>

      <Suspense fallback={null}>
        <TechnicalExport
          graph={graph}
          indexId={index?.id ?? null}
          name={name}
          conversationId={conversation?.id}
          runId={lastRun?.run_id ?? null}
          generate={generate}
          maxCalls={maxCalls}
          maxTokens={maxTokens}
          disabled={disabled || !nodes.length}
          openSignal={techExportSignal}
          hideTrigger
        />
      </Suspense>

      <Suspense fallback={null}>
        {deployModalOpen && (
          <DeployExportModal
            graph={graph}
            indexId={index?.id ?? null}
            hasIndex={Boolean(index)}
            name={name}
            onClose={() => setDeployModalOpen(false)}
          />
        )}
      </Suspense>

      {(error || message) && (
        <div role={error ? 'alert' : 'status'} className={error ? 'studio-alert error' : 'studio-alert'}>
          {error ? <Activity size={15} /> : <Check size={15} />}
          <span>{error || message}</span>
          <button
            type="button"
            aria-label={tr('Chiudi messaggio Flowgraph', 'Dismiss Flowgraph notice')}
            onClick={() => {
              setError('');
              setMessage('');
            }}
          >
            <X size={14} />
          </button>
        </div>
      )}

      <section className={boardClass}>
        {paletteOpen && (
          <NodePalette
            definitions={visibleNodeDefinitions(definitions, Boolean(strategySession))}
            nodes={nodes}
            disabled={disabled}
            onAdd={add}
            savedDefinitions={savedDefinitions}
            onAddSaved={id => void addSavedDefinition(id)}
          />
        )}

        <div
          className={`studio-canvas ${connectingPort ? 'is-connecting' : ''} ${strategySession ? 'studio-canvas-strategy' : ''}`}
        >
          {strategySession && (
            <div
              className="studio-strategy-banner"
              role="region"
              aria-label={tr('Modalità strategia interna', 'Internal strategy mode')}
            >
              <div className="studio-strategy-banner-top">
                <button
                  type="button"
                  className="primary-button studio-compact-btn"
                  data-testid="strategy-back-to-root"
                  onClick={() => void returnToStrategyLevel(0)}
                >
                  <ArrowLeft size={14} />
                  <span>{tr('Torna al Flowgraph principale', 'Back to main Flowgraph')}</span>
                </button>
                <nav className="studio-strategy-breadcrumbs" aria-label={tr('Percorso della strategia', 'Strategy path')}>
                  {strategyCrumbs.map((crumb, index) => (
                    <span key={`${crumb.level}-${crumb.ownerNodeId ?? 'root'}`}>
                      {index > 0 && <span aria-hidden="true"> / </span>}
                      {index === strategyCrumbs.length - 1 ? (
                        <strong aria-current="page">{crumb.label}</strong>
                      ) : (
                        <button type="button" onClick={() => void returnToStrategyLevel(crumb.level)}>
                          {crumb.label}
                        </button>
                      )}
                    </span>
                  ))}
                  {traceIteration && (
                    <span className="strategy-iteration-indicator">
                      · {tr('iterazione', 'iteration')} {traceIteration.slice('iteration-'.length)}
                    </span>
                  )}
                </nav>
              </div>
              <p className="studio-strategy-banner-note">
                {tr(
                  'Stai modificando il sottografo interno del nodo: il tuo Flowgraph principale è salvo e intatto.',
                  'You are editing this node’s inner sub-graph: your main Flowgraph is safe and untouched.',
                )}
              </p>
            </div>
          )}
          {externalGraphNotice && !strategySession && (
            <div
              className="studio-external-graph-banner"
              role="status"
              data-testid="external-flowgraph-banner"
            >
              <span className="studio-external-graph-banner-text">
                {tr(
                  `Nuovo Flowgraph creato nel workspace: «${externalGraphNotice.name}»`,
                  `New Flowgraph created in workspace: "${externalGraphNotice.name}"`,
                )}
              </span>
              <div className="studio-external-graph-banner-actions">
                <button
                  type="button"
                  className="primary-button studio-compact-btn"
                  data-testid="external-flowgraph-open"
                  onClick={() => {
                    const target = externalGraphNotice;
                    setExternalGraphNotice(null);
                    void chooseVersion(target.id);
                  }}
                >
                  {tr('Apri nel canvas', 'Open in canvas')}
                </button>
                <button
                  type="button"
                  className="secondary-button studio-compact-btn"
                  data-testid="external-flowgraph-dismiss"
                  onClick={() => setExternalGraphNotice(null)}
                >
                  {tr('Ignora', 'Dismiss')}
                </button>
              </div>
            </div>
          )}
          <div
            ref={canvasRef}
            className="studio-canvas-stage"
            onDragOver={handleCanvasDragOver}
            onDrop={handleCanvasDrop}
          >
          <div className="canvas-caption">
            <span className="eyebrow">CANVAS</span>
            <span>
              {tr(
                'Trascina i nodi o clicca per inserire · collega porte dello stesso colore · Canc rimuove',
                'Drag nodes or click to insert · connect same-color ports · Backspace deletes',
              )}
            </span>
            {displayedRun && (
              <div className="studio-overlay-bar">
                {runOverlayModified ? (
                  <span className="studio-overlay-stale-badge" role="status">
                    {tr('Bozza modificata rispetto alla run', 'Draft modified since run')}
                  </span>
                ) : (
                  <span className="studio-overlay-run-badge">
                    Overlay run {displayedRun.run_id.slice(0, 8)}
                  </span>
                )}
                <button
                  type="button"
                  className="text-button studio-overlay-dismiss"
                  onClick={() => setDismissedRunId(displayedRun.run_id)}
                >
                  {tr('Chiudi overlay', 'Close overlay')}
                </button>
              </div>
            )}
          </div>
          <ReactFlow<StudioFlowNode, Edge>
            nodes={renderedNodes}
            edges={renderedEdges}
            nodeTypes={nodeTypes}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onNodeDragStart={() => {
              historyRef.current?.beginBatch();
            }}
            onNodeDragStop={(_, draggedNode) => {
              const current = graphRef.current;
              const updated: Graph = {
                ...current,
                layout: {
                  ...current.layout,
                  [draggedNode.id]: {
                    x: draggedNode.position.x,
                    y: draggedNode.position.y,
                    reverse: draggedNode.data.reverse ?? false,
                  },
                },
              };
              historyRef.current?.pushSnapshot(updated);
              historyRef.current?.endBatch();
            }}
            onNodeClick={(_, node) => {
              setSelectedId(node.id);
      setHistoricalNode(null);
              rememberStrategySelection(node.id);
              setArtifactScope(strategySessionRef.current?.levels.slice(1).map(level => level.ownerNodeId ?? '').filter(Boolean) ?? []);
              setTraceIteration(null);
              setSelectedEdge(null);
              setPanelState(openStudioInspector);
            }}
            onEdgeClick={(_, edge) => {
              setSelectedEdge(edge.id);
              setSelectedId('');
              rememberStrategySelection('');
              setPanelState(openStudioInspector);
            }}
            onPaneClick={() => {
              setHistoricalNode(null);
              setSelectedEdge(null);
              setSelectedId('');
              rememberStrategySelection('');
              setPanelState(closeStudioInspector);
            }}
            onConnect={connect}
            onConnectStart={handleConnectStart}
            onConnectEnd={() => setConnectingPort(null)}
            isValidConnection={validConnection}
            onInit={instance => {
              rf.current = instance;
            }}
            onMoveEnd={(_, viewport) => rememberStrategyViewport(viewport)}
            nodesDraggable={!disabled}
            nodesConnectable={!disabled}
            edgesReconnectable={!disabled}
            onReconnect={(old, connection) => {
              if (!validConnection(connection)) return;
              const base = {
                ...graphRef.current,
                edges: graphRef.current.edges.filter(e => edgeId(e) !== old.id),
              };
              const edge: GraphEdge = {
                source: connection.source,
                target: connection.target,
                source_port: connection.sourceHandle ?? '',
                target_port: connection.targetHandle ?? '',
              };
              load(
                {
                  ...base,
                  edges: [
                    ...base.edges.filter(e => !(e.target === edge.target && e.target_port === edge.target_port)),
                    edge,
                  ],
                },
                definitions,
                { historyMode: 'push', fitView: false },
              );
            }}
            deleteKeyCode={null}
            minZoom={0.25}
            maxZoom={1.6}
            attributionPosition="bottom-right"
            aria-label={tr('Editor della pipeline RAG', 'Flowgraph pipeline editor')}
          >
            <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="#d9dcef" />
            <Controls showInteractive={false} />
            <MiniMap
              pannable
              zoomable
              nodeColor={n =>
                portColors[
                  ['retrieve', 'graph_retrieve'].includes(String(n.data.kind))
                    ? 'Evidence[]'
                    : n.data.kind === 'index_ref'
                      ? 'IndexRef'
                      : 'Query'
                ]
              }
              maskColor="#f4f6fcbb"
            />
          </ReactFlow>
          {!editorLoaded ? (
            <div className="studio-loading">
              <LoaderCircle className="spin" size={24} />
              {tr('Caricamento dell’editor…', 'Loading editor…')}
            </div>
          ) : (
            !nodes.length && (
              strategySession ? (
                <div className="studio-loading studio-strategy-empty">
                  <GitBranch size={22} />
                  <strong>
                    {tr(
                      'Canvas vuoto della strategia interna',
                      'Empty internal strategy canvas',
                    )}
                  </strong>
                  <p>
                    {tr(
                      'Il tuo Flowgraph principale non è stato cancellato. Aggiungi qui i nodi interni dell’agente oppure torna indietro.',
                      'Your main Flowgraph was not deleted. Add inner agent steps here or go back at any time.',
                    )}
                  </p>
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => void returnToStrategyLevel(0)}
                  >
                    <ArrowLeft size={14} />
                    <span>{tr('Torna al Flowgraph principale', 'Back to main Flowgraph')}</span>
                  </button>
                </div>
              ) : (
                <div className="studio-empty-launchpad" role="region" aria-label={tr('Avvia un nuovo Flowgraph', 'Start a new Flowgraph')}>
                  <Workflow size={28} />
                  <h3>{tr('Inizia da un modello o trascina un nodo', 'Start from a template or drag a node')}</h3>
                  <div className="studio-starter-cards">
                    {templates.slice(0, 3).map(tpl => (
                      <button
                        key={tpl.id}
                        type="button"
                        className="studio-starter-card"
                        disabled={disabled}
                        onClick={() => void chooseTemplate(tpl.id)}
                      >
                        <Sparkles size={15} />
                        <strong>{tpl.label}</strong>
                      </button>
                    ))}
                  </div>
                </div>
              )
            )
          )}
          </div>
        </div>

        <aside
          className="studio-inspector"
          hidden={!inspectorOpen}
          aria-label={tr('Impostazioni complete del nodo', 'Node settings inspector')}
        >
          <div className="studio-inspector-title">
            <Settings2 size={16} />
            <h2>
              {historicalNode
                ? (historicalNode.node?.parameters.name as string | undefined) ?? historicalNode.node?.id ?? tr('Nodo della run', 'Run node')
                : selectedEdge
                ? tr('Collegamento', 'Connection')
                : (kind === 'index_ref'
                    ? value('index_id')
                      ? tr('Indice · versione fissata', 'Index · pinned version')
                      : tr('Indice attivo', 'Active index')
                    : selected?.data.definition.label) ??
                  tr('Seleziona un nodo', 'Select a node')}
            </h2>
            <button
              type="button"
              aria-label={tr('Chiudi impostazioni nodo', 'Close node settings')}
              className="studio-icon-button"
              onClick={() => setPanelState(closeStudioInspector)}
            >
              <X size={17} />
            </button>
          </div>

          {historicalNode ? (
            <section className="studio-historical-node" aria-label={tr('Dettagli storici della run', 'Historical run details')}>
              <span className="tag">{tr('Snapshot sola lettura', 'Read-only snapshot')} · {historicalNode.run.run_id.slice(0, 8)}</span>
              {traceIteration && <span className="tag">{tr('Iterazione', 'Iteration')} {traceIteration.slice('iteration-'.length)}</span>}
              <h3>{historicalNode.node?.id ?? selectedId}</h3>
              <p>{historicalNode.node?.type ?? displayedRun?.trace.find(event => event.node_id === selectedId)?.node_type}</p>
              {(() => {
                const revision = historicalNode.run.node_revisions?.find(item =>
                  nodeRevisionKey(item) === nodeRevisionKey({ node_path: historicalNode.revisionPath, node_id: selectedId }),
                );
                return revision ? <div className="studio-historical-revision">
                  <strong>{revision.name}</strong>
                  <small>{tr('Revisione', 'Revision')} {revision.revision_id}</small>
                  <small>{tr('Hash configurazione', 'Config hash')} {revision.config_hash}</small>
                  {!!revision.dependencies?.length && <small>{revision.dependencies.length} {tr('dipendenze versionate', 'versioned dependencies')}</small>}
                </div> : null;
              })()}
              {(() => {
                const dependencies = (historicalNode.run.workspace_dependencies ?? []).filter(dependency =>
                  historicalNode.revisionPath.every((segment, index) => dependency.node_path[index] === segment),
                );
                return dependencies.length ? <details className="studio-historical-dependencies" open>
                  <summary>{dependencies.length} {tr('dipendenze effettive', 'effective dependencies')}</summary>
                  {dependencies.map(dependency => <article key={`${dependency.kind}:${dependency.node_path.join('/')}:${dependency.resource_id}`}>
                    <strong>{dependency.name}</strong>
                    <small>{dependency.kind === 'http_endpoint' ? 'HTTP' : 'Skill'} · {dependency.node_path.join(' / ')}</small>
                    <small>{tr('Hash configurazione', 'Config hash')} {dependency.config_hash}</small>
                    {dependency.kind === 'http_endpoint' && dependency.endpoint && (
                      <pre>{JSON.stringify(redactRunConfig(dependency.endpoint), null, 2)}</pre>
                    )}
                  </article>)}
                </details> : null;
              })()}
              <details open>
                <summary>{tr('Configurazione dello snapshot', 'Snapshot configuration')}</summary>
                <pre>{JSON.stringify(redactRunConfig(historicalNode.node?.parameters ?? {}), null, 2)}</pre>
              </details>
              {artifacts ? <details className="studio-artifacts" open>
                <summary><Code2 size={14} />{tr('Input, output e chiamate della run', 'Run inputs, outputs & calls')}</summary>
                <div className="studio-artifact-tabs">
                  {(['input', 'output', 'calls'] as const).map(tab => <button key={tab} type="button" className={artifactTab === tab ? 'selected' : ''} onClick={() => setArtifactTab(tab)}>{tab === 'calls' ? `API (${artifacts.calls.length})` : tab}</button>)}
                </div>
                <pre>{JSON.stringify(artifactTab === 'input' ? artifacts.input : artifactTab === 'calls' ? artifacts.calls : artifacts.output, null, 2)}</pre>
              </details> : <p>{tr('Caricamento artifacts della run…', 'Loading run artifacts…')}</p>}
              <button type="button" className="text-button" onClick={() => { setHistoricalNode(null); setSelectedId(''); setPanelState(closeStudioInspector); }}>{tr('Chiudi dettagli storici', 'Close historical details')}</button>
            </section>
          ) : selectedEdge ? (
            <div className="studio-parameter-fields">
              <p>
                <strong>{edges.find(e => e.id === selectedEdge)?.source}</strong> ·{' '}
                {edges.find(e => e.id === selectedEdge)?.sourceHandle} →{' '}
                <strong>{edges.find(e => e.id === selectedEdge)?.target}</strong> ·{' '}
                {edges.find(e => e.id === selectedEdge)?.targetHandle}
              </p>
              <EdgeFlowDetails
                edge={displayedRun?.flow?.edges.find(e => edgeId(e) === selectedEdge)}
                onInspect={() => {
                  const edge = edges.find(e => e.id === selectedEdge);
                  if (edge) {
                    setSelectedId(edge.target);
                    setSelectedEdge(null);
                    setArtifactTab('input');
                    setArtifactExpanded(true);
                  }
                }}
              />
              <p>{tr('Puoi rimuovere o ricollegare questa freccia.', 'You can remove or reconnect this edge.')}</p>
              <button
                type="button"
                className="studio-remove"
                disabled={disabled}
                onClick={deleteSelectedEdge}
              >
                <Trash2 size={14} />
                {tr('Rimuovi collegamento', 'Remove connection')}
              </button>
            </div>
          ) : (
            <>
              {strategyOwner && (
                <StrategyBindingsPanel
                  owner={strategyOwner}
                  graph={canvasGraph}
                  definitions={definitions}
                  mode={strategyOwner.type === 'repeat' ? 'repeat' : 'agent'}
                  onChange={changeStrategyOwnerParam}
                  onAnswerNode={nodeId => load(
                    { ...graphRef.current, result_node: nodeId },
                    definitionsRef.current,
                    { historyMode: 'push', fitView: false },
                  )}
                  disabled={disabled}
                />
              )}
              {selected && (() => {
                const innerGraphKey = selected.data.kind === 'repeat' ? 'body_graph' : 'strategy_graph';
                const innerGraph = selected.data.parameters[innerGraphKey] as { nodes?: unknown[] } | undefined;
                const innerNodeCount = Array.isArray(innerGraph?.nodes) ? innerGraph.nodes.length : 0;
                const showMeta =
                  [...agentKinds, 'python', 'http'].includes(selected.data.kind) ||
                  agentKinds.includes(selected.data.kind) ||
                  (selected.data.kind === 'repeat' && Boolean(strategySession)) ||
                  Boolean((selected.data.libraryDefinitionId && selected.data.libraryRevisionId) || selected.data.librarySourceRevisionId);
                return (
              <>
                <p className="studio-node-description">{selected.data.definition.description}</p>
                {showMeta && (
                  <div className="studio-inspector-meta">
                    {[...agentKinds, 'python', 'http'].includes(selected.data.kind) && (
                      <SaveNodeToLibrary
                        key={`save-${selected.id}`}
                        nodeType={selected.data.kind}
                        parameters={selected.data.parameters}
                        sourceRevisionId={selected.data.libraryRevisionId ?? selected.data.librarySourceRevisionId}
                        disabled={disabled}
                        onSaved={saved => void pinSelectedDefinition(selected.id, saved)}
                      />
                    )}
                    {(agentKinds.includes(selected.data.kind) || (selected.data.kind === 'repeat' && Boolean(strategySession))) && (
                      <div className="strategy-entry-card">
                        <div className="strategy-entry-header">
                          <GitBranch size={14} />
                          <strong>
                            {selected.data.kind === 'repeat'
                              ? tr('Corpo del ciclo Ripeti', 'Repeat loop body')
                              : tr('Strategia interna (sub-grafo)', 'Internal strategy (sub-graph)')}
                          </strong>
                          <span className="tag">
                            {innerNodeCount > 0
                              ? tr(`${innerNodeCount} nodi`, `${innerNodeCount} nodes`)
                              : tr('Vuota', 'Empty')}
                          </span>
                        </div>
                        <small>
                          {tr(
                            'Apre un canvas separato dentro questo nodo. Il Flowgraph principale resta intatto e puoi tornare indietro in qualsiasi momento.',
                            'Opens a separate canvas inside this node. Your main Flowgraph stays intact and you can return at any time.',
                          )}
                        </small>
                        <button
                          type="button"
                          className="secondary-button strategy-open-button"
                          disabled={disabled}
                          onClick={() => enterStrategyEditor(selected.id)}
                        >
                          {selected.data.kind === 'repeat'
                            ? tr('Apri corpo Ripeti', 'Open Repeat body')
                            : innerNodeCount > 0
                              ? tr('Modifica strategia interna', 'Edit internal strategy')
                              : tr('Apri canvas strategia', 'Open strategy canvas')}
                          <ArrowRight size={14} />
                        </button>
                      </div>
                    )}
                    {((selected.data.libraryDefinitionId && selected.data.libraryRevisionId)
                      || selected.data.librarySourceRevisionId) && (
                      <NodeRevisionFields
                        key={`rev-${selected.id}`}
                        definitionId={selected.data.libraryDefinitionId}
                        sourceRevisionId={selected.data.librarySourceRevisionId}
                        currentRevisionId={selected.data.libraryRevisionId ?? selected.data.librarySourceRevisionId!}
                        detached={!selected.data.libraryRevisionId}
                        disabled={disabled}
                        onAdopt={revisionId => adoptNodeRevision(selected.id, revisionId)}
                      />
                    )}
                  </div>
                )}
                <div className="studio-parameter-fields">
                  <div className="studio-id-field">
                    <label>
                      {tr('ID nodo', 'Node ID')}
                      <div className="studio-id-row">
                        <input
                          aria-label={tr('ID nodo', 'Node ID')}
                          value={nodeIdDraft}
                          maxLength={80}
                          disabled={disabled}
                          onChange={e => {
                            setNodeIdDraft(e.target.value);
                            setRenameError('');
                          }}
                          onBlur={() => applyNodeRename(nodeIdDraft)}
                          onKeyDown={e => {
                            if (e.key === 'Enter') {
                              e.preventDefault();
                              applyNodeRename(nodeIdDraft);
                            } else if (e.key === 'Escape') {
                              setNodeIdDraft(selected.id);
                              setRenameError('');
                            }
                          }}
                        />
                        <button
                          type="button"
                          className="secondary-button"
                          disabled={disabled || nodeIdDraft.trim() === selected.id}
                          onClick={() => applyNodeRename(nodeIdDraft)}
                        >
                          {tr('Rinomina', 'Rename')}
                        </button>
                      </div>
                    </label>
                    {renameError && (
                      <small className="studio-field-error" role="alert">
                        {renameError}
                      </small>
                    )}
                  </div>

                  {kind === 'query' && (
                    <p>
                      {tr(
                        'La domanda si inserisce dal pannello Esegui in alto. Ogni nodo usa la versione ricevuta dalla propria freccia: collega Query Rewrite ai nodi che devono ricevere la domanda riscritta.',
                        'Enter the question from the Run bar or drawer above. Each node uses the version wired into it: connect Query Rewrite to nodes that should receive the rewritten query.',
                      )}
                    </p>
                  )}

                  {kind === 'condition' && (
                    <p>
                      {tr(
                        'Valuta un valore Booleano stretto. Collega le uscite vero e falso al primo nodo di ciascun ramo; il ramo inattivo viene saltato.',
                        'Evaluates a strict Boolean value. Connect the true and false outputs to the first node in each branch; the inactive branch is skipped.',
                      )}
                    </p>
                  )}

                  {kind === 'python' && (
                    <PythonNodeFields
                      key={selected.id}
                      value={{ ...selected.data.definition.defaults, ...selected.data.parameters }}
                      onChange={(key, next) => changeParam(key, next)}
                      disabled={disabled}
                    />
                  )}

                  {kind === 'http' && (
                    <HttpNodeFields
                      key={selected.id}
                      value={{ ...selected.data.definition.defaults, ...selected.data.parameters }}
                      libraryRevisionId={selected.data.libraryRevisionId}
                      onChange={(key, next) => changeParam(key, next)}
                      disabled={disabled}
                    />
                  )}

                  {kind === 'repeat' && (
                    <RepeatNodeFields
                      key={selected.id}
                      parameters={selected.data.parameters}
                      onChange={(key, value) => changeParam(key, value)}
                      disabled={disabled}
                    />
                  )}

                  {kind === 'index_ref' && (
                    <>
                      <label>
                        {tr('Versione dell’indice', 'Index version')}
                        <select
                          aria-label={tr('Versione indice del nodo', 'Node index version')}
                          disabled={disabled}
                          value={String(value('index_id') ?? '')}
                          onChange={e => changeParam('index_id', e.target.value || null, false)}
                        >
                          <option value="">{tr('Segui l’indice attivo del laboratorio', 'Follow active workspace index')}</option>
                          {indexVersions.map(v => (
                            <option key={v.id} value={v.id}>
                              {v.name ? `${v.name} · ` : ''}
                              {chunkingLabel(v.config.strategy, locale)} · {v.config.max_tokens} token · {v.chunks}{' '}
                              chunk · {v.id.slice(0, 8)}
                            </option>
                          ))}
                        </select>
                      </label>
                      {Boolean(value('index_id')) && index && value('index_id') !== index.id && (
                        <div className="index-mismatch-alert" role="alert">
                          <AlertTriangle size={14} />
                          <span>
                            {tr(
                              `Questo nodo punta a ${String(value('index_id')).slice(0, 8)}, diverso dall’indice attivo (${index.name || index.id.slice(0, 8)}).`,
                              `This node is pinned to ${String(value('index_id')).slice(0, 8)}, different from the active index (${index.name || index.id.slice(0, 8)}).`,
                            )}
                          </span>
                          <button
                            type="button"
                            className="secondary-button studio-compact-btn"
                            disabled={disabled}
                            onClick={() => changeParam('index_id', null, false)}
                          >
                            {tr('Segui indice attivo', 'Follow active index')}
                          </button>
                        </div>
                      )}
                      {selectedIndex && (
                        <>
                          <dl className="index-snapshot">
                            {selectedIndex.name && (
                              <div>
                                <dt>{tr('Nome', 'Name')}</dt>
                                <dd>{selectedIndex.name}</dd>
                              </div>
                            )}
                            <div>
                              <dt>{tr('Documenti', 'Documents')}</dt>
                              <dd>{selectedIndex.documents}</dd>
                            </div>
                            <div>
                              <dt>{tr('Chunk', 'Chunks')}</dt>
                              <dd>{selectedIndex.chunks}</dd>
                            </div>
                            <div>
                              <dt>Chunking</dt>
                              <dd>
                                {chunkingLabel(selectedIndex.chunk_config.strategy, locale)} ·{' '}
                                {selectedIndex.chunk_config.max_tokens} token
                              </dd>
                            </div>
                          </dl>
                          <button
                            type="button"
                            className="secondary-button"
                            disabled={disabled}
                            onClick={() => onChunking(selected.id, selectedIndex)}
                          >
                            {tr('Modifica chunking', 'Edit chunking')}
                            <Layers3 size={13} />
                          </button>
                        </>
                      )}
                      <button type="button" className="secondary-button" onClick={onDocuments}>
                        {tr('Apri documenti indicizzati', 'Open indexed documents')}
                        <ArrowRight size={13} />
                      </button>
                      <small>
                        {tr(
                          'Ogni nodo indice può usare una versione diversa. Duplicandolo, le due copie fissano la versione attuale; puoi poi modificarle separatamente.',
                          'Each index node can target a different version. Duplicating locks both copies to the current version so you can customize them independently.',
                        )}
                      </small>
                    </>
                  )}

                  {agentKinds.includes(kind ?? '') && (
                    <AgentFields
                      key={selected.id}
                      kind={kind!}
                      value={{ ...selected.data.definition.defaults, ...selected.data.parameters }}
                      onChange={(k, v) => changeParam(k, v)}
                      disabled={disabled}
                      model={status.model}
                      graph={canvasGraph}
                      nodeId={selected.id}
                      catalogs={resourceCatalogs}
                      connectedExternalTools={collectConnectedToolNodes(canvasGraph, selected.id)}
                      allowLocalExecution={status.allow_local_execution}
                      onRefreshCatalogs={() => {
                        void refreshResourceCatalogs();
                      }}
                      onRegistryChange={() => {
                        setPlanBody('');
                        setToolRevision(v => v + 1);
                      }}
                    />
                  )}

                  {['router', 'complexity_router', 'decision'].includes(kind ?? '') && (
                    <RouterFields
                      key={selected.id}
                      kind={kind!}
                      value={{ ...selected.data.definition.defaults, ...selected.data.parameters }}
                      onChange={(k, v) => changeParam(k, v)}
                      disabled={disabled}
                      model={status.model}
                      onRegistryChange={() => {
                        setPlanBody('');
                        setToolRevision(v => v + 1);
                      }}
                    />
                  )}

                  {['tools', 'mcp_tools', 'tools_merge'].includes(kind ?? '') && (
                    <ToolFields
                      key={selected.id}
                      kind={kind!}
                      value={{ ...selected.data.definition.defaults, ...selected.data.parameters }}
                      onChange={(k, v) => changeParam(k, v)}
                      onRegistryChange={() => {
                        setPlanBody('');
                        setToolRevision(v => v + 1);
                      }}
                      disabled={disabled}
                      allowLocalExecution={status.allow_local_execution}
                    />
                  )}

                  {kind === 'evidence_merge' && numeric('top_k', tr('Massimo risultati uniti', 'Max merged results'), 1, 200)}

                  {kind === 'answer_merge' && (
                    <small>
                      {tr(
                        'Se entrambi i rami producono una risposta, viene scelta A. Con un router soltanto il ramo selezionato produce una risposta.',
                        'If both branches produce an answer, A is selected. With a router, only the chosen branch executes.',
                      )}
                    </small>
                  )}

                  {kind === 'retrieve' && (
                    <>
                      <small>
                        {tr('Indice collegato:', 'Connected index:')}{' '}
                        {sourceIndex
                          ? `${sourceIndex.name || sourceIndex.id.slice(0, 8)} · ${sourceIndex.chunks} chunk`
                          : tr('collega un nodo Indice', 'connect an Index node')}
                      </small>
                      {choice('mode', tr('Metodo di retrieval', 'Retrieval mode'), [
                        ['bm25', tr('Lessicale BM25', 'BM25 lexical')],
                        ['dense', tr('Semantica densa', 'Dense semantic')],
                        ['hybrid', tr('Ibrida RRF', 'Hybrid RRF')],
                      ])}
                      {numeric('top_k', tr('Top-k retrieval', 'Retrieval top-k'), 1, 100)}
                      {numeric('candidate_k', tr('Candidati per ricerca', 'Search candidates'), 1, 200)}
                      {String(value('mode') ?? 'bm25') === 'hybrid' &&
                        numeric('rrf_k', tr('Costante RRF', 'RRF constant'), 1, 1000)}
                      {numeric('min_score', tr('Score minimo', 'Min score'), -1, undefined, 0.01, true)}
                      <small>
                        {tr(
                          'La soglia usa la scala del metodo: BM25, coseno o RRF. Multi-query filtra prima della fusione tra query.',
                          'Threshold uses the selected method scale (BM25, cosine, or RRF). Multi-query filters before cross-query fusion.',
                        )}
                      </small>
                      {numeric('max_per_document', tr('Massimo chunk per documento', 'Max chunks per document'), 1, 100, 1, true)}
                      <label>
                        {tr('Filtro documento', 'Document filter')}
                        <select
                          aria-label={tr('Filtro documento Flowgraph', 'Flowgraph document filter')}
                          disabled={disabled}
                          value={((value('filters') ?? {}) as Record<string, string>).name ?? ''}
                          onChange={e => changeFilter('name', e.target.value)}
                        >
                          <option value="">{tr('Tutti i documenti', 'All documents')}</option>
                          {(sourceIndex?.names ?? []).map(n => (
                            <option key={n} value={n}>
                              {n.replace(/^documents\//, '')}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        {tr('Formato', 'Format')}
                        <select
                          aria-label={tr('Filtro formato Flowgraph', 'Flowgraph format filter')}
                          disabled={disabled}
                          value={((value('filters') ?? {}) as Record<string, string>).format ?? ''}
                          onChange={e => changeFilter('format', e.target.value)}
                        >
                          <option value="">{tr('Tutti', 'All')}</option>
                          <option value="markdown">Markdown</option>
                          <option value="pdf">PDF</option>
                          <option value="docx">DOCX</option>
                          <option value="xlsx">XLSX</option>
                          <option value="csv">CSV</option>
                          <option value="pptx">PPTX</option>
                          <option value="html">HTML</option>
                          <option value="image">{tr('Immagini', 'Images')}</option>
                        </select>
                      </label>
                      <label>
                        {tr('Lingua documento', 'Document language')}
                        <select
                          aria-label={tr('Filtro lingua Flowgraph', 'Flowgraph language filter')}
                          disabled={disabled}
                          value={((value('filters') ?? {}) as Record<string, string>).language ?? ''}
                          onChange={e => changeFilter('language', e.target.value)}
                        >
                          <option value="">{tr('Tutte', 'All')}</option>
                          <option value="en">{tr('Inglese', 'English')}</option>
                          <option value="it">{tr('Italiano', 'Italian')}</option>
                        </select>
                      </label>
                      {text('section_contains', tr('La sezione contiene', 'Section contains'), tr('Nessun filtro', 'No filter'))}
                    </>
                  )}

                  {kind === 'graph_retrieve' && (
                    <>
                      {graph.edges.some(e => e.target === selected.id && e.target_port === 'plan') && (
                        <small>
                          {tr(
                            'Agent Graph guida questa ricerca. Il piano determina i parametri effettivi; li trovi nei dettagli della run.',
                            'Agent Graph guides this retrieval. The plan sets effective parameters shown in run details.',
                          )}
                        </small>
                      )}
                      <KnowledgeFields
                        value={{ ...selected.data.definition.defaults, ...selected.data.parameters }}
                        onChange={(k, v) => changeParam(k, v)}
                        indexId={sourceIndex?.id ?? index?.id ?? ''}
                        documentNames={sourceIndex?.names ?? []}
                        disabled={disabled || !index}
                        compact
                      />
                      <button type="button" className="secondary-button" disabled={disabled} onClick={onKnowledge}>
                        {tr('Costruisci o esplora GraphRAG', 'Build or explore GraphRAG')}
                        <ArrowRight size={13} />
                      </button>
                    </>
                  )}

                  {kind === 'graph_agent' && (
                    <GraphAgentFields
                      value={{ ...selected.data.definition.defaults, ...selected.data.parameters }}
                      onChange={(k, v) => changeParam(k, v)}
                      disabled={disabled}
                      model={status.model}
                      compact
                    />
                  )}

                  {kind === 'rewrite' && (
                    <RewriteFields
                      value={{ ...selected.data.definition.defaults, ...selected.data.parameters }}
                      onChange={(k, v) => changeParam(k, v)}
                      disabled={disabled}
                      model={status.model}
                    />
                  )}

                  {kind === 'multi_query' && (
                    <>
                      {numeric('count', tr('Varianti generate', 'Generated variants'), 1, 4)}
                      <label className="studio-checkbox">
                        <input
                          type="checkbox"
                          disabled={disabled}
                          aria-label={tr('Includi query originale', 'Include original query')}
                          checked={value('include_original') !== false}
                          onChange={e => changeParam('include_original', e.target.checked, false)}
                        />
                        {tr('Includi domanda originale', 'Include original question')}
                      </label>
                      {choice('language', tr('Lingua delle varianti', 'Variant language'), [
                        ['en', tr('Inglese', 'English')],
                        ['it', tr('Italiano', 'Italian')],
                        ['auto', tr('Come la domanda', 'Match question')],
                      ])}
                      <ProviderOverrideField
                        providerId={value('provider_id') as string | null | undefined}
                        modelValue={value('model') as string | null | undefined}
                        onProviderChange={v => changeParam('provider_id', v)}
                        onModelChange={v => changeParam('model', v)}
                        disabled={disabled}
                        capability="chat"
                        label={tr('Profilo AI multi-query', 'Multi-query AI profile')}
                      />
                      {text('model', tr('Modello multi-query', 'Multi-query model'), status.model)}
                      <small>
                        {tr(
                          'Campo vuoto: modello configurato nel backend. Le varianti sono fuse con la costante RRF del retrieval.',
                          'Leave blank to use backend default model. Variants are fused using the retrieval RRF constant.',
                        )}
                      </small>
                    </>
                  )}

                  {kind === 'hyde' && (
                    <>
                      {numeric('max_words', tr('Lunghezza richiesta in parole', 'Target length in words'), 40, 250)}
                      {choice('language', tr('Lingua dei passaggi HyDE', 'HyDE passage language'), [
                        ['en', tr('Inglese', 'English')],
                        ['it', tr('Italiano', 'Italian')],
                        ['auto', tr('Come la domanda', 'Match question')],
                      ])}
                      <ProviderOverrideField
                        providerId={value('provider_id') as string | null | undefined}
                        modelValue={value('model') as string | null | undefined}
                        onProviderChange={v => changeParam('provider_id', v)}
                        onModelChange={v => changeParam('model', v)}
                        disabled={disabled}
                        capability="chat"
                        label={tr('Profilo AI HyDE', 'HyDE AI profile')}
                      />
                      {text('model', tr('Modello HyDE', 'HyDE model'), status.model)}
                      <small>
                        {tr(
                          'I testi ipotetici guidano solo la ricerca densa. Le fonti della risposta restano i documenti reali.',
                          'Hypothetical passages guide dense search only. Final answers cite real documents.',
                        )}
                      </small>
                    </>
                  )}

                  {kind === 'mmr' && (
                    <>
                      {numeric('top_k', 'Top-k MMR', 1, 20)}
                      {numeric('lambda_mult', tr('Peso rilevanza MMR', 'MMR relevance weight'), 0, 1, 0.05)}
                      <small>
                        {tr(
                          'λ alto privilegia la rilevanza in ingresso; λ basso aumenta la diversità. Gli score in ingresso sono normalizzati min–max sui candidati. Nessuna chiamata AI aggiuntiva.',
                          'Higher λ favors input relevance; lower λ increases diversity. Input scores are min-max normalized across candidates. No extra AI call.',
                        )}
                      </small>
                    </>
                  )}

                  {kind === 'rerank' && (
                    <RerankFields
                      key={selected.id}
                      value={{ ...selected.data.definition.defaults, ...selected.data.parameters }}
                      onChange={(k, v) => changeParam(k, v)}
                      disabled={disabled}
                      model={status.model}
                      localMlAvailable={Boolean(status.semantic?.local_ml_available)}
                    />
                  )}

                  {['mmr', 'rerank'].includes(kind ?? '') &&
                    nodes.some(n => n.data.kind === 'mmr') &&
                    nodes.some(n => n.data.kind === 'rerank') && (
                      <button
                        type="button"
                        className="secondary-button"
                        disabled={disabled || swapPostprocessors(graph, selected?.id) === graph}
                        title={tr('Scambia solo due nodi consecutivi dello stesso ramo', 'Swap only consecutive nodes on the same branch')}
                        onClick={() =>
                          load(swapPostprocessors(graphRef.current, selected?.id), definitions, {
                            historyMode: 'push',
                            fitView: false,
                          })
                        }
                      >
                        <ArrowLeftRight size={14} />
                        {tr('Scambia MMR e reranking', 'Swap MMR and reranking')}
                      </button>
                    )}

                  {kind === 'context' && (
                    <>
                      {numeric('context_tokens', tr('Budget contesto Flowgraph', 'Flowgraph context budget'), 128, 8000, 128)}
                      {numeric('evidence_top_k', tr('Top-k evidenze nel contesto', 'Top-k evidence in context'), 1, 100, 1, true)}
                      <small>
                        {tr(
                          'Il retrieval decide quanti candidati recuperare. Qui puoi limitare quante evidenze distinte entrano nel prompt; vuoto significa nessun limite aggiuntivo. Il budget usa il conteggio E5 e include etichette, deduplica e contesto parent/window.',
                          'Retrieval chooses candidates; this limits how many distinct evidence chunks enter the prompt (blank = no extra limit).',
                        )}
                      </small>
                    </>
                  )}

                  {kind === 'generate' && (
                    <>
                      <label>
                        {tr('Prompt di sistema / istruzioni', 'System / task prompt')}
                        <textarea
                          aria-label={tr('Prompt nodo Risposta', 'Answer node prompt')}
                          rows={5}
                          maxLength={12000}
                          disabled={disabled}
                          placeholder={tr(
                            'Opzionale: definisci ruolo, formato o istruzioni. Con contesto RAG restano attive le citazioni (modalità Auto).',
                            'Optional: define role, format, or instructions. With RAG context, citation grounding stays active (Auto mode).',
                          )}
                          value={String(value('prompt') ?? '')}
                          onChange={e => changeParam('prompt', e.target.value, true)}
                        />
                      </label>
                      {choice('require_sources', tr('Politica citazioni fonti', 'Source grounding policy'), [
                        ['auto', tr('Automatica (citazioni se Context/Evidence collegato)', 'Auto (grounded when Context/Evidence connected)')],
                        ['true', tr('Obbligatoria (sempre ancorata a fonti)', 'Required (always grounded in sources)')],
                        ['false', tr('Libera (risposta diretta da prompt/tool/previous)', 'Direct (free response from prompt/tools/previous)')],
                      ])}
                      <ProviderOverrideField
                        providerId={value('provider_id') as string | null | undefined}
                        modelValue={value('model') as string | null | undefined}
                        onProviderChange={v => changeParam('provider_id', v)}
                        onModelChange={v => changeParam('model', v)}
                        disabled={disabled}
                        capability="chat"
                        label={tr('Profilo AI risposta', 'Answer AI profile')}
                      />
                      {text('model', tr('Modello risposta', 'Answer model'), status.model)}
                      {numeric('max_output_tokens', tr('Token massimi risposta', 'Max output tokens'), 128, 4096, 128)}
                      {numeric('temperature', tr('Temperatura (opzionale)', 'Temperature (optional)'), 0, 2, 0.05, true)}
                      <small>
                        {tr('Accetta domande, output precedenti di agenti/tool/MCP (', 'Accepts questions, upstream agent/tool/MCP output (')}
                        <code>previous</code>
                        {tr('), contesto o solo prompt. Modello vuoto = default workspace.', '), context, or prompt only. Empty model = workspace default.')}
                      </small>
                    </>
                  )}

                  <div className="studio-node-actions">
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={disabled}
                      onClick={() => duplicate(selected.id)}
                    >
                      <Copy size={14} />
                      {tr('Duplica nodo', 'Duplicate node')}
                    </button>
                    <button
                      type="button"
                      className="studio-remove"
                      disabled={disabled}
                      onClick={() => remove(selected.id)}
                    >
                      <Trash2 size={14} />
                      {tr('Rimuovi nodo', 'Remove node')}
                    </button>
                  </div>
                </div>

                {artifacts && (
                  <details
                    className="studio-artifacts"
                    open={artifactExpanded}
                    onToggle={e => setArtifactExpanded(e.currentTarget.open)}
                  >
                    <summary>
                      <Code2 size={14} />
                      {tr('Input e output della run', 'Run inputs & outputs')}
                    </summary>
                    <div className="studio-artifact-tabs">
                      {(['input', 'output', 'calls'] as const).map(t => (
                        <button
                          key={t}
                          type="button"
                          className={artifactTab === t ? 'selected' : ''}
                          onClick={() => setArtifactTab(t)}
                        >
                          {t === 'calls' ? `API (${artifacts.calls.length})` : t}
                        </button>
                      ))}
                    </div>
                    {artifacts.calls.length > 0 && (
                      <div className="studio-artifact-calls-summary">
                        {(() => {
                          const typedCalls = artifacts.calls as {
                            usage?: { total_tokens?: number };
                            cost?: number | null;
                          }[];
                          const totalTokens = typedCalls.reduce(
                            (sum, call) => sum + (call.usage?.total_tokens ?? 0),
                            0,
                          );
                          const hasKnownCost = typedCalls.some(call => call.cost != null);
                          const totalCost = typedCalls.reduce((sum, call) => sum + (call.cost ?? 0), 0);
                          return (
                            <>
                              <span>{typedCalls.length} {tr('chiamate API', 'API calls')}</span>
                              <span>{totalTokens.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US')} {tr('token', 'tokens')}</span>
                              <span>
                                {hasKnownCost ? fmtCost(totalCost, locale) : tr('costo non riportato', 'cost not reported')}{' '}
                                USD
                              </span>
                            </>
                          );
                        })()}
                      </div>
                    )}
                    {artifacts.event.error && <p>{artifacts.event.error}</p>}
                    <pre>
                      {JSON.stringify(
                        artifactTab === 'input'
                          ? artifacts.input
                          : artifactTab === 'calls'
                            ? artifacts.calls
                            : artifacts.output,
                        null,
                        2,
                      )}
                    </pre>
                  </details>
                )}
              </>
                );
              })()}
            </>
          )}
        </aside>

        {drawerTab && (
          <aside
            className={`studio-drawer ${getDrawerWidthVariant(drawerTab) === 'wide' ? 'wide' : ''}`}
            role="complementary"
            aria-label={tr('Pannello operativo Flowgraph', 'Flowgraph tools drawer')}
          >
            <div className="studio-drawer-header">
              <div className="studio-drawer-tabs" role="tablist" aria-label={tr('Sezioni operative Flowgraph', 'Flowgraph drawer sections')}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={drawerTab === 'run'}
                  className={drawerTab === 'run' ? 'selected' : ''}
                  onClick={() => setPanelState(s => openStudioDrawer(s, 'run'))}
                >
                  <Play size={13} />
                  {tr('Esegui & Risultato', 'Run & Result')}
                  {running && <LoaderCircle size={12} className="spin" />}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={drawerTab === 'trace'}
                  className={drawerTab === 'trace' ? 'selected' : ''}
                  onClick={() => setPanelState(s => openStudioDrawer(s, 'trace'))}
                >
                  <Terminal size={13} />
                  Live Trace
                  {(liveEvents.length > 0 || running) && (
                    <span className="count-pill">{liveEvents.length}</span>
                  )}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={drawerTab === 'validation'}
                  className={drawerTab === 'validation' ? 'selected' : ''}
                  onClick={() => setPanelState(s => openStudioDrawer(s, 'validation'))}
                >
                  <ShieldCheck size={13} />
                  {tr('Validazione', 'Validation')}
                  {hasValidationErrors ? (
                    <span className="count-pill error">{validationErrors.length || '!'}</span>
                  ) : activePlan ? (
                    <span className="dock-dot valid" />
                  ) : null}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={drawerTab === 'experiments'}
                  className={drawerTab === 'experiments' ? 'selected' : ''}
                  disabled={!nodes.length}
                  onClick={() => setPanelState(s => openStudioDrawer(s, 'experiments'))}
                >
                  <FlaskConical size={13} />
                  {tr('Esperimenti', 'Experiments')}
                </button>
              </div>

              <div className="studio-drawer-meta">
                <span className={`dock-status-pill ${hasValidationErrors ? 'invalid' : activePlan ? 'valid' : 'draft'}`}>
                  {hasValidationErrors
                    ? tr(`Da correggere (${validationErrors.length || 1})`, `Fix errors (${validationErrors.length || 1})`)
                    : activePlan?.draft
                      ? tr('Bozza valida', 'Valid draft')
                      : activePlan
                        ? tr(`Valido · ${activePlan.max_api_calls_estimate} API max`, `Valid · ${activePlan.max_api_calls_estimate} max API`)
                        : tr('Bozza', 'Draft')}
                </span>
                <button
                  type="button"
                  className="studio-icon-button"
                  aria-label={tr('Chiudi pannello Flowgraph', 'Close Flowgraph drawer')}
                  title={tr('Chiudi pannello (Esc)', 'Close drawer (Esc)')}
                  onClick={() => setPanelState(closeStudioDrawer)}
                >
                  <X size={16} />
                </button>
              </div>
            </div>

            <div className="studio-drawer-body">
              {drawerTab === 'run' && (
                <div role="tabpanel" aria-label={tr('Esegui & Risultato', 'Run & Result')} className="studio-dock-pane">
                <FlowLegend run={displayedRun} />
                <form className="studio-execution" onSubmit={execute}>
                    <div className="studio-execution-heading">
                      <div>
                        <span className="eyebrow">{tr('ESEGUI LA PIPELINE', 'RUN PIPELINE')}</span>
                        <h2>{tr('Metti alla prova il tuo Flowgraph', 'Test your Flowgraph')}</h2>
                      </div>
                      {requiresQuestion && (
                        <select
                          aria-label={tr('Domanda Flowgraph di esempio', 'Sample Flowgraph question')}
                          value={exampleId}
                          disabled={disabled || !examples.length}
                          onChange={e => {
                            setExampleId(e.target.value);
                            setQuestion(examples.find(q => q.id === e.target.value)?.question ?? question);
                          }}
                        >
                          <option value="">{tr('Scegli una domanda annotata', 'Choose a sample question')}</option>
                          {examples.map(q => (
                            <option value={q.id} key={q.id}>
                              {q.id} · {q.question}
                            </option>
                          ))}
                        </select>
                      )}
                    </div>
                    {requiresQuestion ? (
                      <textarea
                        aria-label={tr('Domanda del Flowgraph', 'Flowgraph question')}
                        placeholder={tr('Scrivi la tua domanda per questo Flowgraph…', 'Ask a question for this Flowgraph…')}
                        value={question}
                        disabled={disabled}
                        maxLength={4000}
                        onChange={e => {
                          setQuestion(e.target.value);
                          setExampleId('');
                        }}
                      />
                    ) : (
                      <div className="studio-question-notice" role="status">
                        <p>
                          {hasQuestionNode
                            ? tr(
                                'Il nodo Domanda è sul canvas ma non è collegato al flusso attivo: questo Flowgraph viene eseguito solo dai prompt dei nodi.',
                                'A Question node is on the canvas but not connected to the active flow: this Flowgraph runs from node prompts only.',
                              )
                            : tr(
                                'Questo Flowgraph non ha un nodo Domanda collegato: viene eseguito solo dai prompt dei nodi e non riceve domande in ingresso.',
                                'This Flowgraph has no connected Question node: it runs from node prompts only and does not receive a user question.',
                              )}
                        </p>
                        {!strategySession && (
                          <button
                            type="button"
                            className="secondary-button studio-compact-btn"
                            data-testid="flowgraph-drawer-add-question"
                            disabled={disabled}
                            onClick={addOrConnectQuestionNode}
                          >
                            <Plus size={13} />
                            <span>
                              {hasQuestionNode
                                ? tr('Collega nodo Domanda', 'Connect Question node')
                                : tr('Aggiungi nodo Domanda', 'Add Question node')}
                            </span>
                          </button>
                        )}
                      </div>
                    )}
                    <div className="studio-run-settings">
                      <label className="studio-checkbox">
                        <input
                          type="checkbox"
                          aria-label={tr('Genera risposta del Flowgraph', 'Generate Flowgraph answer')}
                          checked={generate}
                          disabled={disabled}
                          onChange={e => setGenerate(e.target.checked)}
                        />
                        {tr('Esegui nodi Risposta', 'Run Answer nodes')}
                      </label>
                      <label>
                        {tr('Massimo richieste API', 'Max API requests')}
                        <input
                          aria-label={tr('Massimo richieste API Flowgraph', 'Flowgraph max API requests')}
                          type="number"
                          min="1"
                          max="30"
                          disabled={disabled}
                          value={maxCalls}
                          onChange={e => setMaxCalls(Number(e.target.value))}
                        />
                      </label>
                      <label>
                        {tr('Budget token stimati', 'Estimated token budget')}
                        <input
                          aria-label={tr('Budget token stimati Flowgraph', 'Flowgraph estimated token budget')}
                          type="number"
                          min="1000"
                          max="500000"
                          step="1000"
                          disabled={disabled}
                          value={maxTokens}
                          onChange={e => setMaxTokens(Number(e.target.value))}
                        />
                      </label>
                      {running && executionId && (
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={cancelActiveExecution}
                        >
                          <Square size={13} />
                          {tr('Interrompi', 'Stop')}
                        </button>
                      )}
                      <button
                        className="primary-button"
                        type="submit"
                        disabled={!canRunNow}
                        title={tr('Esegui Flowgraph (Cmd/Ctrl+Enter)', 'Run Flowgraph (Cmd/Ctrl+Enter)')}
                      >
                        {running ? <LoaderCircle size={15} className="spin" /> : <Play size={15} />}
                        {running ? tr('Esecuzione del Flowgraph…', 'Running Flowgraph…') : tr('Esegui Flowgraph', 'Run Flowgraph')}
                      </button>
                    </div>
                    <p className="studio-budget-note">
                      {tr(
                        'Nessuna chiamata quando modifichi il Flowgraph. Disattivare la risposta finale mantiene attivi gli altri nodi. Il limite token è una stima conservativa.',
                        'Editing the Flowgraph makes zero AI calls. Disabling final generation still runs retrieval/post-processing nodes.',
                      )}
                    </p>
                </form>

                {displayedRun && (
                  <section className="studio-run-result">
                    <div className="studio-result-heading">
                      <div>
                        <span
                          className={`tag ${['completed', 'retrieval_only'].includes(displayedRun.status) ? 'green' : 'orange'}`}
                        >
                          {displayedRun.status === 'completed'
                            ? tr('Risposta completata', 'Completed')
                            : displayedRun.status === 'retrieval_only'
                              ? tr('Solo retrieval', 'Retrieval only')
                              : displayedRun.status === 'cancelled'
                                ? tr('Interrotta', 'Cancelled')
                                : tr('Esecuzione non completata', 'Incomplete')}
                        </span>
                        <h2>{tr('Risultato della pipeline', 'Pipeline result')}</h2>
                      </div>
                      <div className="integration-actions">
                        {runOverlayModified && (
                          <span className="studio-overlay-stale-badge">
                            {tr('Bozza modificata rispetto alla run', 'Draft modified since run')}
                          </span>
                        )}
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={() => setDismissedRunId(displayedRun.run_id)}
                        >
                          {tr('Chiudi overlay', 'Close overlay')}
                        </button>
                        <button type="button" className="secondary-button" onClick={onOpenResult}>
                          {tr('Apri risposta, chunk e metriche', 'Open answer, chunks & metrics')}
                          <ArrowRight size={14} />
                        </button>
                      </div>
                    </div>
                    <RewriteResult value={displayedRun.rewrite} />
                    <GraphAgentResult decision={displayedRun.agent_decision} />
                    <p>
                      {displayedRun.answer?.text ??
                        displayedRun.error ??
                        tr(
                          'Recupero completato. Apri i risultati per leggere i passaggi selezionati.',
                          'Retrieval completed. Open results to inspect retrieved passages.',
                        )}
                    </p>
                    <div className="studio-result-metrics">
                      <span>{displayedRun.retrieved.length} {tr('chunk finali', 'final chunks')}</span>
                      <span>{displayedRun.pipeline?.requests_attempted ?? 0} {tr('richieste API', 'API calls')}</span>
                      <span>{displayedRun.metrics.api_total_tokens?.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US') ?? '—'} {tr('token API', 'API tokens')}</span>
                      <span>{fmtCost(displayedRun.metrics.query_cost_usd)} {tr('USD riportati', 'USD reported')}</span>
                      <span>{((displayedRun.metrics.total_ms ?? 0) / 1000).toFixed(2)} s</span>
                    </div>
                    <div className="studio-run-steps">
                      {displayedRun.trace.map(e => (
                        <button
                          key={e.sequence}
                          type="button"
                          onClick={() => inspectNodeArtifacts(
                            e.node_id ?? '',
                            e.node_path,
                            e.configuration_node_path,
                          )}
                          className={e.status}
                          title={String(e.diagnostics?.reason ?? getStateLabel(e.status, locale))}
                        >
                          <FlowIcon state={e.status} />
                          <span>
                            {e.sequence}. {e.node_revision?.name ?? definitions.find(d => d.type === e.node_type)?.label ?? e.node_type}
                          </span>
                          <small>
                            {e.node_revision?.revision_id ? `${e.node_revision.revision_id.slice(0, 10)} · ` : ''}{getStateLabel(e.status, locale)} · {e.duration_ms.toFixed(0)} ms
                            {traceBranchRoute(e) && ` · ${tr('percorso', 'route')} ${traceBranchRoute(e)!.toUpperCase()}`}
                            {e.node_type === 'repeat' && repeatExitSummary(e.diagnostics, locale) && ` · ${repeatExitSummary(e.diagnostics, locale)}`}
                          </small>
                        </button>
                      ))}
                    </div>
                    <small className="studio-budget-note">
                      {tr(
                        `Seleziona un nodo per ispezionare input, output e chiamate reali della run ${displayedRun.run_id.slice(0, 8)}.`,
                        `Select a node to inspect inputs, outputs, and actual calls for run ${displayedRun.run_id.slice(0, 8)}.`,
                      )}
                    </small>
                  </section>
                )}
              </div>
            )}

              {drawerTab === 'trace' && (
                <div role="tabpanel" aria-label="Live Trace" className="studio-dock-pane">
                {executionId || running || liveEvents.length > 0 ? (
                  <LiveTrace
                    events={liveEvents}
                    running={running}
                    executionId={executionId}
                    onNode={inspectNodeArtifacts}
                    onCancel={cancelActiveExecution}
                  />
                ) : (
                  <div className="studio-dock-empty">
                    <Terminal size={20} />
                    <p>{tr('Nessuna trace disponibile. Avvia una run da Esegui & Risultato per osservare gli eventi.', 'No trace available yet. Start a run from Run & Result to observe live events.')}</p>
                  </div>
                )}
              </div>
            )}

              {drawerTab === 'validation' && (
                <div role="tabpanel" aria-label={tr('Validazione', 'Validation')} className="studio-dock-pane">
                <section className="studio-validation">
                  <div className={hasValidationErrors ? 'invalid' : activePlan ? 'valid' : 'pending'}>
                    {hasValidationErrors ? (
                      <X size={16} />
                    ) : activePlan ? (
                      <ShieldCheck size={16} />
                    ) : (
                      <LoaderCircle size={15} className="spin" />
                    )}
                    <strong>
                      {hasValidationErrors
                        ? tr(`Flowgraph da correggere (${validationErrors.length || 1})`, `Flowgraph needs fixes (${validationErrors.length || 1})`)
                        : activePlan?.draft
                          ? tr('Bozza Flowgraph valida', 'Valid Flowgraph draft')
                          : activePlan
                            ? tr('Collegamenti validi', 'Valid connections')
                            : tr('Validazione in corso…', 'Validating…')}
                    </strong>
                    <span>
                      {hasValidationErrors
                        ? tr('Clicca su un errore per selezionare e centrare il nodo nel canvas.', 'Click an error to select and focus the node on the canvas.')
                        : activePlan
                          ? tr(
                              `${graph.nodes.length} nodi · fino a ${activePlan.max_api_calls_estimate} richieste API · ${activePlan.max_search_queries} query di ricerca`,
                              `${graph.nodes.length} nodes · up to ${activePlan.max_api_calls_estimate} API calls · ${activePlan.max_search_queries} search queries`,
                            )
                          : ''}
                    </span>
                  </div>
                  {validationErrors.length > 0 && (
                    <ul className="studio-validation-errors" aria-label={tr('Errori di validazione Flowgraph', 'Flowgraph validation errors')}>
                      {validationErrors.map((err, i) => (
                        <li key={`${err.code}-${err.node_id ?? 'global'}-${i}`}>
                          {err.node_id ? (
                            <button
                              type="button"
                              className="studio-validation-item clickable"
                              onClick={() => focusPlanError(err)}
                            >
                              <span className="studio-validation-node-badge">{err.node_id}</span>
                              <span>{err.message}</span>
                            </button>
                          ) : (
                            <div className="studio-validation-item">
                              <span>{err.message}</span>
                            </div>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                  {activePlan && activePlan.valid && activePlan.order.length > 0 && (
                    <p>
                      {tr('Ordine previsto:', 'Execution order:')}{' '}
                      {activePlan.order
                        .map(id => nodes.find(n => n.id === id)?.data.definition.label ?? id)
                        .join(' → ')}
                    </p>
                  )}
                  {activePlan?.warnings.map((warning, i) => {
                    const colonIndex = warning.indexOf(':');
                    const candidateNode = colonIndex > 0 ? warning.slice(0, colonIndex).trim() : '';
                    const matchingNode = candidateNode && nodes.some(n => n.id === candidateNode) ? candidateNode : null;
                    return matchingNode ? (
                      <button
                        type="button"
                        className="studio-warning studio-warning-btn"
                        key={i}
                        onClick={() => focusNodeOnCanvas(matchingNode)}
                      >
                        <span className="studio-validation-node-badge">{matchingNode}</span>
                        <span>{warning.slice(colonIndex + 1).trim()}</span>
                      </button>
                    ) : (
                      <p className="studio-warning" key={i}>
                        {warning}
                      </p>
                    );
                  })}
                  {activePlan && index && !activePlan.dense_ready && (
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={disabled}
                      onClick={onPrepareDense}
                    >
                      {tr('Apri preparazione embedding', 'Open embedding setup')}
                      <ArrowRight size={13} />
                    </button>
                  )}
                  {activePlan && index && (!activePlan.knowledge_ready || !activePlan.knowledge_vectors_ready) && (
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={disabled}
                      onClick={onKnowledge}
                    >
                      {tr('Apri preparazione GraphRAG', 'Open GraphRAG setup')}
                      <ArrowRight size={13} />
                    </button>
                  )}
                </section>

                <label className="studio-result-selector">
                  {tr('Risultato della pipeline', 'Pipeline output node')}
                  <select
                    aria-label={tr('Nodo risultato della pipeline', 'Pipeline result node')}
                    disabled={disabled}
                    value={resultNode}
                    onChange={e => {
                      const nextResult = e.target.value;
                      setResultNode(nextResult);
                      historyRef.current?.pushSnapshot({
                        ...graphRef.current,
                        result_node: nextResult || undefined,
                      });
                    }}
                  >
                    <option value="">{tr('Scegli l’uscita…', 'Select output node…')}</option>
                    {nodes
                      .filter(n => n.data.definition.outputs.answer === 'Answer')
                      .map(n => (
                        <option key={n.id} value={n.id}>
                          {n.data.definition.label} · {n.id}
                        </option>
                      ))}
                  </select>
                  <small>{tr('Vengono eseguiti soltanto questo nodo e i suoi predecessori collegati.', 'Only this node and its connected predecessors are executed.')}</small>
                </label>

                <ConnectionFields nodes={nodes} disabled={disabled} onConnect={connect} />
              </div>
            )}

              {drawerTab === 'experiments' && (
                <div role="tabpanel" aria-label={tr('Esperimenti', 'Experiments')} className="studio-dock-pane">
                {index ? (
                  <Suspense fallback={<div className="studio-loading">{tr('Caricamento esperimenti…', 'Loading experiments…')}</div>}>
                    <ExperimentPanel
                      graph={graph}
                      indexId={index.id}
                      documentNames={index.names}
                      definitions={definitions}
                      disabled={disabled}
                      configured={status.llm_configured}
                      graphsRevision={graphsRevision}
                      onStatusChanged={onStatusChanged}
                      onBusy={onBusy}
                      onOpenGoldenDatasets={onGoldenDatasets}
                      onApply={next => {
                        load(next, definitions, { historyMode: 'push', fitView: true });
                        setMessage(
                          tr(
                            'Configurazione proposta applicata alla bozza. Puoi annullare o salvarla come versione.',
                            'Recommended configuration applied to draft. You can undo or save it as a version.',
                          ),
                        );
                      }}
                      onInspect={id => {
                        api<Run>(`/api/runs/${id}`)
                          .then(onRun)
                          .then(onOpenResult)
                          .catch(e => setError(e.message));
                      }}
                    />
                  </Suspense>
                ) : (
                  <div className="studio-dock-empty">
                    <FlaskConical size={20} />
                    <p>{tr('Indicizza almeno un documento per configurare ed eseguire la ricerca automatica delle configurazioni.', 'Index at least one document to configure and run Smart Auto-Search experiments.')}</p>
                  </div>
                )}
              </div>
              )}
            </div>
          </aside>
        )}
      </section>
    </div>
  );
}
