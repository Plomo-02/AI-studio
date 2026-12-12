import { useEffect, useMemo, useState } from 'react';
import { ArrowDownToLine, Check, FlaskConical, LoaderCircle, Plus, Square, Trash2 } from 'lucide-react';
import { api } from './api';
import { MetricsGuide, getObjectives } from './MetricsGuide';
import { userStorage } from './userStorage';
import { DatasetEditor } from './DatasetEditor';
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
  type ExperimentAxisInput,
  type ExperimentMode,
  type SavedGraphCandidateInput,
  buildExperimentRequest,
  chatCapableProviders,
  chatModelsForProvider,
  describeNoWinnerBanner,
  estimateDurationLabel,
  estimateVariantCount,
  isJudgedObjective,
  passthroughNodesForGraph,
  resolveApplyOutcome,
  suggestionToAxes,
  toggleAxisChipValue,
} from './experimentHelpers';

type Dataset = { id: string; name: string; questions_count: number; dev_count: number; test_count: number; annotated_count: number; reference_count: number };
type SavedGraphSummary = { id: string; name: string; kind: string };
type Axis = { node_id: string; field: string; text: string };
type Trial = { question_id: string; run_id: string; score: number | null; status: string; cached?: boolean; error?: string };
type Summary = { complete: boolean; score: number | null; mean_ms: number | null; cost_usd: number | null; mean_cost_usd?: number | null; error_rate?: number; scored_questions: number; expected_questions: number };
type Variant = { id: string; label: string; changes: { node_id: string; field: string; value: unknown }[]; error?: string; rows: Trial[]; rank?: number; stage?: number; pruned?: boolean; prune_reason?: string; stage1_score?: number | null; pareto?: boolean; constraints_passed?: boolean; constraint_violations?: string[]; summary?: Summary };
type JudgeMetadata = { provider_id: string | null; model: string | null } | null;
type PruningInfo = { active: boolean; stage1_questions: number; total_dev_questions?: number; finalists_limit: number; pregen_screening: boolean; stage1_objective?: string; reason?: string | null };
type Plan = { variant_count: number; dev_questions: number; test_questions: number; ignored_questions: number; max_runs: number; max_api_calls_estimate: number; estimated_cache_hits?: number; pruning?: PruningInfo; judge?: JudgeMetadata; warnings: string[]; can_run: boolean; variants: { id: string; error?: string; contextual_calls?: number }[] };
type Report = { id: string; name: string; status: string; error?: string; plan: Plan; judge?: JudgeMetadata; pruning?: PruningInfo; cache_hits?: number; cache_misses?: number; variants: Variant[]; warnings?: string[]; budget?: { requests_reserved: number; estimated_tokens_reserved: number }; constraint_summary?: { active: boolean; evaluated: number; passed: number; excluded_by: Record<string, number> }; no_winner_reason?: string | null; best?: { variant_id: string; score: number; baseline_score: number | null; improvement: number | null; reason: string } | null; holdout?: { variant_id: string; summary: Summary }[] };
function getStates(locale: Locale): Record<string, string> {
  return locale === 'it'
    ? {
        running: 'Esperimento in corso',
        completed: 'Confronto completato',
        cancelled: 'Interrotto',
        budget_exhausted: 'Limite di chiamate o token raggiunto',
        interrupted: 'Server riavviato',
        failed: 'Esperimento non completato',
        unavailable: 'Monitoraggio non disponibile',
      }
    : {
        running: 'Experiment running',
        completed: 'Comparison completed',
        cancelled: 'Interrupted',
        budget_exhausted: 'Call or token limit reached',
        interrupted: 'Server restarted',
        failed: 'Experiment failed',
        unavailable: 'Monitoring unavailable',
      };
}

const score = (value: number | null | undefined, locale: Locale = 'en') =>
  value == null ? '—' : value.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US', { maximumFractionDigits: 4 });

export function ExperimentPanel({ graph, indexId, documentNames, definitions, disabled, configured, onBusy, onApply, onInspect, onOpenGoldenDatasets }: { graph: Graph; indexId: string; documentNames: string[]; definitions: NodeDefinition[]; disabled: boolean; configured: boolean; onBusy: (value: boolean) => void; onApply: (graph: Graph) => void; onInspect: (id: string) => void; onOpenGoldenDatasets?: () => void }) {
  const { tr, locale } = useUIPreferences();
  const objectives = getObjectives(locale);
  const states = getStates(locale);
  const [datasets, setDatasets] = useState<Dataset[]>([]), [datasetId, setDatasetId] = useState(() => userStorage.getItem(datasetKey(indexId)) ?? '');
  const [history, setHistory] = useState<{ id: string; name: string; status: string }[]>([]);
  const [experimentId, setExperimentId] = useState(() => userStorage.getItem(`ragstudio.experiment.${indexId}`) ?? '');
  const [report, setReport] = useState<Report | null>(null), [launching, setLaunching] = useState(false);
  const [viewMode, setViewMode] = useState<'guided' | 'advanced'>('guided');
  const [preset, setPreset] = useState<AutoTunePreset>('balanced');
  const [suggestion, setSuggestion] = useState<AutoTuneSuggestion | null>(null);
  const [guidedAxes, setGuidedAxes] = useState<ExperimentAxisInput[]>([]);
  const [suggestLoading, setSuggestLoading] = useState(false);
  const [customChipInputs, setCustomChipInputs] = useState<Record<string, string>>({});
  const [mode, setMode] = useState<ExperimentMode>('single_graph');
  const [name, setName] = useState(() => tr('Confronto parametri', 'Parameter sweep')), [objective, setObjective] = useState('evidence_recall_at_5');
  const initialNode = graph.nodes.find(n => n.type === 'retrieve') ?? graph.nodes.find(n => ['agent', 'react_agent', 'self_rag', 'agent_loop'].includes(n.type)) ?? graph.nodes[0];
  const [axes, setAxes] = useState<Axis[]>([{ node_id: initialNode?.id ?? '', field: initialNode?.type === 'retrieve' ? 'top_k' : 'max_steps', text: initialNode?.type === 'retrieve' ? '[3, 5, 10]' : '[1, 2, 3]' }]);
  const [offToggles, setOffToggles] = useState<Record<string, boolean>>({});
  const [savedGraphs, setSavedGraphs] = useState<SavedGraphSummary[]>([]);
  const [selectedGraphIds, setSelectedGraphIds] = useState<string[]>(['__current__']);
  const [loadedGraphs, setLoadedGraphs] = useState<Record<string, Graph>>({});
  const [pendingApply, setPendingApply] = useState<ApplyVariantResponse | null>(null);
  const [perQueryCalls, setPerQueryCalls] = useState(12);
  const [maxCalls, setMaxCalls] = useState(100), [maxTokens, setMaxTokens] = useState(1000000), [maxRuns, setMaxRuns] = useState(300), [maxVariants, setMaxVariants] = useState(32), [evaluationK, setEvaluationK] = useState(5), [validateTest, setValidateTest] = useState(true);
  const [ignoreCache, setIgnoreCache] = useState(false), [exhaustive, setExhaustive] = useState(false), [stage2TopK, setStage2TopK] = useState(5);
  const [maxMeanMsText, setMaxMeanMsText] = useState(''), [maxCostUsdText, setMaxCostUsdText] = useState(''), [maxErrorRate, setMaxErrorRate] = useState(0);
  const [providers, setProviders] = useState<AIProviderProfile[]>([]), [roleDefaults, setRoleDefaults] = useState<RoleDefaults | null>(null);
  const [judgeProviderId, setJudgeProviderId] = useState(''), [judgeModel, setJudgeModel] = useState('');
  const [plan, setPlan] = useState<Plan | null>(null), [plannedBody, setPlannedBody] = useState(''), [busy, setBusy] = useState(''), [error, setError] = useState('');
  const running = launching || report?.status === 'running';
  useEffect(() => { onBusy(running); }, [running]);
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
    setDatasetId(id => rows.some(r => r.id === id) ? id : rows.find(r => r.id === userStorage.getItem(datasetKey(indexId)))?.id ?? rows[0]?.id ?? '');
  };
  useEffect(() => { refresh().catch(e => setError(e.message)); const changed = (event: Event) => { const value = (event as CustomEvent<{ indexId: string; datasetId: string }>).detail; if (value.indexId === indexId) { setDatasetId(value.datasetId); refresh().catch(e => setError(e.message)); } }; window.addEventListener(datasetSelectedEvent, changed); return () => window.removeEventListener(datasetSelectedEvent, changed); }, [indexId]);
  useEffect(() => {
    if (!experimentId) return;
    userStorage.setItem(`ragstudio.experiment.${indexId}`, experimentId);
    let cancelled = false; let timer: ReturnType<typeof setTimeout>;
    const poll = async () => { try { const next = await api<Report>(`/api/experiments/${experimentId}`); if (cancelled) return; setReport(next); setLaunching(false); if (next.status === 'running') timer = setTimeout(poll, 650); else refresh().catch(e => setError(e.message)); } catch (e) { if (!cancelled) { setError((e as Error).message); setLaunching(false); setReport(previous => previous ? { ...previous, status: 'unavailable' } : null); } } };
    poll(); return () => { cancelled = true; clearTimeout(timer); };
  }, [experimentId]);
  const graphTopologyKey = useMemo(() => JSON.stringify({ nodes: graph.nodes, edges: graph.edges }), [graph.nodes, graph.edges]);
  useEffect(() => {
    if (viewMode !== 'guided' || mode !== 'single_graph' || !indexId || !graph.nodes.length) return;
    let cancelled = false;
    setSuggestLoading(true);
    api<AutoTuneSuggestion>('/api/experiments/suggest', { graph, index_id: indexId, preset })
      .then(res => {
        if (cancelled) return;
        setSuggestion(res);
        setGuidedAxes(suggestionToAxes(res));
        const nextOff: Record<string, boolean> = {};
        for (const toggle of res.structural_toggles) {
          if (toggle.values.includes(false)) nextOff[toggle.node_id] = true;
        }
        setOffToggles(nextOff);
        setMaxVariants(res.limits.max_variants);
        setStage2TopK(res.limits.stage2_top_k);
        setExhaustive(res.limits.exhaustive);
        setValidateTest(res.limits.validate_test);
      })
      .catch(() => {
        if (!cancelled) setSuggestion(null);
      })
      .finally(() => {
        if (!cancelled) setSuggestLoading(false);
      });
    return () => { cancelled = true; };
  }, [indexId, graphTopologyKey, preset, viewMode, mode]);
  const passthroughNodes = useMemo(() => passthroughNodesForGraph(graph), [graph]);
  const structuralToggles = useMemo(
    () => passthroughNodes.filter(n => offToggles[n.id]).map(n => ({ node_id: n.id, values: [true, false] })),
    [passthroughNodes, offToggles],
  );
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
  const parsed = useMemo(() => {
    if (mode === 'multi_graph') {
      if (candidateGraphs.length < 2) return { values: [], error: tr('Seleziona almeno 2 grafi da confrontare.', 'Select at least 2 graphs to compare.') };
      return { values: [], error: '' };
    }
    if (viewMode === 'guided') {
      if (!guidedAxes.length && !structuralToggles.length) {
        return { values: [], error: tr('Attiva almeno un parametro o toggle da confrontare.', 'Enable at least one parameter or toggle to evaluate.') };
      }
      return { values: guidedAxes, error: '' };
    }
    try {
      return {
        values: axes.map(axis => {
          const values = JSON.parse(axis.text);
          if (!Array.isArray(values) || !values.length) throw new Error(tr('Ogni parametro richiede un elenco JSON non vuoto.', 'Each parameter requires a non-empty JSON array.'));
          return { node_id: axis.node_id, field: axis.field, values };
        }),
        error: '',
      };
    } catch (e) {
      return { values: [], error: (e as Error).message };
    }
  }, [axes, guidedAxes, structuralToggles, viewMode, mode, candidateGraphs, tr]);
  const isJudged = isJudgedObjective(objective);
  const chatProviders = useMemo(() => chatCapableProviders(providers), [providers]);
  const judgeModels = useMemo(
    () => chatModelsForProvider(chatProviders, judgeProviderId, roleDefaults?.generation_provider_id),
    [chatProviders, judgeProviderId, roleDefaults],
  );
  const body = buildExperimentRequest({
    name,
    mode,
    graph,
    indexId,
    datasetId,
    axes: parsed.values,
    structuralToggles,
    candidateGraphs,
    objective,
    evaluationK,
    maxVariants,
    maxRuns,
    maxCalls,
    maxTokens,
    perQueryCalls,
    validateTest,
    judgeProviderId,
    judgeModel,
    ignoreCache,
    exhaustive,
    stage2TopK,
    constraints: {
      maxMeanMs: maxMeanMsText.trim() ? Number(maxMeanMsText) : null,
      maxCostUsd: maxCostUsdText.trim() ? Number(maxCostUsdText) : null,
      maxErrorRate,
    },
  });
  const serializedBody = JSON.stringify(body), activePlan = plannedBody === serializedBody ? plan : null;
  const blocked = disabled || running || !!busy;
  async function action(kind: string, perform: () => Promise<void>) { setBusy(kind); setError(''); try { await perform(); } catch (e) { setError((e as Error).message); } finally { setBusy(''); } }
  async function chooseDataset(saved: { id: string }) { await refresh(); setDatasetId(saved.id); selectDataset(indexId, saved.id); }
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
  function exportReport() { if (!report) return; const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' })); const a = document.createElement('a'); a.href = url; a.download = `esperimento-${report.id}.json`; a.click(); URL.revokeObjectURL(url); }
  const estimatedVariants = useMemo(
    () => estimateVariantCount(parsed.values, structuralToggles),
    [parsed.values, structuralToggles],
  );
  const noWinnerBanner = useMemo(
    () => (report ? describeNoWinnerBanner(report, locale) : null),
    [report, locale],
  );
  const structuralToggleChips = passthroughNodes.length ? (
    <div className="picker-chip-row" aria-label={tr('Toggle strutturali ON/OFF', 'Structural ON/OFF toggles')}>
      {passthroughNodes.map(node => {
        const active = !!offToggles[node.id];
        return <button type="button" key={node.id} disabled={blocked} className={`picker-chip ${active ? 'active' : ''}`} aria-pressed={active} onClick={() => setOffToggles(prev => ({ ...prev, [node.id]: !prev[node.id] }))}>{tr(`Prova ${node.id} OFF`, `Test ${node.id} OFF`)}</button>;
      })}
    </div>
  ) : null;
  return <section className="panel experiment-panel" aria-label={tr('Ottimizzazione parametri', 'Parameter tuning')}><header className="experiment-heading"><div><span className="eyebrow">{tr('AUTO-TUNE & ESPERIMENTI', 'AUTO-TUNE & EXPERIMENTS')}</span><h2>{tr('Trova le impostazioni migliori sul tuo dataset.', 'Find the best settings for your dataset.')}</h2><p>{tr('Confronta combinazioni, rispetta i vincoli di latenza/costo e applica la proposta al Flowgraph quando vuoi.', 'Compare combinations, enforce latency/cost constraints, and apply winning settings back to Flowgraph.')}</p></div><FlaskConical size={27}/></header>
    <div className="autotune-toolbar-row">
      <div className="picker-chip-row" role="tablist" aria-label={tr('Vista Auto-Tune', 'Auto-Tune view')}>
        <button type="button" role="tab" aria-selected={viewMode === 'guided'} className={`picker-chip ${viewMode === 'guided' ? 'active' : ''}`} disabled={blocked} onClick={() => setViewMode('guided')}>{tr('Guidata (Auto-Tune)', 'Guided (Auto-Tune)')}</button>
        <button type="button" role="tab" aria-selected={viewMode === 'advanced'} className={`picker-chip ${viewMode === 'advanced' ? 'active' : ''}`} disabled={blocked} onClick={() => { if (guidedAxes.length && mode === 'single_graph') { setAxes(guidedAxes.map(a => ({ node_id: a.node_id, field: a.field, text: JSON.stringify(a.values) }))); } setViewMode('advanced'); }}>{tr('Avanzata (griglia JSON)', 'Advanced (JSON grid)')}</button>
      </div>
      <div className="picker-chip-row" role="group" aria-label={tr('Modalità esperimento', 'Experiment mode')}>
        <button type="button" className={`picker-chip ${mode === 'single_graph' ? 'active' : ''}`} disabled={blocked} onClick={() => setMode('single_graph')}>{tr('Ottimizza questo grafo', 'Optimize this graph')}</button>
        <button type="button" className={`picker-chip ${mode === 'multi_graph' ? 'active' : ''}`} disabled={blocked} onClick={() => setMode('multi_graph')}>{tr('Confronta grafi salvati', 'Compare saved graphs')}</button>
      </div>
    </div>
    {!datasets.length && <div className="autotune-empty-cta" role="region" aria-label={tr('Golden Dataset richiesto', 'Golden Dataset required')}><div><strong>{tr('Serve un Golden Dataset per avviare Auto-Tune', 'A Golden Dataset is required to run Auto-Tune')}</strong><p>{tr('Crea o importa un set di domande (o usa il dataset pilota) per misurare qualità, latenza e costi reali.', 'Create or import a question dataset (or load the pilot dataset) to evaluate quality, latency, and cost.')}</p></div><div className="experiment-actions" style={{ margin: 0 }}>{onOpenGoldenDatasets && <button type="button" className="primary-button" disabled={blocked} onClick={onOpenGoldenDatasets}>{tr('Crea o importa Golden Dataset', 'Create or import Golden Dataset')}</button>}<button type="button" className="secondary-button" disabled={blocked} onClick={() => action('dataset', async () => chooseDataset(await api('/api/datasets/pilot', { index_id: indexId })))}>{tr('Usa dataset pilota di esempio', 'Use sample pilot dataset')}</button></div></div>}
    <MetricsGuide/>
    <div className="experiment-columns"><div><label>{tr('Dataset di valutazione', 'Evaluation dataset')}<select aria-label={tr('Dataset di valutazione', 'Evaluation dataset')} disabled={blocked} value={datasetId} onChange={e => { setDatasetId(e.target.value); selectDataset(indexId, e.target.value); }}><option value="">{tr('Scegli o crea un dataset', 'Choose or create a dataset')}</option>{datasets.map(d => <option key={d.id} value={d.id}>{d.name} · {d.questions_count} {tr('domande', 'questions')}</option>)}</select></label>{datasets.find(d => d.id === datasetId) && <p className="experiment-hint">{datasets.find(d => d.id === datasetId)!.dev_count} {tr('domande dev', 'dev questions')} · {datasets.find(d => d.id === datasetId)!.test_count} test · {datasets.find(d => d.id === datasetId)!.annotated_count} {tr('con evidenze', 'with evidence')} · {datasets.find(d => d.id === datasetId)!.reference_count} {tr('con risposta attesa', 'with expected answer')}</p>}<button className="secondary-button" disabled={blocked} onClick={() => action('dataset', async () => chooseDataset(await api('/api/datasets/pilot', { index_id: indexId })))}>{tr('Usa dataset pilota di esempio', 'Use sample pilot dataset')}</button><small>{tr('Disponibile per il corpus pilota di esempio. Per altri documenti crea o importa il tuo dataset.', 'Available for the sample pilot corpus. For other documents, create or import your own dataset.')}</small></div><div><label>{tr('Obiettivo da massimizzare', 'Objective to maximize')}<select aria-label={tr('Obiettivo esperimento', 'Experiment objective')} value={objective} disabled={blocked} onChange={e => setObjective(e.target.value)}>{Object.entries(objectives).map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label><label>{tr('k fisso per la valutazione', 'Fixed k for evaluation')}<input aria-label={tr('k valutazione', 'Evaluation k')} type="number" min="1" max="20" disabled={blocked} value={evaluationK} onChange={e => setEvaluationK(Number(e.target.value))}/></label><small>{tr('Lo stesso k confronta tutte le varianti. Recall@5 resta sempre a 5. Le domande sono indipendenti: non viene usata o modificata la chat attiva.', 'All variants are compared at the same k. Recall@5 always uses 5. Questions are independent and do not read or modify active chat.')}</small>{isJudged && <><p className="experiment-note">{tr('Vengono generate le risposte e chiamato un giudice per ogni prova.', 'Answers are generated and an LLM judge is called for every trial.')} {configured || chatProviders.some(p => p.kind !== 'openrouter') ? tr('I consumi rientrano nei limiti complessivi.', 'Usage counts toward overall experiment limits.') : tr('Configura prima un Provider AI.', 'Configure an AI Provider first.')}</p><label>{tr('Provider giudice (opzionale)', 'Judge provider (optional)')}<select aria-label={tr('Provider giudice', 'Judge provider')} disabled={blocked} value={judgeProviderId} onChange={e => setJudgeProviderId(e.target.value)}><option value="">{tr('Predefinito workspace (generation)', 'Default workspace (generation)')}</option>{chatProviders.map(p => <option key={p.id} value={p.id}>{p.name} · {PROVIDER_KIND_LABELS[p.kind]}</option>)}</select></label><label>{tr('Modello giudice (opzionale)', 'Judge model (optional)')}<input aria-label={tr('Modello giudice', 'Judge model')} list="experiment-judge-models" disabled={blocked} value={judgeModel} placeholder={tr('Predefinito del profilo/ruolo', 'Profile/role default')} onChange={e => setJudgeModel(e.target.value)}/><datalist id="experiment-judge-models">{judgeModels.map(model => <option key={model.id} value={model.id}/>)}</datalist></label></>}</div></div>
    {viewMode === 'advanced' && <DatasetEditor indexId={indexId} documentNames={documentNames} disabled={blocked} onSaved={id => chooseDataset({ id })}/>}
    {mode === 'single_graph' ? (viewMode === 'guided' ? <>
      <div className="autotune-presets" role="group" aria-label={tr('Preset Auto-Tune', 'Auto-Tune presets')}>
        {([
          ['fast', tr('Veloce', 'Fast'), tr('Max 12 varianti · parametri core', 'Max 12 variants · core parameters')],
          ['balanced', tr('Bilanciato', 'Balanced'), tr('Max 36 varianti · potatura 2 fasi', 'Max 36 variants · 2-stage pruning')],
          ['thorough', tr('Approfondito', 'Thorough'), tr('Max 96 varianti · ricerca estesa', 'Max 96 variants · wide grid')],
        ] as const).map(([id, title, desc]) => (
          <button type="button" key={id} disabled={blocked} aria-pressed={preset === id} className={`autotune-preset-card ${preset === id ? 'active' : ''}`} onClick={() => setPreset(id)}>
            <strong>{title}</strong>
            <span>{desc}</span>
          </button>
        ))}
      </div>
      {suggestLoading && <p className="experiment-hint">{tr('Analisi dei nodi del grafo e degli indici compatibili…', 'Inspecting graph nodes and compatible indexes…')}</p>}
      {suggestion && <p className="experiment-hint">
        {suggestion.is_pure_bm25
          ? tr('Grafo BM25 puro: è possibile variare anche la dimensione chunk (chunking).', 'Pure BM25 graph: chunking size tuning is enabled.')
          : tr('Grafo denso/ibrido/GraphRAG: seleziona indici compatibili pre-costruiti al posto del re-chunking.', 'Dense/hybrid/GraphRAG graph: select pre-built compatible indexes instead of live re-chunking.')}
        {' · '}<strong>{estimatedVariants}</strong> / {maxVariants} {tr('varianti stimate', 'estimated variants')}
      </p>}
      {structuralToggleChips}
      <div className="autotune-guided-axes">
        {guidedAxes.map(axis => {
          const meta = suggestion?.axes.find(a => a.node_id === axis.node_id && a.field === axis.field);
          const allOptions = Array.from(new Set([...(meta?.options ?? []), ...axis.values]));
          const axisKey = `${axis.node_id}.${axis.field}`;
          const indexLabels = new Map((suggestion?.compatible_indexes ?? []).map(i => [i.id, i.label]));
          const allowsCustomNum = axis.field !== 'index_id' && axis.field !== 'mode' && typeof (axis.values[0] ?? meta?.options?.[0]) === 'number';
          return <div className="autotune-axis-card" key={axisKey}>
            <div className="autotune-axis-head"><strong>{meta?.label ?? axis.field}</strong><small>{axis.node_id}.{axis.field}</small></div>
            <div className="picker-chip-row">
              {allOptions.map(opt => {
                const active = axis.values.some(v => JSON.stringify(v) === JSON.stringify(opt));
                const text = axis.field === 'index_id' ? (indexLabels.get(String(opt)) ?? String(opt).slice(0, 8)) : String(opt);
                return <button type="button" key={String(opt)} disabled={blocked} aria-pressed={active} className={`picker-chip ${active ? 'active' : ''}`} onClick={() => setGuidedAxes(prev => toggleAxisChipValue(prev, axis.node_id, axis.field, opt))}>{text}</button>;
              })}
            </div>
            {allowsCustomNum && <div className="autotune-custom-val">
              <input type="number" disabled={blocked} placeholder={tr('Altro valore…', 'Add value…')} value={customChipInputs[axisKey] ?? ''} onChange={e => setCustomChipInputs(prev => ({ ...prev, [axisKey]: e.target.value }))} />
              <button type="button" className="secondary-button" disabled={blocked || !customChipInputs[axisKey]?.trim()} onClick={() => { const num = Number(customChipInputs[axisKey]); if (!Number.isFinite(num)) return; setGuidedAxes(prev => toggleAxisChipValue(prev, axis.node_id, axis.field, num)); setCustomChipInputs(prev => ({ ...prev, [axisKey]: '' })); }}>{tr('+ Aggiungi', '+ Add')}</button>
            </div>}
          </div>;
        })}
      </div>
    </> : <>
      <h3>{tr('Parametri da provare', 'Parameters to sweep')}</h3><p className="experiment-hint">{tr('Ogni riga contiene i valori da combinare. Sono valutate anche le impostazioni attuali come baseline.', 'Each row defines values to combine. Current settings are always evaluated as baseline.')}</p>
      {structuralToggleChips}
      {axes.map((axis, i) => { const node = graph.nodes.find(n => n.id === axis.node_id); const definition = definitions.find(d => d.type === node?.type); const fields = [...Object.keys(definition?.defaults ?? {}), ...(node?.type === 'index_ref' ? ['chunking.strategy', 'chunking.max_tokens', 'chunking.overlap', 'chunking.parent_tokens', 'chunking.window_sentences', 'chunking.contextual_mode', 'chunking.contextual_template', 'chunking.contextual_prompt', 'chunking.contextual_max_calls'] : [])]; const selectedContextModes = (() => { try { const arr = JSON.parse(axis.text); return Array.isArray(arr) ? arr.map(String) : []; } catch { return []; } })(); return <div className="experiment-axis" key={i}><label>{tr('Nodo', 'Node')}<select aria-label={tr(`Nodo parametro ${i + 1}`, `Parameter node ${i + 1}`)} value={axis.node_id} disabled={blocked} onChange={e => setAxes(rows => rows.map((r, j) => j === i ? { ...r, node_id: e.target.value } : r))}>{graph.nodes.map(n => <option value={n.id} key={n.id}>{definitions.find(d => d.type === n.type)?.label ?? n.type} · {n.id}</option>)}</select></label><label>{tr('Parametro', 'Parameter')}<input aria-label={tr(`Parametro ${i + 1}`, `Parameter ${i + 1}`)} list={`axis-fields-${i}`} value={axis.field} disabled={blocked} onChange={e => setAxes(rows => rows.map((r, j) => j === i ? { ...r, field: e.target.value } : r))}/><datalist id={`axis-fields-${i}`}>{fields.map(field => <option key={field} value={field}/>)}</datalist></label><label>{tr('Valori da provare · elenco JSON', 'Values to test · JSON array')}<input aria-label={tr(`Valori parametro ${i + 1}`, `Parameter ${i + 1} values`)} value={axis.text} disabled={blocked} onChange={e => setAxes(rows => rows.map((r, j) => j === i ? { ...r, text: e.target.value } : r))}/>{axis.field === 'chunking.contextual_mode' && <span className="picker-chip-row" style={{ marginTop: '6px' }}>{(['none', 'structural', 'llm'] as const).map(modeOpt => { const active = selectedContextModes.includes(modeOpt); return <button type="button" key={modeOpt} disabled={blocked} className={`picker-chip ${active ? 'active' : ''}`} aria-pressed={active} onClick={() => { const next = active ? selectedContextModes.filter(m => m !== modeOpt) : [...selectedContextModes, modeOpt]; if (next.length) setAxes(rows => rows.map((r, j) => j === i ? { ...r, text: JSON.stringify(next) } : r)); }}>{modeOpt}</button>; })}</span>}</label><button className="studio-icon-button" aria-label={tr(`Rimuovi parametro ${i + 1}`, `Remove parameter ${i + 1}`)} disabled={blocked || axes.length === 1} onClick={() => setAxes(rows => rows.filter((_, j) => i !== j))}><Trash2 size={15}/></button></div>; })}<div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', alignItems: 'center' }}><button className="text-button" disabled={blocked || axes.length >= 6} onClick={() => setAxes(rows => [...rows, { node_id: initialNode?.id ?? '', field: 'context_tokens', text: '[1200, 2400]' }])}><Plus size={14}/>{tr('Aggiungi parametro', 'Add parameter')}</button>{graph.nodes.some(n => n.type === 'index_ref') && <button type="button" className="text-button" disabled={blocked || axes.length >= 6 || axes.some(a => a.field === 'chunking.contextual_mode')} onClick={() => { const indexNode = graph.nodes.find(n => n.type === 'index_ref'); if (indexNode) setAxes(rows => [...rows, { node_id: indexNode.id, field: 'chunking.contextual_mode', text: '["none","structural","llm"]' }]); }}><Plus size={14}/>{tr('Confronta contextual_mode', 'Compare contextual_mode')}</button>}</div>
    </>) : <>
      <h3>{tr('Grafi da confrontare (2–5)', 'Graphs to compare (2–5)')}</h3>
      <p className="experiment-hint">{tr('Seleziona da 2 a 5 grafi salvati (o il canvas attuale). Il primo fa da baseline.', 'Select 2 to 5 saved graphs (or the current canvas). The first one is the baseline.')}</p>
      <div className="picker-chip-row">
        <button type="button" disabled={blocked} className={`picker-chip ${selectedGraphIds.includes('__current__') ? 'active' : ''}`} onClick={() => toggleSavedGraph('__current__')}>{tr('Canvas attuale', 'Current canvas')}</button>
        {savedGraphs.map(g => <button type="button" key={g.id} disabled={blocked} className={`picker-chip ${selectedGraphIds.includes(g.id) ? 'active' : ''}`} onClick={() => action('graphs', () => toggleSavedGraph(g.id))}>{g.name}</button>)}
      </div>
    </>}{parsed.error && <p role="status">{parsed.error}</p>}
    <details className="experiment-limits"><summary>{tr('Limiti, vincoli, cache e potatura', 'Limits, constraints, cache, and pruning')}</summary><div className="experiment-columns">{([[tr('Massimo chiamate per singola run', 'Max calls per single run'), perQueryCalls, setPerQueryCalls, 1, 30], [tr('Massimo varianti', 'Max variants'), maxVariants, setMaxVariants, 1, 128], [tr('Massimo run', 'Max runs'), maxRuns, setMaxRuns, 1, 2000], [tr('Massimo chiamate API esperimento', 'Max experiment API calls'), maxCalls, setMaxCalls, 0, 2000], [tr('Budget token stimati esperimento', 'Experiment estimated token budget'), maxTokens, setMaxTokens, 1000, 10000000], [tr('Finalisti Fase 2 (top-K)', 'Stage 2 finalists (top-K)'), stage2TopK, setStage2TopK, 1, 20]] as const).map(([label, value, setter, min, max]) => <label key={label}>{label}<input aria-label={label} type="number" value={value} min={min} max={max} disabled={blocked} onChange={e => setter(Number(e.target.value))}/></label>)}<label>{tr('Latenza media max (ms, opzionale)', 'Max mean latency (ms, optional)')}<input aria-label={tr('Latenza media massima ms', 'Max mean latency ms')} type="number" min="1" step="50" placeholder={tr('es. 2500', 'e.g. 2500')} disabled={blocked} value={maxMeanMsText} onChange={e => setMaxMeanMsText(e.target.value)}/></label><label>{tr('Costo medio max ($/query, opzionale)', 'Max mean cost ($/query, optional)')}<input aria-label={tr('Costo medio massimo USD', 'Max mean cost USD')} type="number" min="0" step="0.001" placeholder={tr('es. 0.02', 'e.g. 0.02')} disabled={blocked} value={maxCostUsdText} onChange={e => setMaxCostUsdText(e.target.value)}/></label><label>{tr('Error rate max (0–1)', 'Max error rate (0–1)')}<input aria-label={tr('Error rate massimo', 'Max error rate')} type="number" min="0" max="1" step="0.05" disabled={blocked} value={maxErrorRate} onChange={e => setMaxErrorRate(Number(e.target.value))}/></label></div><label className="studio-checkbox"><input type="checkbox" checked={validateTest} disabled={blocked} onChange={e => setValidateTest(e.target.checked)}/>{tr('Verifica vincitore e baseline sulle domande test separate', 'Validate winner and baseline on held-out test split')}</label><label className="studio-checkbox"><input type="checkbox" checked={exhaustive} disabled={blocked} onChange={e => setExhaustive(e.target.checked)}/>{tr('Brute force esaustiva (100%)', 'Exhaustive brute force (100%)')}</label><label className="studio-checkbox"><input type="checkbox" checked={ignoreCache} disabled={blocked} onChange={e => setIgnoreCache(e.target.checked)}/>{tr('Ignora cache', 'Ignore cache')}</label><small>{tr('Le domande test non scelgono i parametri. I limiti coprono tutti i modelli, agenti, tool e giudizi dell’esperimento. I token sono stime conservative, non un tetto esatto in euro.', 'Test questions never choose parameters. Limits cover all models, agents, tools, and judges in the experiment. Tokens are conservative estimates, not an exact cost cap.')}</small></details>
    <div className="experiment-actions"><button className="secondary-button" disabled={blocked || !datasetId || !!parsed.error} onClick={() => action('plan', async () => { setPlan(await api('/api/experiments/plan', body)); setPlannedBody(serializedBody); })}>{busy === 'plan' ? <LoaderCircle className="spin" size={14}/> : <FlaskConical size={14}/>}{tr('Calcola combinazioni', 'Compute grid')}</button><button className="primary-button" disabled={blocked || !activePlan?.can_run} onClick={async () => { setLaunching(true); setReport(null); setPendingApply(null); setError(''); try { const value = await api<{ id: string }>('/api/experiments', body); setExperimentId(value.id); } catch (e) { setError((e as Error).message); setLaunching(false); } }}>{running ? <LoaderCircle size={14} className="spin"/> : <FlaskConical size={14}/>}{tr('Avvia confronto', 'Run experiment')}</button>{running && <button className="secondary-button" onClick={() => action('cancel', async () => { await api(`/api/experiments/${experimentId}/cancel`, {}); })}><Square size={13}/>{tr('Interrompi esperimento', 'Stop experiment')}</button>}</div>{activePlan && <div className="experiment-plan"><strong>{activePlan.variant_count} {tr('configurazioni', 'configurations')} · {activePlan.dev_questions} {tr('domande dev', 'dev questions')} · {tr('fino a', 'up to')} {activePlan.max_runs} run · {tr('durata stimata', 'est. duration')} {estimateDurationLabel(activePlan.max_runs, activePlan.estimated_cache_hits ?? 0, isJudged, locale)}</strong><p>{tr('Fino a', 'Up to')} {activePlan.max_api_calls_estimate} {tr('richieste stimate per le configurazioni già preparate. Budget scelto:', 'estimated requests for pre-built configurations. Configured budget:')} {maxCalls} {tr('richieste', 'requests')}.{typeof activePlan.estimated_cache_hits === 'number' && activePlan.estimated_cache_hits > 0 ? ` · ${activePlan.estimated_cache_hits} ${tr('hit cache previsti', 'expected cache hits')}` : ''}</p>{activePlan.pruning?.active && <p>{activePlan.pruning.reason}{activePlan.pruning.pregen_screening ? ` (${tr('Screening Fase 1 su evidence_recall_at_5 senza chiamate LLM', 'Stage 1 screening on evidence_recall_at_5 without LLM calls')})` : ''}</p>}{activePlan.judge && <p>{tr('Giudice effettivo', 'Effective judge')}: {activePlan.judge.provider_id ?? 'default'} · {activePlan.judge.model ?? '—'}</p>}{activePlan.warnings.map(w => <p key={w}>{w}</p>)} {activePlan.variants.filter(v => v.error).map(v => <p key={v.id}>{v.id}: {v.error}</p>)}</div>}{error && <p className="integration-error" role="alert">{error}</p>}
    {!!history.length && <label>{tr('Esperimenti salvati', 'Saved experiments')}<select aria-label={tr('Esperimenti salvati', 'Saved experiments')} disabled={running} value={experimentId} onChange={e => { setReport(null); setPendingApply(null); setExperimentId(e.target.value); }}><option value="">{tr('Scegli un esperimento', 'Choose an experiment')}</option>{history.map(h => <option key={h.id} value={h.id}>{h.name} · {states[h.status] ?? h.status} · {h.id.slice(0, 6)}</option>)}</select></label>}
    {report && <section className="experiment-results"><div className="studio-result-heading"><div><span className={`tag ${report.status === 'completed' ? 'green' : 'orange'}`}>{states[report.status] ?? report.status}</span><h3>{report.name}</h3></div><button className="secondary-button" onClick={exportReport}><ArrowDownToLine size={14}/>{tr('Esporta risultati', 'Export results')}</button></div><p>{report.variants.reduce((sum, v) => sum + v.rows.length, 0)} {tr('prove dev eseguite', 'dev trials completed')} · {report.budget?.requests_reserved ?? '—'} {tr('richieste riservate', 'reserved requests')} · {report.budget?.estimated_tokens_reserved?.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US') ?? '—'} {tr('token stimati', 'estimated tokens')}{typeof report.cache_hits === 'number' ? ` · ${report.cache_hits} cache hit / ${report.cache_misses ?? 0} miss` : ''}{report.pruning?.active ? ` · ${tr('Potatura 2 fasi attiva', '2-stage pruning active')}` : ''}{report.judge ? ` · ${tr('Giudice', 'Judge')}: ${report.judge.provider_id ?? 'default'} (${report.judge.model ?? '—'})` : ''}</p>{report.error && <p role="alert">{report.error}</p>}{noWinnerBanner && <div className="experiment-plan" role="status"><strong>{noWinnerBanner.title}</strong><p>{noWinnerBanner.body}</p></div>}{pendingApply && <div className="experiment-plan" role="alert"><p>{tr(`Il grafo nel canvas è cambiato dopo l'esperimento: applicare comunque «${pendingApply.label}»?`, `The canvas graph changed after this experiment: overwrite draft with «${pendingApply.label}»?`)}</p><div className="experiment-actions"><button type="button" className="primary-button" onClick={() => { onApply(pendingApply.graph); setPendingApply(null); }}>{tr('Conferma applicazione', 'Confirm apply')}</button><button type="button" className="secondary-button" onClick={() => setPendingApply(null)}>{tr('Annulla', 'Cancel')}</button></div></div>}{report.best && <div className="experiment-recommendation"><Check size={19}/><div><strong>{report.best.variant_id === 'baseline' ? tr('Le impostazioni attuali restano la scelta migliore tra quelle provate.', 'Current settings remain the best among tested variants.') : `${tr('Configurazione proposta', 'Recommended configuration')}: ${report.best.variant_id}`}</strong><p>{tr('Punteggio dev', 'Dev score')} {score(report.best.score, locale)} · baseline {score(report.best.baseline_score, locale)} · {tr('differenza', 'delta')} {score(report.best.improvement, locale)}</p><small>{report.best.reason} {tr('Il risultato vale per questo dataset e per le combinazioni provate.', 'This result applies only to this dataset and tested combinations.')}</small></div><button className="primary-button" disabled={blocked} onClick={() => action('apply', () => requestApply())}>{tr('Applica al Flowgraph', 'Apply to Flowgraph')}</button></div>}<div className="experiment-table-wrap"><table><thead><tr><th>{tr('Posizione', 'Rank')}</th><th>{tr('Configurazione', 'Configuration')}</th><th>{tr('Punteggio dev', 'Dev score')}</th><th>{tr('Domande valutate', 'Evaluated questions')}</th><th>{tr('Tempo medio', 'Mean latency')}</th><th>{tr('Costo medio / query', 'Mean cost / query')}</th><th>{tr('Azione', 'Action')}</th></tr></thead><tbody>{[...report.variants].sort((a, b) => (a.rank ?? 999) - (b.rank ?? 999)).map(v => <tr key={v.id}><td>{v.rank ?? '—'}</td><td><strong>{v.id === 'baseline' ? v.label : `${v.id} · ${v.label}`}</strong>{' '}{v.pareto && <span className="tag green">Pareto</span>}{' '}{v.constraints_passed === false && <span className="tag orange">{tr('Fuori vincoli', 'Violates constraints')}: {(v.constraint_violations ?? []).join(', ')}</span>}{' '}{v.pruned && <span className="tag orange">{tr('Potata (Fase 1)', 'Pruned (Stage 1)')}</span>}<small>{v.changes.map(c => `${c.node_id}.${c.field} = ${JSON.stringify(c.value)}`).join(' · ')}</small>{v.stage1_score != null && v.pruned && <small>{tr('Score Fase 1', 'Stage 1 score')}: {score(v.stage1_score, locale)}</small>}{v.error && <small className="integration-error">{v.error}</small>}</td><td>{score(v.summary?.score, locale)}</td><td>{v.summary?.scored_questions ?? 0} / {v.summary?.expected_questions ?? report.plan.dev_questions}</td><td>{v.summary?.mean_ms != null ? `${v.summary.mean_ms.toFixed(0)} ms` : '—'}</td><td>{v.summary?.mean_cost_usd != null ? <>{`$${v.summary.mean_cost_usd.toFixed(6)}`}{v.summary?.cost_usd != null && <small>{tr('Totale', 'Total')}: ${v.summary.cost_usd.toFixed(6)}</small>}</> : tr('Non disponibile', 'Not available')}</td><td><button type="button" className="secondary-button" disabled={blocked || !!v.error || !v.summary?.scored_questions} onClick={() => action(`apply-${v.id}`, () => requestApply(v.id))}>{tr('Applica questa variante', 'Apply variant')}</button></td></tr>)}</tbody></table></div>{!!report.holdout?.length && <div className="experiment-holdout"><h3>{tr('Verifica sul test separato', 'Held-out test verification')}</h3>{report.holdout.map(h => <p key={h.variant_id}>{h.variant_id}: {score(h.summary.score, locale)} · {h.summary.scored_questions} / {h.summary.expected_questions} {tr('domande valutate', 'evaluated questions')}</p>)}<small>{tr('Questi risultati non sono stati usati per scegliere il vincitore.', 'These results were not used to pick the winner.')}</small></div>}<details><summary>{tr('Apri le singole prove e gli errori', 'Open individual trials & errors')}</summary>{report.variants.map(v => <div key={v.id}><strong>{v.id}</strong>{v.rows.map(r => <div className="experiment-trial" key={r.run_id}><span>{r.question_id} · {score(r.score, locale)} · {r.error ?? r.status}{r.cached ? ' · Cached' : ''}</span><button className="text-button" disabled={running} onClick={() => onInspect(r.run_id)}>{tr('Apri run', 'Open run')}</button></div>)}</div>)}</details></section>}
  </section>;
}
