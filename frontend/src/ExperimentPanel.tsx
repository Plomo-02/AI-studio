import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownToLine,
  Check,
  FlaskConical,
  LoaderCircle,
  Sparkles,
  Square,
  Zap,
} from 'lucide-react';
import { api } from './api';
import { assertJobCompleted, startAndPollJob } from './jobs';
import { MetricsGuide, getObjectives } from './MetricsGuide';
import { userStorage } from './userStorage';
import { datasetKey, selectDataset, datasetSelectedEvent } from './datasetSelection';
import type { Graph, NodeDefinition } from './graphTypes';
import { type Locale, useUIPreferences } from './uiPreferences';
import {
  PROVIDER_KIND_LABELS,
  type AIProviderProfile,
  type RoleDefaults,
} from './providerCapabilities';
import {
  type ApplyVariantResponse,
  type AutoTunePreset,
  type AutoTuneSuggestion,
  type ExperimentMode,
  type SavedGraphCandidateInput,
  buildExperimentRequest,
  chatCapableProviders,
  chatModelsForProvider,
  describeNoWinnerBanner,
  estimateDurationLabel,
  isJudgedObjective,
  passthroughNodesForGraph,
  resolveApplyOutcome,
} from './experimentHelpers';

type Dataset = {
  id: string;
  name: string;
  questions_count: number;
  dev_count: number;
  test_count: number;
  annotated_count: number;
  reference_count: number;
};
type SavedGraphSummary = { id: string; name: string; kind: string };
type Trial = {
  question_id: string;
  run_id: string;
  score: number | null;
  status: string;
  cached?: boolean;
  error?: string;
};
type Summary = {
  complete: boolean;
  score: number | null;
  mean_ms: number | null;
  cost_usd: number | null;
  mean_cost_usd?: number | null;
  error_rate?: number;
  scored_questions: number;
  expected_questions: number;
};
type Variant = {
  id: string;
  label: string;
  phase?: string;
  changes: { node_id: string; field: string; value: unknown }[];
  error?: string;
  rows: Trial[];
  rank?: number;
  stage?: number;
  pruned?: boolean;
  prune_reason?: string;
  stage1_score?: number | null;
  pareto?: boolean;
  constraints_passed?: boolean;
  constraint_violations?: string[];
  summary?: Summary;
};
type JudgeMetadata = { provider_id: string | null; model: string | null } | null;
type PruningInfo = {
  active: boolean;
  stage1_questions: number;
  total_dev_questions?: number;
  finalists_limit: number;
  pregen_screening: boolean;
  stage1_objective?: string;
  reason?: string | null;
};
type Plan = {
  variant_count: number;
  dev_questions: number;
  test_questions: number;
  ignored_questions: number;
  max_runs: number;
  max_api_calls_estimate: number;
  estimated_cache_hits?: number;
  pruning?: PruningInfo;
  judge?: JudgeMetadata;
  warnings: string[];
  can_run: boolean;
  variants: { id: string; error?: string; contextual_calls?: number }[];
};
type Report = {
  id: string;
  name: string;
  status: string;
  error?: string;
  plan: Plan;
  judge?: JudgeMetadata;
  pruning?: PruningInfo;
  cache_hits?: number;
  cache_misses?: number;
  variants: Variant[];
  warnings?: string[];
  budget?: { requests_reserved: number; estimated_tokens_reserved: number };
  no_winner_reason?: string | null;
  best?: {
    variant_id: string;
    score: number;
    baseline_score: number | null;
    improvement: number | null;
    reason: string;
  } | null;
  holdout?: { variant_id: string; summary: Summary }[];
};

const SMART_BUDGET_TRIALS: Record<AutoTunePreset, number> = {
  fast: 20,
  balanced: 45,
  thorough: 90,
};

function getStates(locale: Locale): Record<string, string> {
  return locale === 'it'
    ? {
        running: 'Ricerca in corso',
        completed: 'Ricerca completata',
        cancelled: 'Interrotta',
        budget_exhausted: 'Limite di chiamate o token raggiunto',
        interrupted: 'Server riavviato',
        failed: 'Ricerca non completata',
        unavailable: 'Monitoraggio non disponibile',
      }
    : {
        running: 'Search running',
        completed: 'Search completed',
        cancelled: 'Interrupted',
        budget_exhausted: 'Call or token limit reached',
        interrupted: 'Server restarted',
        failed: 'Search failed',
        unavailable: 'Monitoring unavailable',
      };
}

const score = (value: number | null | undefined, locale: Locale = 'en') =>
  value == null
    ? '—'
    : value.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US', { maximumFractionDigits: 4 });

export function ExperimentPanel({
  graph,
  indexId,
  documentNames,
  disabled,
  configured,
  graphsRevision = 0,
  onStatusChanged,
  onBusy,
  onApply,
  onInspect,
  onOpenGoldenDatasets,
}: {
  graph: Graph;
  indexId: string;
  documentNames: string[];
  definitions: NodeDefinition[];
  disabled: boolean;
  configured: boolean;
  graphsRevision?: number;
  onStatusChanged?: () => Promise<void>;
  onBusy: (value: boolean) => void;
  onApply: (graph: Graph) => void;
  onInspect: (id: string) => void;
  onOpenGoldenDatasets?: () => void;
}) {
  const { tr, locale } = useUIPreferences();
  const objectives = getObjectives(locale);
  const states = getStates(locale);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [datasetId, setDatasetId] = useState(() => userStorage.getItem(datasetKey(indexId)) ?? '');
  const [history, setHistory] = useState<{ id: string; name: string; status: string }[]>([]);
  const [experimentId, setExperimentId] = useState(
    () => userStorage.getItem(`ragstudio.experiment.${indexId}`) ?? '',
  );
  const [report, setReport] = useState<Report | null>(null);
  const [launching, setLaunching] = useState(false);
  const [embeddingBusy, setEmbeddingBusy] = useState(false);
  const [smartBudget, setSmartBudget] = useState<AutoTunePreset>('balanced');
  const [suggestion, setSuggestion] = useState<AutoTuneSuggestion | null>(null);
  const [mode, setMode] = useState<ExperimentMode>('smart_search');
  const [savedGraphs, setSavedGraphs] = useState<SavedGraphSummary[]>([]);
  const [selectedGraphIds, setSelectedGraphIds] = useState<string[]>(['__current__']);
  const [loadedGraphs, setLoadedGraphs] = useState<Record<string, Graph>>({});
  const [pendingApply, setPendingApply] = useState<ApplyVariantResponse | null>(null);
  const [finalistsOnly, setFinalistsOnly] = useState(false);
  const [objective, setObjective] = useState('evidence_recall_at_5');
  const [perQueryCalls, setPerQueryCalls] = useState(12);
  const [maxCalls, setMaxCalls] = useState(400);
  const [maxTokens, setMaxTokens] = useState(2000000);
  const [maxRuns] = useState(2000);
  const [evaluationK, setEvaluationK] = useState(5);
  const [validateTest, setValidateTest] = useState(true);
  const [ignoreCache, setIgnoreCache] = useState(false);
  const [maxMeanMsText, setMaxMeanMsText] = useState('');
  const [maxCostUsdText, setMaxCostUsdText] = useState('');
  const [maxErrorRate, setMaxErrorRate] = useState(0);
  const [providers, setProviders] = useState<AIProviderProfile[]>([]);
  const [roleDefaults, setRoleDefaults] = useState<RoleDefaults | null>(null);
  const [judgeProviderId, setJudgeProviderId] = useState('');
  const [judgeModel, setJudgeModel] = useState('');
  const [plan, setPlan] = useState<Plan | null>(null);
  const [plannedBody, setPlannedBody] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  const name =
    mode === 'smart_search'
      ? tr('Ricerca automatica', 'Smart Auto-Search')
      : tr('Confronto canvas salvati', 'Compare saved canvases');

  const isPilotCorpus = useMemo(
    () =>
      documentNames.some(d => d.includes('background-tasks')) &&
      documentNames.some(d => d.includes('dependencies')),
    [documentNames],
  );

  const pinnedIndexNodes = useMemo(
    () =>
      graph.nodes.filter(
        n =>
          n.type === 'index_ref' &&
          typeof n.parameters.index_id === 'string' &&
          n.parameters.index_id.length > 0 &&
          n.parameters.index_id !== indexId,
      ),
    [graph.nodes, indexId],
  );

  useEffect(() => {
    const saved = userStorage.getItem(`ragstudio.experiment.${indexId}`) ?? '';
    setExperimentId(saved);
    setReport(null);
    setPlan(null);
    setPendingApply(null);
  }, [indexId]);

  useEffect(() => {
    if (graphsRevision === 0) return;
    api.get<SavedGraphSummary[]>('/api/graphs')
      .then(list => setSavedGraphs(list.filter(g => g.kind === 'query')))
      .catch(() => {});
  }, [graphsRevision]);

  const running = launching || report?.status === 'running';
  useEffect(() => {
    onBusy(running);
  }, [running]);
  useEffect(() => () => onBusy(false), []);

  const refresh = async () => {
    const [rows, experiments, providerList, roles, graphsList] = await Promise.all([
      api<Dataset[]>('/api/datasets'),
      api<typeof history>('/api/experiments'),
      api.get<AIProviderProfile[]>('/api/providers').catch(() => [] as AIProviderProfile[]),
      api.get<RoleDefaults>('/api/providers/roles').catch(() => null),
      api.get<SavedGraphSummary[]>('/api/graphs').catch(() => [] as SavedGraphSummary[]),
    ]);
    setDatasets(rows);
    setHistory(experiments);
    setProviders(providerList);
    setRoleDefaults(roles);
    setSavedGraphs(graphsList.filter(g => g.kind === 'query'));
    setDatasetId(id =>
      rows.some(r => r.id === id)
        ? id
        : (rows.find(r => r.id === userStorage.getItem(datasetKey(indexId)))?.id ?? rows[0]?.id ?? ''),
    );
  };

  useEffect(() => {
    refresh().catch(e => setError(e.message));
    const changed = (event: Event) => {
      const value = (event as CustomEvent<{ indexId: string; datasetId: string }>).detail;
      if (value.indexId === indexId) {
        setDatasetId(value.datasetId);
        refresh().catch(e => setError(e.message));
      }
    };
    window.addEventListener(datasetSelectedEvent, changed);
    return () => window.removeEventListener(datasetSelectedEvent, changed);
  }, [indexId]);

  useEffect(() => {
    if (!experimentId) return;
    userStorage.setItem(`ragstudio.experiment.${indexId}`, experimentId);
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const next = await api<Report>(`/api/experiments/${experimentId}`);
        if (cancelled) return;
        setReport(next);
        setLaunching(false);
        if (next.status === 'running') timer = setTimeout(poll, 650);
        else refresh().catch(e => setError(e.message));
      } catch (e) {
        if (!cancelled) {
          setError((e as Error).message);
          setLaunching(false);
          setReport(previous => (previous ? { ...previous, status: 'unavailable' } : null));
        }
      }
    };
    poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [experimentId]);

  const graphTopologyKey = useMemo(
    () => JSON.stringify({ nodes: graph.nodes, edges: graph.edges }),
    [graph.nodes, graph.edges],
  );
  useEffect(() => {
    if (!indexId || !graph.nodes.length) return;
    let cancelled = false;
    api<AutoTuneSuggestion>('/api/experiments/suggest', {
      graph,
      index_id: indexId,
      preset: smartBudget,
    })
      .then(res => {
        if (!cancelled) setSuggestion(res);
      })
      .catch(() => {
        if (!cancelled) setSuggestion(null);
      });
    return () => {
      cancelled = true;
    };
  }, [indexId, graphTopologyKey, smartBudget, locale]);
  useEffect(() => {
    setPlan(null);
  }, [locale]);

  const passthroughNodes = useMemo(() => passthroughNodesForGraph(graph), [graph]);
  const candidateGraphs = useMemo<SavedGraphCandidateInput[]>(() => {
    const entries: SavedGraphCandidateInput[] = [];
    for (const id of selectedGraphIds) {
      if (id === '__current__') {
        entries.push({ id: '__current__', name: tr('Canvas attuale', 'Current canvas'), graph });
      } else {
        const meta = savedGraphs.find(g => g.id === id);
        const full = loadedGraphs[id];
        if (meta && full) entries.push({ id: meta.id, name: meta.name, graph: full });
      }
    }
    return entries;
  }, [selectedGraphIds, savedGraphs, loadedGraphs, graph, tr]);

  const modeError =
    mode === 'multi_graph' && candidateGraphs.length < 2
      ? tr('Seleziona almeno 2 canvas da confrontare.', 'Select at least 2 canvases to compare.')
      : '';

  const isJudged = isJudgedObjective(objective);
  const chatProviders = useMemo(() => chatCapableProviders(providers), [providers]);
  const judgeModels = useMemo(
    () => chatModelsForProvider(chatProviders, judgeProviderId, roleDefaults?.generation_provider_id),
    [chatProviders, judgeProviderId, roleDefaults],
  );

  const body = buildExperimentRequest({
    name,
    mode,
    smartBudget,
    graph,
    indexId,
    datasetId,
    axes: [],
    structuralToggles: [],
    candidateGraphs,
    objective,
    evaluationK,
    maxVariants: 96,
    maxRuns,
    maxCalls,
    maxTokens,
    perQueryCalls,
    validateTest,
    judgeProviderId,
    judgeModel,
    ignoreCache,
    exhaustive: false,
    stage2TopK: 6,
    constraints: {
      maxMeanMs: maxMeanMsText.trim() ? Number(maxMeanMsText) : null,
      maxCostUsd: maxCostUsdText.trim() ? Number(maxCostUsdText) : null,
      maxErrorRate,
    },
  });
  const serializedBody = JSON.stringify(body);
  const activePlan = plannedBody === serializedBody ? plan : null;
  const blocked = disabled || running || !!busy || embeddingBusy;

  async function action(kind: string, perform: () => Promise<void>) {
    setBusy(kind);
    setError('');
    try {
      await perform();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  }

  async function embedActiveIndex() {
    setEmbeddingBusy(true);
    setError('');
    try {
      const terminal = await startAndPollJob('/api/semantic-index', { index_id: indexId });
      assertJobCompleted(terminal, tr('Creazione embeddings non completata.', 'Embedding creation failed.'));
      await onStatusChanged?.();
      const res = await api<AutoTuneSuggestion>('/api/experiments/suggest', {
        graph,
        index_id: indexId,
        preset: smartBudget,
      });
      setSuggestion(res);
      setPlan(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setEmbeddingBusy(false);
    }
  }

  async function chooseDataset(saved: { id: string }) {
    await refresh();
    setDatasetId(saved.id);
    selectDataset(indexId, saved.id);
  }

  async function toggleSavedGraph(id: string) {
    if (selectedGraphIds.includes(id)) {
      setSelectedGraphIds(prev => prev.filter(item => item !== id));
      return;
    }
    if (selectedGraphIds.length >= 5) return;
    if (id !== '__current__' && !loadedGraphs[id]) {
      const saved = await api<{ graph: Graph }>(`/api/graphs/${id}`);
      setLoadedGraphs(prev => ({ ...prev, [id]: saved.graph }));
    }
    setSelectedGraphIds(prev => [...prev, id]);
  }

  async function requestApply(variantId?: string) {
    if (!report) return;
    const response = await api<ApplyVariantResponse>(`/api/experiments/${report.id}/apply`, {
      graph,
      variant_id: variantId ?? null,
    });
    const outcome = resolveApplyOutcome(response);
    if (outcome.kind === 'confirm_drift') {
      setPendingApply(outcome.pending);
      return;
    }
    onApply(outcome.graph);
  }

  function exportReport() {
    if (!report) return;
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }),
    );
    const a = document.createElement('a');
    a.href = url;
    a.download = locale === 'it' ? `esperimento-${report.id}.json` : `experiment-${report.id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  const noWinnerBanner = useMemo(
    () => (report ? describeNoWinnerBanner(report, locale) : null),
    [report, locale],
  );
  const selectedDataset = datasets.find(d => d.id === datasetId);

  const detectedLevers = useMemo(() => {
    const items: string[] = [];
    if (graph.nodes.some(n => n.type === 'retrieve')) {
      items.push(tr('Top-k retrieval (2–15)', 'Retrieval top-k (2–15)'));
      items.push(tr('Candidati ricerca (10–50)', 'Search candidates (10–50)'));
      if (suggestion?.dense_ready) {
        items.push(tr('Modalità (bm25 / dense / hybrid)', 'Mode (bm25 / dense / hybrid)'));
        items.push(tr('Costante RRF (20–100)', 'RRF constant (20–100)'));
      }
    }
    if (graph.nodes.some(n => n.type === 'context')) {
      items.push(tr('Token contesto (800–4000)', 'Context tokens (800–4000)'));
    }
    if (graph.nodes.some(n => n.type === 'index_ref') && suggestion?.is_pure_bm25 && !suggestion?.dense_ready) {
      items.push(tr('Dimensione chunk (128–768)', 'Chunk size (128–768)'));
    }
    if (graph.nodes.some(n => n.type === 'rerank')) {
      items.push(tr('Rerank top-k & blend', 'Rerank top-k & blend'));
    }
    if (graph.nodes.some(n => n.type === 'mmr')) {
      items.push(tr('Diversità MMR (lambda)', 'MMR diversity (lambda)'));
    }
    if (graph.nodes.some(n => n.type === 'graph_retrieve')) {
      items.push(tr('GraphRAG hop, top-k & peso', 'GraphRAG hops, top-k & weight'));
    }
    if (graph.nodes.some(n => ['agent', 'react_agent', 'self_rag', 'reflection_agent', 'agent_loop'].includes(n.type))) {
      items.push(tr('Passi & tool max agente', 'Agent max steps & tools'));
    }
    for (const node of passthroughNodes) {
      items.push(`${node.id} ON/OFF`);
    }
    return items;
  }, [graph.nodes, suggestion, passthroughNodes, tr]);

  return (
    <section className="panel experiment-panel" aria-label={tr('Ricerca automatica parametri', 'Smart parameter search')}>
      <header className="experiment-heading">
        <div>
          <span className="eyebrow">{tr('RICERCA AUTOMATICA & ESPERIMENTI', 'SMART SEARCH & EXPERIMENTS')}</span>
          <h2>{tr('Trova da solo la configurazione migliore.', 'Automatically find the best configuration.')}</h2>
          <p>
            {tr(
              'Nessuna griglia manuale: AI Studio esplora lo spazio con Warmup stratificato, TPE (ottimizzazione Bayesiana), Successive Halving e Zoom finale.',
              'No manual grids: AI Studio explores the full space using Stratified Warmup, TPE (Bayesian optimization), Successive Halving, and local Zoom.',
            )}
          </p>
        </div>
        <FlaskConical size={27} />
      </header>

      {pinnedIndexNodes.length > 0 && (
        <div className="embeddings-missing-banner" role="alert" style={{ marginBottom: '18px' }}>
          <div className="embeddings-missing-copy">
            <AlertTriangle size={18} />
            <div>
              <strong>
                {tr(
                  'Attenzione: il canvas è fissato a un indice diverso da quello attivo',
                  'Warning: canvas is pinned to a different index than the active workspace index',
                )}
              </strong>
              <p>
                {tr(
                  `Il nodo Indice punta a ${String(pinnedIndexNodes[0].parameters.index_id).slice(0, 8)}, mentre il workspace attivo è ${indexId.slice(0, 8)}. I risultati potrebbero non corrispondere al Golden Dataset.`,
                  `Index node is pinned to ${String(pinnedIndexNodes[0].parameters.index_id).slice(0, 8)}, while active workspace index is ${indexId.slice(0, 8)}. Results may be graded against the wrong corpus.`,
                )}
              </p>
            </div>
          </div>
          <button
            type="button"
            className="primary-button"
            disabled={blocked}
            onClick={() => {
              const unpinned: Graph = {
                ...graph,
                nodes: graph.nodes.map(n => {
                  if (n.type !== 'index_ref' || !n.parameters.index_id) return n;
                  const nextParams = { ...n.parameters };
                  delete nextParams.index_id;
                  return { ...n, parameters: nextParams };
                }),
              };
              onApply(unpinned);
            }}
          >
            {tr('Segui indice attivo', 'Follow active index')}
          </button>
        </div>
      )}

      {mode === 'smart_search' && suggestion && !suggestion.dense_ready && (
        <div className="embeddings-missing-banner" role="status" style={{ marginBottom: '18px' }}>
          <div className="embeddings-missing-copy">
            <AlertTriangle size={18} />
            <div>
              <strong>
                {tr('Mancano ancora gli embeddings su questo indice', 'Embeddings are still missing on this index')}
              </strong>
              <p>
                {tr(
                  'Senza embeddings la ricerca semantica (dense e hybrid) non può funzionare. Clicca qui per generarli subito.',
                  'Without embeddings, dense and hybrid semantic search cannot run. Click here to generate them now.',
                )}
              </p>
            </div>
          </div>
          <button
            type="button"
            className="primary-button"
            disabled={blocked}
            onClick={() => void embedActiveIndex()}
          >
            {embeddingBusy ? <LoaderCircle size={14} className="spin" /> : <Zap size={14} />}
            {embeddingBusy
              ? tr('Creazione embeddings…', 'Creating embeddings…')
              : tr('Crea embeddings ora', 'Embed now')}
          </button>
        </div>
      )}

      {!datasets.length && (
        <div className="autotune-empty-cta" role="region" aria-label={tr('Golden Dataset richiesto', 'Golden Dataset required')}>
          <div>
            <strong>{tr('Serve un Golden Dataset per avviare la ricerca', 'A Golden Dataset is required to run search')}</strong>
            <p>
              {tr(
                'Crea o importa un set di domande (o usa il dataset pilota) per misurare qualità, latenza e costi reali.',
                'Create or import a question dataset (or load the pilot dataset) to evaluate quality, latency, and cost.',
              )}
            </p>
          </div>
          <div className="experiment-actions" style={{ margin: 0 }}>
            {onOpenGoldenDatasets && (
              <button type="button" className="primary-button" disabled={blocked} onClick={onOpenGoldenDatasets}>
                {tr('Crea o importa Golden Dataset', 'Create or import Golden Dataset')}
              </button>
            )}
            {isPilotCorpus && (
              <button
                type="button"
                className="secondary-button"
                disabled={blocked}
                onClick={() =>
                  action('dataset', async () =>
                    chooseDataset(await api('/api/datasets/pilot', { index_id: indexId })),
                  )
                }
              >
                {tr('Usa dataset pilota di esempio', 'Use sample pilot dataset')}
              </button>
            )}
          </div>
        </div>
      )}

      <div className="experiment-step-card">
        <div className="experiment-step-head">
          <span className="experiment-step-badge">1</span>
          <div>
            <h3>{tr('Cosa vuoi testare', 'What do you want to test?')}</h3>
            <small>
              {tr(
                'Lascia che AI Studio ottimizzi il canvas automaticamente, oppure confronta più canvas salvati.',
                'Let AI Studio auto-optimize the current canvas, or compare saved canvases head-to-head.',
              )}
            </small>
          </div>
        </div>
        <div className="experiment-mode-cards" role="group" aria-label={tr('Modalità esperimento', 'Experiment mode')}>
          <button
            type="button"
            className={`autotune-preset-card ${mode === 'smart_search' ? 'active' : ''}`}
            aria-pressed={mode === 'smart_search'}
            disabled={blocked}
            onClick={() => setMode('smart_search')}
          >
            <strong>
              <Sparkles size={13} style={{ verticalAlign: 'middle', marginRight: '5px' }} />
              {tr('Ricerca Automatica (Smart Search)', 'Smart Auto-Search')}
            </strong>
            <span>
              {tr(
                'Esplora in autonomia tante configurazioni: scarta subito le deboli e affina le migliori.',
                'Automatically explores dozens of configs: prunes weak ones early and zooms in on the best.',
              )}
            </span>
          </button>
          <button
            type="button"
            className={`autotune-preset-card ${mode === 'multi_graph' ? 'active' : ''}`}
            aria-pressed={mode === 'multi_graph'}
            disabled={blocked}
            onClick={() => setMode('multi_graph')}
          >
            <strong>{tr('Confronta canvas salvati', 'Compare saved canvases')}</strong>
            <span>
              {tr(
                'Metti a confronto diretto da 2 a 5 architetture diverse salvate con nome.',
                'Run a head-to-head comparison across 2–5 named saved architectures.',
              )}
            </span>
          </button>
        </div>
      </div>

      <div className="experiment-step-card">
        <div className="experiment-step-head">
          <span className="experiment-step-badge">2</span>
          <div>
            <h3>{tr('Dataset e obiettivo', 'Dataset & goal')}</h3>
            <small>
              {tr(
                'Le domande di valutazione e la metrica con cui scegliere la configurazione vincente.',
                'The evaluation questions and the metric used to pick the winner.',
              )}
            </small>
          </div>
        </div>
        <div className="experiment-columns">
          <div>
            <label>
              {tr('Golden Dataset di valutazione', 'Evaluation Golden Dataset')}
              <select
                aria-label={tr('Dataset di valutazione', 'Evaluation dataset')}
                disabled={blocked}
                value={datasetId}
                onChange={e => {
                  setDatasetId(e.target.value);
                  selectDataset(indexId, e.target.value);
                }}
              >
                <option value="">{tr('Scegli o crea un dataset', 'Choose or create a dataset')}</option>
                {datasets.map(d => (
                  <option key={d.id} value={d.id}>
                    {d.name} · {d.questions_count} {tr('domande', 'questions')}
                  </option>
                ))}
              </select>
            </label>
            {selectedDataset && (
              <p className="experiment-hint">
                <strong>{selectedDataset.dev_count}</strong> {tr('domande per ottimizzare', 'questions to tune')} ·{' '}
                <strong>{selectedDataset.test_count}</strong> {tr('per verifica finale', 'for final check')} ·{' '}
                {selectedDataset.annotated_count} {tr('con evidenze', 'with evidence')}
              </p>
            )}
            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', marginTop: '8px' }}>
              {isPilotCorpus && (
                <button
                  type="button"
                  className="secondary-button"
                  disabled={blocked}
                  onClick={() =>
                    action('dataset', async () =>
                      chooseDataset(await api('/api/datasets/pilot', { index_id: indexId })),
                    )
                  }
                >
                  {tr('Usa dataset pilota di esempio', 'Use sample pilot dataset')}
                </button>
              )}
              {onOpenGoldenDatasets && (
                <button type="button" className="text-button" disabled={blocked} onClick={onOpenGoldenDatasets}>
                  {tr('Gestisci Golden Dataset →', 'Manage Golden Datasets →')}
                </button>
              )}
            </div>
          </div>
          <div>
            <label>
              {tr('Obiettivo da massimizzare', 'Objective to maximize')}
              <select
                aria-label={tr('Obiettivo esperimento', 'Experiment objective')}
                value={objective}
                disabled={blocked}
                onChange={e => setObjective(e.target.value)}
              >
                {Object.entries(objectives).map(([id, label]) => (
                  <option key={id} value={id}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <small>
              {isJudged
                ? tr(
                    'Genera le risposte e usa un modello LLM giudice per valutare fedeltà, pertinenza o correttezza.',
                    'Generates answers and uses an LLM judge to score faithfulness, relevance, or correctness.',
                  )
                : tr(
                    'Valuta qualità e ordine delle fonti recuperate (veloce e a costo $0 per prove BM25/locali).',
                    'Evaluates retrieved evidence quality and ranking (fast and $0 for BM25/local trials).',
                  )}
            </small>
            {isJudged && (
              <>
                <p className="experiment-note">
                  {configured || chatProviders.some(p => p.kind !== 'openrouter')
                    ? tr('I consumi rientrano nei limiti complessivi.', 'Usage counts toward overall limits.')
                    : tr('Configura prima un Provider AI nelle Impostazioni.', 'Configure an AI Provider in Settings first.')}
                </p>
                <label>
                  {tr('Provider giudice (opzionale)', 'Judge provider (optional)')}
                  <select
                    aria-label={tr('Provider giudice', 'Judge provider')}
                    disabled={blocked}
                    value={judgeProviderId}
                    onChange={e => setJudgeProviderId(e.target.value)}
                  >
                    <option value="">{tr('Predefinito workspace (generation)', 'Default workspace (generation)')}</option>
                    {chatProviders.map(p => (
                      <option key={p.id} value={p.id}>
                        {p.name} · {PROVIDER_KIND_LABELS[p.kind]}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {tr('Modello giudice (opzionale)', 'Judge model (optional)')}
                  <input
                    aria-label={tr('Modello giudice', 'Judge model')}
                    list="experiment-judge-models"
                    disabled={blocked}
                    value={judgeModel}
                    placeholder={tr('Predefinito del profilo/ruolo', 'Profile/role default')}
                    onChange={e => setJudgeModel(e.target.value)}
                  />
                  <datalist id="experiment-judge-models">
                    {judgeModels.map(model => (
                      <option key={model.id} value={model.id} />
                    ))}
                  </datalist>
                </label>
              </>
            )}
          </div>
        </div>
        <MetricsGuide />
      </div>

      <div className="experiment-step-card">
        <div className="experiment-step-head">
          <span className="experiment-step-badge">3</span>
          <div>
            <h3>
              {mode === 'smart_search'
                ? tr('Budget di ricerca e avvio', 'Search budget & run')
                : tr('Canvas da confrontare e avvio', 'Canvases to compare & run')}
            </h3>
            <small>
              {mode === 'smart_search'
                ? tr(
                    'Scegli quanto in profondità far cercare AI Studio e clicca Avvia.',
                    'Choose how deeply AI Studio should search and click Run.',
                  )
                : tr(
                    'Seleziona da 2 a 5 canvas salvati e clicca Avvia confronto.',
                    'Select 2–5 saved canvases and click Run.',
                  )}
            </small>
          </div>
        </div>

        {mode === 'smart_search' ? (
          <>
            <div className="autotune-presets" role="group" aria-label={tr('Budget Smart Search', 'Smart Search budget')}>
              {(
                [
                  [
                    'fast',
                    tr('Veloce', 'Fast'),
                    tr('~20 configurazioni · 5 domande Fase 1 + Zoom', '~20 configs · 5 Stage-1 questions + Zoom'),
                  ],
                  [
                    'balanced',
                    tr('Bilanciato', 'Balanced'),
                    tr('~45 configurazioni · 6 domande Fase 1 + Zoom', '~45 configs · 6 Stage-1 questions + Zoom'),
                  ],
                  [
                    'thorough',
                    tr('Approfondito', 'Thorough'),
                    tr('~90 configurazioni · 8 domande Fase 1 + Zoom', '~90 configs · 8 Stage-1 questions + Zoom'),
                  ],
                ] as const
              ).map(([id, title, desc]) => (
                <button
                  type="button"
                  key={id}
                  disabled={blocked}
                  aria-pressed={smartBudget === id}
                  className={`autotune-preset-card ${smartBudget === id ? 'active' : ''}`}
                  onClick={() => setSmartBudget(id)}
                >
                  <strong>{title}</strong>
                  <span>{desc}</span>
                </button>
              ))}
            </div>
            {detectedLevers.length > 0 && (
              <div style={{ marginTop: '12px' }}>
                <small style={{ display: 'block', marginBottom: '6px' }}>
                  {tr(
                    'Parametri rilevati che AI Studio ottimizzerà automaticamente:',
                    'Detected parameters AI Studio will optimize automatically:',
                  )}
                </small>
                <div className="picker-chip-row">
                  {detectedLevers.map(item => (
                    <span className="tag" key={item}>
                      {item}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </>
        ) : (
          <>
            <div className="picker-chip-row">
              <button
                type="button"
                disabled={blocked}
                className={`picker-chip ${selectedGraphIds.includes('__current__') ? 'active' : ''}`}
                onClick={() => toggleSavedGraph('__current__')}
              >
                {tr('Canvas attuale', 'Current canvas')}
              </button>
              {savedGraphs.map(g => (
                <button
                  type="button"
                  key={g.id}
                  disabled={blocked}
                  className={`picker-chip ${selectedGraphIds.includes(g.id) ? 'active' : ''}`}
                  onClick={() => action('graphs', () => toggleSavedGraph(g.id))}
                >
                  {g.name}
                </button>
              ))}
            </div>
          </>
        )}

        {modeError && <p role="status">{modeError}</p>}

        <details className="experiment-limits">
          <summary>{tr('Limiti, vincoli e opzioni avanzate', 'Limits, constraints & advanced options')}</summary>
          <div className="experiment-columns">
            {(
              [
                [tr('k fisso per la valutazione', 'Fixed k for evaluation'), evaluationK, setEvaluationK, 1, 20],
                [tr('Massimo chiamate per singola run', 'Max calls per single run'), perQueryCalls, setPerQueryCalls, 1, 30],
                [tr('Massimo chiamate API esperimento', 'Max experiment API calls'), maxCalls, setMaxCalls, 0, 2000],
                [tr('Budget token stimati esperimento', 'Experiment estimated token budget'), maxTokens, setMaxTokens, 1000, 10000000],
              ] as const
            ).map(([label, value, setter, min, max]) => (
              <label key={label}>
                {label}
                <input
                  aria-label={label}
                  type="number"
                  value={value}
                  min={min}
                  max={max}
                  disabled={blocked}
                  onChange={e => setter(Number(e.target.value))}
                />
              </label>
            ))}
            <label>
              {tr('Latenza media max (ms, opzionale)', 'Max mean latency (ms, optional)')}
              <input
                aria-label={tr('Latenza media massima ms', 'Max mean latency ms')}
                type="number"
                min="1"
                step="50"
                placeholder={tr('es. 2500', 'e.g. 2500')}
                disabled={blocked}
                value={maxMeanMsText}
                onChange={e => setMaxMeanMsText(e.target.value)}
              />
            </label>
            <label>
              {tr('Costo medio max ($/query, opzionale)', 'Max mean cost ($/query, optional)')}
              <input
                aria-label={tr('Costo medio massimo USD', 'Max mean cost USD')}
                type="number"
                min="0"
                step="0.001"
                placeholder={tr('es. 0.02', 'e.g. 0.02')}
                disabled={blocked}
                value={maxCostUsdText}
                onChange={e => setMaxCostUsdText(e.target.value)}
              />
            </label>
            <label>
              {tr('Error rate max (0–1)', 'Max error rate (0–1)')}
              <input
                aria-label={tr('Error rate massimo', 'Max error rate')}
                type="number"
                min="0"
                max="1"
                step="0.05"
                disabled={blocked}
                value={maxErrorRate}
                onChange={e => setMaxErrorRate(Number(e.target.value))}
              />
            </label>
          </div>
          <label className="studio-checkbox">
            <input
              type="checkbox"
              checked={validateTest}
              disabled={blocked}
              onChange={e => setValidateTest(e.target.checked)}
            />
            {tr(
              'Verifica vincitore e baseline sulle domande test separate',
              'Validate winner and baseline on held-out test split',
            )}
          </label>
          <label className="studio-checkbox">
            <input
              type="checkbox"
              checked={ignoreCache}
              disabled={blocked}
              onChange={e => setIgnoreCache(e.target.checked)}
            />
            {tr('Ignora cache', 'Ignore cache')}
          </label>
        </details>

        {selectedDataset && !modeError && (
          <div className="experiment-live-recap" role="status">
            <strong>{tr('Cosa succederà al lancio', 'What will happen when you run')}</strong>
            <p>
              {mode === 'smart_search'
                ? tr(
                    `Esplorerò automaticamente fino a ~${SMART_BUDGET_TRIALS[smartBudget]} configurazioni su ${selectedDataset.dev_count} domande di «${selectedDataset.name}» (Warmup stratificato → TPE → Successive Halving → Zoom locale) per massimizzare ${objectives[objective] ?? objective}.`,
                    `Automatically exploring up to ~${SMART_BUDGET_TRIALS[smartBudget]} configs on ${selectedDataset.dev_count} questions from «${selectedDataset.name}» (Stratified Warmup → TPE → Successive Halving → Local Zoom) to maximize ${objectives[objective] ?? objective}.`,
                  )
                : tr(
                    `Confronterò ${candidateGraphs.length} canvas salvati su ${selectedDataset.dev_count} domande di «${selectedDataset.name}» per massimizzare ${objectives[objective] ?? objective}.`,
                    `Comparing ${candidateGraphs.length} saved canvases on ${selectedDataset.dev_count} questions from «${selectedDataset.name}» to maximize ${objectives[objective] ?? objective}.`,
                  )}
            </p>
          </div>
        )}

        <div className="experiment-actions">
          <button
            type="button"
            className="primary-button"
            disabled={blocked || !datasetId || !!modeError}
            onClick={async () => {
              setLaunching(true);
              setReport(null);
              setPendingApply(null);
              setError('');
              try {
                const planToRun = await api<Plan>('/api/experiments/plan', body);
                setPlan(planToRun);
                setPlannedBody(serializedBody);
                if (!planToRun.can_run) {
                  setLaunching(false);
                  return;
                }
                const value = await api<{ id: string }>('/api/experiments', body);
                setExperimentId(value.id);
              } catch (e) {
                setError((e as Error).message);
                setLaunching(false);
              }
            }}
          >
            {running ? <LoaderCircle size={14} className="spin" /> : <Sparkles size={14} />}
            {mode === 'smart_search'
              ? tr('Avvia ricerca automatica', 'Start Smart Search')
              : tr('Avvia confronto', 'Run comparison')}
          </button>
          {running && (
            <button
              type="button"
              className="secondary-button"
              disabled={!experimentId}
              onClick={() =>
                action('cancel', async () => {
                  await api(`/api/experiments/${experimentId}/cancel`, {});
                })
              }
            >
              <Square size={13} />
              {tr('Interrompi', 'Stop')}
            </button>
          )}
        </div>

        {activePlan && (
          <div className="experiment-plan">
            <strong>
              {activePlan.variant_count} {tr('configurazioni', 'configurations')} · {activePlan.dev_questions}{' '}
              {tr('domande dev', 'dev questions')} · {tr('durata stimata', 'est. duration')}{' '}
              {estimateDurationLabel(activePlan.max_runs, activePlan.estimated_cache_hits ?? 0, isJudged, locale)}
            </strong>
            {activePlan.pruning?.reason && <p>{activePlan.pruning.reason}</p>}
            {activePlan.warnings.map(w => (
              <p key={w}>{w}</p>
            ))}
          </div>
        )}
        {error && (
          <p className="integration-error" role="alert">
            {error}
          </p>
        )}
      </div>

      {!!history.length && (
        <label>
          {tr('Esperimenti salvati', 'Saved experiments')}
          <select
            aria-label={tr('Esperimenti salvati', 'Saved experiments')}
            disabled={running}
            value={experimentId}
            onChange={e => {
              setReport(null);
              setPendingApply(null);
              setExperimentId(e.target.value);
            }}
          >
            <option value="">{tr('Scegli un esperimento', 'Choose an experiment')}</option>
            {history.map(h => (
              <option key={h.id} value={h.id}>
                {h.name} · {states[h.status] ?? h.status} · {h.id.slice(0, 6)}
              </option>
            ))}
          </select>
        </label>
      )}

      {report && (
        <section className="experiment-results">
          <div className="studio-result-heading">
            <div>
              <span className={`tag ${report.status === 'completed' ? 'green' : 'orange'}`}>
                {states[report.status] ?? report.status}
              </span>
              <h3>{report.name}</h3>
            </div>
            <button type="button" className="secondary-button" onClick={exportReport}>
              <ArrowDownToLine size={14} />
              {tr('Esporta risultati', 'Export results')}
            </button>
          </div>
          <p>
            {report.variants.length} {tr('configurazioni esplorate', 'configs explored')} ·{' '}
            {report.variants.reduce((sum, v) => sum + v.rows.length, 0)} {tr('prove dev eseguite', 'dev trials completed')}
            {typeof report.cache_hits === 'number'
              ? ` · ${report.cache_hits} cache hit / ${report.cache_misses ?? 0} miss`
              : ''}
          </p>
          {report.status === 'running' && (() => {
            const doneTrials = report.variants.reduce((sum, v) => sum + v.rows.length, 0);
            const totalTarget = Math.max(1, report.plan.max_runs || doneTrials || 1);
            const pct = Math.min(100, Math.round((doneTrials / totalTarget) * 100));
            const lastPhase = report.variants[report.variants.length - 1]?.phase ?? 'baseline';
            const bestSoFar = report.variants
              .map(v => v.summary?.score)
              .filter((s): s is number => typeof s === 'number')
              .sort((a, b) => b - a)[0];
            return (
              <div className="experiment-live-progress" role="status">
                <div className="experiment-live-progress-meta">
                  <span className="tag purple">
                    {lastPhase === 'zoom'
                      ? tr('Zoom locale', 'Local Zoom')
                      : lastPhase === 'tpe'
                        ? tr('TPE Bayesiano', 'Bayesian TPE')
                        : lastPhase === 'warmup'
                          ? tr('Warmup stratificato', 'Stratified Warmup')
                          : tr('Baseline', 'Baseline')}
                  </span>
                  <span>{pct}% · {doneTrials} / {totalTarget} {tr('prove', 'trials')}</span>
                  {bestSoFar != null && (
                    <strong>{tr('Miglior score finora', 'Best score so far')}: {score(bestSoFar, locale)}</strong>
                  )}
                </div>
                <progress max={totalTarget} value={Math.min(doneTrials, totalTarget)} />
              </div>
            );
          })()}
          {report.error && <p role="alert">{report.error}</p>}
          {noWinnerBanner && (
            <div className="experiment-plan" role="status">
              <strong>{noWinnerBanner.title}</strong>
              <p>{noWinnerBanner.body}</p>
            </div>
          )}
          {pendingApply && (
            <div className="experiment-plan" role="alert">
              <p>
                {tr(
                  `Il grafo nel canvas è cambiato dopo l'esperimento: applicare comunque «${pendingApply.label}»?`,
                  `The canvas graph changed after this experiment: overwrite draft with «${pendingApply.label}»?`,
                )}
              </p>
              <div className="experiment-actions">
                <button
                  type="button"
                  className="primary-button"
                  onClick={() => {
                    onApply(pendingApply.graph);
                    setPendingApply(null);
                  }}
                >
                  {tr('Conferma applicazione', 'Confirm apply')}
                </button>
                <button type="button" className="secondary-button" onClick={() => setPendingApply(null)}>
                  {tr('Annulla', 'Cancel')}
                </button>
              </div>
            </div>
          )}
          {report.best && (
            <div className="experiment-recommendation">
              <Check size={19} />
              <div>
                <strong>
                  {report.best.variant_id === 'baseline'
                    ? tr(
                        'La configurazione attuale resta la migliore tra quelle esplorate.',
                        'Current configuration remains the best among explored configs.',
                      )
                    : `${tr('Configurazione migliore trovata', 'Best configuration found')}: ${report.best.variant_id}`}
                </strong>
                <p>
                  {tr('Punteggio dev', 'Dev score')} {score(report.best.score, locale)} · baseline{' '}
                  {score(report.best.baseline_score, locale)} · {tr('differenza', 'delta')}{' '}
                  {score(report.best.improvement, locale)}
                </p>
                <small>{report.best.reason}</small>
              </div>
              <button
                type="button"
                className="primary-button"
                disabled={blocked}
                onClick={() => action('apply', () => requestApply())}
              >
                {tr('Applica al Flowgraph', 'Apply to Flowgraph')}
              </button>
            </div>
          )}
          <div className="experiment-table-controls">
            <label className="studio-checkbox">
              <input
                type="checkbox"
                checked={finalistsOnly}
                onChange={e => setFinalistsOnly(e.target.checked)}
              />
              {tr('Mostra solo finalisti (nascondi scartati Fase 1)', 'Show finalists only (hide Stage 1 pruned)')}
            </label>
          </div>
          <div className="experiment-table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{tr('Posizione', 'Rank')}</th>
                  <th>{tr('Configurazione', 'Configuration')}</th>
                  <th>{tr('Punteggio dev', 'Dev score')}</th>
                  <th>{tr('Domande valutate', 'Evaluated questions')}</th>
                  <th>{tr('Tempo medio', 'Mean latency')}</th>
                  <th>{tr('Costo medio / query', 'Mean cost / query')}</th>
                  <th>{tr('Azione', 'Action')}</th>
                </tr>
              </thead>
              <tbody>
                {[...report.variants]
                  .filter(v => !finalistsOnly || !v.pruned || v.id === 'baseline')
                  .sort((a, b) => {
                    if (a.rank != null || b.rank != null) return (a.rank ?? 999) - (b.rank ?? 999);
                    return (b.summary?.score ?? -1) - (a.summary?.score ?? -1);
                  })
                  .map(v => (
                    <tr key={v.id}>
                      <td>{v.rank ?? '—'}</td>
                      <td>
                        <strong>{v.id === 'baseline' ? v.label : `${v.id} · ${v.label}`}</strong>{' '}
                        {v.pareto && <span className="tag green">Pareto</span>}{' '}
                        {v.phase === 'zoom' && <span className="tag purple">Zoom</span>}{' '}
                        {v.constraints_passed === false && (
                          <span className="tag orange">
                            {tr('Fuori vincoli', 'Violates constraints')}: {(v.constraint_violations ?? []).join(', ')}
                          </span>
                        )}{' '}
                        {v.pruned && <span className="tag orange">{tr('Scartata (Fase 1)', 'Pruned (Stage 1)')}</span>}
                        <small>
                          {v.changes.map(c => `${c.node_id}.${c.field} = ${JSON.stringify(c.value)}`).join(' · ')}
                        </small>
                        {v.stage1_score != null && v.pruned && (
                          <small>
                            {tr('Score Fase 1', 'Stage 1 score')}: {score(v.stage1_score, locale)}
                          </small>
                        )}
                        {v.error && <small className="integration-error">{v.error}</small>}
                      </td>
                      <td>{score(v.summary?.score, locale)}</td>
                      <td>
                        {v.summary?.scored_questions ?? 0} /{' '}
                        {v.summary?.expected_questions ?? report.plan.dev_questions}
                      </td>
                      <td>{v.summary?.mean_ms != null ? `${v.summary.mean_ms.toFixed(0)} ms` : '—'}</td>
                      <td>
                        {v.summary?.mean_cost_usd != null ? (
                          <>
                            {`$${v.summary.mean_cost_usd.toFixed(6)}`}
                            {v.summary?.cost_usd != null && (
                              <small>
                                {tr('Totale', 'Total')}: ${v.summary.cost_usd.toFixed(6)}
                              </small>
                            )}
                          </>
                        ) : (
                          tr('Non disponibile', 'Not available')
                        )}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="secondary-button"
                          disabled={blocked || !!v.error || !v.summary?.scored_questions}
                          onClick={() => action(`apply-${v.id}`, () => requestApply(v.id))}
                        >
                          {tr('Applica', 'Apply')}
                        </button>
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
          {!!report.holdout?.length && (
            <div className="experiment-holdout">
              <h3>{tr('Verifica sul test separato', 'Held-out test verification')}</h3>
              {report.holdout.map(h => (
                <p key={h.variant_id}>
                  {h.variant_id}: {score(h.summary.score, locale)} · {h.summary.scored_questions} /{' '}
                  {h.summary.expected_questions} {tr('domande valutate', 'evaluated questions')}
                </p>
              ))}
              <small>
                {tr(
                  'Questi risultati non sono stati usati per scegliere il vincitore.',
                  'These results were not used to pick the winner.',
                )}
              </small>
            </div>
          )}
          <details>
            <summary>{tr('Apri le singole prove e gli errori', 'Open individual trials & errors')}</summary>
            {report.variants.map(v => (
              <div key={v.id}>
                <strong>{v.id}</strong>
                {v.rows.map(r => (
                  <div className="experiment-trial" key={r.run_id}>
                    <span>
                      {r.question_id} · {score(r.score, locale)} · {r.error ?? r.status}
                      {r.cached ? ' · Cached' : ''}
                    </span>
                    <button type="button" className="text-button" disabled={running} onClick={() => onInspect(r.run_id)}>
                      {tr('Apri run', 'Open run')}
                    </button>
                  </div>
                ))}
              </div>
            ))}
          </details>
        </section>
      )}
    </section>
  );
}
