import { useEffect, useMemo, useState } from 'react';
import {
  ArrowLeftRight,
  ArrowUpRight,
  BookOpen,
  ChevronDown,
  GitCompareArrows,
  History,
  LoaderCircle,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import { api } from './api';
import { TechnicalExport } from './TechnicalExport';
import { shortName } from './formatters';
import { formatLocalCostSuffix } from './providerCapabilities';
import {
  computeMetricDeltas,
  diffRunChunks,
  diffRunConfigs,
  type MetricDelta,
} from './runDiff';
import { diffNodeRevisions, diffWorkspaceDependencies, nodeRevisionKey } from './runRevisions';
import type { Hit, Recent, Run } from './types';
import { type Locale, useUIPreferences } from './uiPreferences';

type Props = {
  recent: Recent[];
  currentRun: Run | null;
  locked: boolean;
  deletingRunId: string | null;
  confirmDeleteRunId: string | null;
  onSetConfirmDeleteRunId: (id: string | null) => void;
  onOpenRun: (id: string) => void;
  onDeleteRun: (id: string) => void;
  onOpenSource: (path: string) => void;
};

const formatNumber = (n: number | null | undefined, digits = 0, locale: Locale = 'en') =>
  n == null ? '—' : n.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US', { maximumFractionDigits: digits });

const formatTime = (ms: number | null | undefined, locale: Locale = 'en') =>
  ms == null
    ? '—'
    : ms < 1000
      ? `${formatNumber(ms, 1, locale)} ms`
      : `${formatNumber(ms / 1000, 2, locale)} s`;

const formatMoney = (n: number | null | undefined, costSource?: string | null, locale: Locale = 'en') =>
  n == null ? '—' : `$${n.toFixed(6)}${formatLocalCostSuffix(costSource, locale)}`;

const formatPercent = (n: number | null | undefined, locale: Locale = 'en') =>
  n == null ? '—' : `${formatNumber(n * 100, 1, locale)}%`;

function formatDateTime(iso: string, locale: Locale = 'en'): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso || '—';
  return date.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US', { dateStyle: 'short', timeStyle: 'short' });
}

function statusMeta(
  status: string,
  locale: Locale = 'en',
): { label: string; tone: 'green' | 'orange' | 'purple' | '' } {
  const it = locale === 'it';
  switch (status) {
    case 'completed':
      return { label: it ? 'Completata' : 'Completed', tone: 'green' };
    case 'retrieval_only':
      return { label: it ? 'Solo retrieval' : 'Retrieval only', tone: '' };
    case 'running':
      return { label: it ? 'In corso' : 'Running', tone: 'purple' };
    case 'cancelled':
      return { label: it ? 'Annullata' : 'Cancelled', tone: 'orange' };
    case 'interrupted':
      return { label: it ? 'Interrotta' : 'Interrupted', tone: 'orange' };
    case 'blocked_configuration':
      return { label: it ? 'Bloccata' : 'Blocked', tone: 'orange' };
    case 'needs_clarification':
      return { label: it ? 'Chiarimento' : 'Clarification', tone: 'orange' };
    case 'no_result':
      return { label: it ? 'Nessun risultato' : 'No result', tone: 'orange' };
    case 'failed':
      return { label: it ? 'Errore' : 'Error', tone: 'orange' };
    default:
      return { label: status, tone: '' };
  }
}

function formatMetricValue(
  value: number | null,
  unit: MetricDelta['unit'],
  locale: Locale = 'en',
): string {
  if (value == null) return '—';
  switch (unit) {
    case 'ms':
      return formatTime(value, locale);
    case 'tokens':
      return formatNumber(value, 0, locale);
    case 'usd':
      return formatMoney(value, undefined, locale);
    case 'percent':
      return formatPercent(value, locale);
    case 'score':
      return formatNumber(value, 3, locale);
  }
}

function formatMetricDelta(
  delta: number | null,
  unit: MetricDelta['unit'],
  locale: Locale = 'en',
): string {
  if (delta == null) return '—';
  if (delta === 0) return '0';
  const sign = delta > 0 ? '+' : '−';
  const abs = Math.abs(delta);
  switch (unit) {
    case 'ms':
      return `${sign}${formatTime(abs, locale)}`;
    case 'tokens':
      return `${sign}${formatNumber(abs, 0, locale)}`;
    case 'usd':
      return `${sign}$${abs.toFixed(6)}`;
    case 'percent':
      return `${sign}${formatNumber(abs * 100, 1, locale)} pp`;
    case 'score':
      return `${sign}${formatNumber(abs, 3, locale)}`;
  }
}

function formatConfigValue(value: unknown, locale: Locale = 'en'): string {
  const it = locale === 'it';
  if (value === undefined) return it ? 'non impostato' : 'unset';
  if (value === null) return '—';
  if (typeof value === 'boolean') return value ? (it ? 'Sì' : 'Yes') : 'No';
  if (typeof value === 'string' || typeof value === 'number') return String(value);
  return JSON.stringify(value);
}

function isPartialCost(run: Run): boolean {
  return Boolean(run.metrics?.cost_partial || run.pipeline?.cost_partial);
}

export function RunHistoryCompare({
  recent,
  currentRun,
  locked,
  deletingRunId,
  confirmDeleteRunId,
  onSetConfirmDeleteRunId,
  onOpenRun,
  onDeleteRun,
  onOpenSource,
}: Props) {
  const { locale, tr } = useUIPreferences();
  const [runAId, setRunAId] = useState<string | null>(null);
  const [runBId, setRunBId] = useState<string | null>(null);
  const [compareIds, setCompareIds] = useState<{ a: string; b: string } | null>(null);
  const [runCache, setRunCache] = useState<Record<string, Run>>({});
  const [loadingCompare, setLoadingCompare] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);
  const [expandedChunks, setExpandedChunks] = useState<Record<string, boolean>>({});
  const [historyQuery, setHistoryQuery] = useState('');
  const [historyCategory, setHistoryCategory] = useState<'all' | 'completed' | 'retrieval_only' | 'issues'>('all');
  const [technicalExportSignals, setTechnicalExportSignals] = useState<Record<string, number>>({});

  const filteredRecent = useMemo(() => {
    const q = historyQuery.trim().toLocaleLowerCase(locale);
    return recent.filter(item => {
      if (historyCategory === 'completed' && item.status !== 'completed') return false;
      if (historyCategory === 'retrieval_only' && item.status !== 'retrieval_only') return false;
      if (historyCategory === 'issues' && ['completed', 'retrieval_only', 'running'].includes(item.status)) {
        return false;
      }
      if (!q) return true;
      return `${item.question} ${item.model ?? ''} ${item.mode ?? ''} ${item.status} ${item.id} ${(item.node_revisions ?? []).map(node => `${node.name} ${node.revision_id}`).join(' ')} ${(item.workspace_dependencies ?? []).map(dependency => dependency.name).join(' ')}`
        .toLocaleLowerCase(locale)
        .includes(q);
    });
  }, [recent, historyQuery, historyCategory, locale]);

  useEffect(() => {
    if (currentRun?.run_id) {
      setRunCache(prev => ({ ...prev, [currentRun.run_id]: currentRun }));
    }
  }, [currentRun]);

  useEffect(() => {
    const validIds = new Set(recent.map(r => r.id));
    setRunAId(prev => (prev && !validIds.has(prev) ? null : prev));
    setRunBId(prev => (prev && !validIds.has(prev) ? null : prev));
    setCompareIds(prev =>
      prev && (!validIds.has(prev.a) || !validIds.has(prev.b)) ? null : prev,
    );
  }, [recent]);

  const recentById = useMemo(
    () => Object.fromEntries(recent.map(item => [item.id, item])),
    [recent],
  );

  function selectSlot(slot: 'A' | 'B', id: string) {
    setCompareError(null);
    if (slot === 'A') {
      if (runAId === id) {
        setRunAId(null);
        return;
      }
      setRunAId(id);
      if (runBId === id) setRunBId(null);
    } else {
      if (runBId === id) {
        setRunBId(null);
        return;
      }
      setRunBId(id);
      if (runAId === id) setRunAId(null);
    }
  }

  function swapSelection() {
    setRunAId(runBId);
    setRunBId(runAId);
    if (compareIds) {
      setCompareIds({ a: compareIds.b, b: compareIds.a });
    }
  }

  function clearSelection() {
    setRunAId(null);
    setRunBId(null);
    setCompareIds(null);
    setCompareError(null);
  }

  async function loadRunDetail(id: string): Promise<Run> {
    if (currentRun?.run_id === id) return currentRun;
    if (runCache[id]) return runCache[id];
    const fetched = await api<Run>(`/api/runs/${id}`);
    setRunCache(prev => ({ ...prev, [id]: fetched }));
    return fetched;
  }

  async function startCompare() {
    if (!runAId || !runBId || runAId === runBId || loadingCompare) return;
    setLoadingCompare(true);
    setCompareError(null);
    try {
      const [a, b] = await Promise.all([loadRunDetail(runAId), loadRunDetail(runBId)]);
      setRunCache(prev => ({ ...prev, [a.run_id]: a, [b.run_id]: b }));
      setCompareIds({ a: runAId, b: runBId });
    } catch (e) {
      setCompareError(
        e instanceof Error
          ? e.message
          : tr('Impossibile caricare le run per il confronto.', 'Unable to load runs for comparison.'),
      );
    } finally {
      setLoadingCompare(false);
    }
  }

  const comparedRunA = compareIds ? runCache[compareIds.a] ?? null : null;
  const comparedRunB = compareIds ? runCache[compareIds.b] ?? null : null;

  const metricDeltas = useMemo(
    () => (comparedRunA && comparedRunB ? computeMetricDeltas(comparedRunA, comparedRunB, locale) : []),
    [comparedRunA, comparedRunB, locale],
  );
  const chunkDiff = useMemo(
    () => (comparedRunA && comparedRunB ? diffRunChunks(comparedRunA, comparedRunB) : null),
    [comparedRunA, comparedRunB],
  );
  const configDiff = useMemo(
    () => (comparedRunA && comparedRunB ? diffRunConfigs(comparedRunA, comparedRunB, locale) : null),
    [comparedRunA, comparedRunB, locale],
  );
  const revisionDiff = useMemo(
    () => comparedRunA && comparedRunB
      ? diffNodeRevisions(comparedRunA.node_revisions, comparedRunB.node_revisions)
      : [],
    [comparedRunA, comparedRunB],
  );
  const workspaceDependencyDiff = useMemo(
    () => comparedRunA && comparedRunB
      ? diffWorkspaceDependencies(comparedRunA.workspace_dependencies, comparedRunB.workspace_dependencies)
      : [],
    [comparedRunA, comparedRunB],
  );

  function toggleChunkExpanded(key: string) {
    setExpandedChunks(prev => ({ ...prev, [key]: !prev[key] }));
  }

  function renderCompareAnswerColumn(label: 'Run A' | 'Run B', item: Run) {
    const meta = statusMeta(item.status, locale);
    const summary = recentById[item.run_id];
    const isPartial = isPartialCost(item);
    return (
      <div className="ab-column panel">
        <div className="ab-column-header">
          <div className="ab-column-badges">
            <span className="ab-slot-badge">{label}</span>
            <span className={`tag ${meta.tone}`}>{meta.label}</span>
            {item.retrieval?.mode && <span className="tag">{item.retrieval.mode}</span>}
            {isPartial && <span className="tag orange">{tr('Costo parziale', 'Partial cost')}</span>}
          </div>
          <span className="tiny-label">{item.run_id.slice(0, 8)}</span>
        </div>
        <p className="ab-question">{item.question}</p>
        <div className="ab-meta-strip">
          <span>{summary ? formatDateTime(summary.started_at, locale) : '—'}</span>
          <span>
            {item.model ??
              (item.generation_enabled === false
                ? tr('Solo retrieval', 'Retrieval only')
                : tr('Modello n/d', 'Model N/A'))}
          </span>
          <span>{formatTime(item.metrics?.total_ms, locale)}</span>
          <span>
            {formatMoney(
              item.metrics?.query_cost_usd ?? item.pipeline?.cost_reported_usd ?? item.metrics?.cost_usd,
              item.metrics?.cost_source ?? item.pipeline?.cost_source,
              locale,
            )}
          </span>
        </div>
        {item.answer?.abstained && <span className="tag orange">{tr('Astensione', 'Abstention')}</span>}
        {item.node_revisions?.length ? (
          <details className="run-revision-summary">
            <summary>{item.node_revisions.length} {tr('revisioni nodo usate', 'node revisions used')}</summary>
            <ul>{item.node_revisions.map(revision => (
              <li key={`${revision.node_path.join('/')}/${revision.node_id}`}>
                <strong>{revision.name}</strong> · {revision.revision_id.slice(0, 12)}
                <small>{nodeRevisionKey(revision)} · {tr('config', 'config')} {revision.config_hash.slice(0, 12)}</small>
              </li>
            ))}</ul>
          </details>
        ) : null}
        {!!item.workspace_dependencies?.length && (
          <small className="run-workspace-dependencies">
            {tr('Dipendenze', 'Dependencies')} · {item.workspace_dependencies.map(dependency => `${dependency.name} ${dependency.config_hash.slice(0, 8)}`).join(' · ')}
          </small>
        )}
        <div className="ab-answer-text">
          {item.answer?.text ??
            (item.status === 'retrieval_only'
              ? tr('Solo retrieval: nessuna risposta generata.', 'Retrieval only: no answer generated.')
              : item.error ?? tr('Nessuna risposta disponibile.', 'No answer available.'))}
        </div>
        {item.graph && <div className="run-technical-export">
          <button type="button" className="secondary-button" onClick={() => setTechnicalExportSignals(prev => ({ ...prev, [item.run_id]: (prev[item.run_id] ?? 0) + 1 }))}>
            <BookOpen size={13} /> {tr('Scheda tecnica della run', 'Run technical sheet')}
          </button>
          <TechnicalExport
            graph={item.graph}
            indexId={item.index_id}
            name={`${tr('Run', 'Run')} ${item.run_id.slice(0, 8)}`}
            conversationId={item.conversation_id}
            runId={item.run_id}
            generate={item.generation_enabled !== false}
            maxCalls={12}
            maxTokens={8192}
            disabled={false}
            openSignal={technicalExportSignals[item.run_id] ?? 0}
            hideTrigger
            includeLastRunDefault
          />
        </div>}
      </div>
    );
  }

  function renderCompareChunksColumn(label: 'Run A' | 'Run B', item: Run) {
    const side = label === 'Run A' ? 'A' : 'B';
    const citations = item.answer?.citations ?? [];
    return (
      <div className="ab-column panel">
        <div className="ab-column-header">
          <strong>
            {label} · {item.retrieved.length} {tr('chunk', 'chunks')} / {citations.length} {tr('citazioni', 'citations')}
          </strong>
        </div>
        {citations.length > 0 && (
          <div className="ab-citations">
            <span className="ab-sublabel">
              <BookOpen size={13} /> {tr('Fonti citate', 'Cited sources')}
            </span>
            <div className="ab-citation-pills">
              {citations.map(c => (
                <button
                  key={`${side}-${c.label}`}
                  type="button"
                  className="ab-citation-pill"
                  onClick={() => onOpenSource(`/api/runs/${item.run_id}/source/${c.label}`)}
                >
                  <strong>{c.label}</strong> {shortName(c.name)}
                  {c.page ? ` · p.${c.page}` : ''}
                  <ArrowUpRight size={12} />
                </button>
              ))}
            </div>
          </div>
        )}
        {item.retrieved.length === 0 ? (
          <p className="ab-empty-note">{tr('Nessun chunk recuperato.', 'No chunks retrieved.')}</p>
        ) : (
          <div className="ab-chunk-list">
            {item.retrieved.map((hit: Hit, idx: number) => {
              const entry = chunkDiff?.entriesById[hit.chunk.id];
              const status = entry?.status ?? (side === 'A' ? 'only_a' : 'only_b');
              const expandKey = `${side}:${item.run_id}:${hit.chunk.id}`;
              const isExpanded = Boolean(expandedChunks[expandKey]);
              const badgeTone = status === 'shared' ? 'green' : side === 'A' ? 'purple' : 'orange';
              const badgeLabel =
                status === 'shared'
                  ? tr('Condiviso', 'Shared')
                  : side === 'A'
                    ? tr('Solo A', 'A only')
                    : tr('Solo B', 'B only');
              return (
                <article
                  key={`${side}-${hit.chunk.id}-${idx}`}
                  className={`ab-chunk-card ${status}`}
                >
                  <div className="ab-chunk-top">
                    <span className="chunk-rank">{String(idx + 1).padStart(2, '0')}</span>
                    <span className={`tag ${badgeTone}`}>{badgeLabel}</span>
                    {status === 'shared' && entry && (
                      <span className="tiny-label">
                        {side === 'A' ? `in B #${entry.rankB}` : `in A #${entry.rankA}`}
                      </span>
                    )}
                    <span className="bm25-score">{hit.score.toFixed(4)}</span>
                  </div>
                  <div className="ab-chunk-meta">
                    <strong>{shortName(hit.chunk.metadata.name ?? '')}</strong>
                    <small>
                      {hit.chunk.page ? `${tr('Pagina', 'Page')} ${hit.chunk.page} · ` : ''}
                      {hit.chunk.section ?? tr('Testo del documento', 'Document text')}
                    </small>
                  </div>
                  <pre className={isExpanded ? '' : 'clamped'}>{hit.chunk.text}</pre>
                  <div className="ab-chunk-actions">
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => toggleChunkExpanded(expandKey)}
                    >
                      {isExpanded ? tr('Riduci', 'Collapse') : tr('Espandi', 'Expand')} <ChevronDown size={12} />
                    </button>
                    <button
                      type="button"
                      className="text-button"
                      onClick={() =>
                        onOpenSource(`/api/runs/${item.run_id}/chunks/${hit.chunk.id}/source`)
                      }
                    >
                      {tr('Apri fonte', 'Open source')} <ArrowUpRight size={13} />
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    );
  }

  return (
    <section className="workspace-history">
      <div className="workspace-history-header">
        <div>
          <h2>{tr('Esecuzioni recenti', 'Recent runs')}</h2>
          <p>
            {locale === 'it' ? (
              <>
                Seleziona una run per aprirla oppure scegli <strong>A</strong> e <strong>B</strong> per
                il confronto affiancato.
              </>
            ) : (
              <>
                Select a run to open it or pick <strong>A</strong> and <strong>B</strong> for
                side-by-side comparison.
              </>
            )}
          </p>
        </div>
        <div className="ab-toolbar" aria-label={tr('Controlli confronto A/B', 'A/B comparison controls')}>
          <span className={`ab-selection-pill ${runAId ? 'active' : ''}`}>
            A: {runAId ? runAId.slice(0, 8) : '—'}
          </span>
          <span className={`ab-selection-pill ${runBId ? 'active' : ''}`}>
            B: {runBId ? runBId.slice(0, 8) : '—'}
          </span>
          {(runAId || runBId) && (
            <>
              <button
                type="button"
                className="secondary-button ab-small-btn"
                onClick={swapSelection}
                disabled={!runAId && !runBId}
                title={tr('Scambia Run A e Run B', 'Swap Run A and Run B')}
              >
                <ArrowLeftRight size={13} /> {tr('Scambia', 'Swap')}
              </button>
              <button
                type="button"
                className="text-button"
                onClick={clearSelection}
              >
                {tr('Azzera', 'Clear')}
              </button>
            </>
          )}
          <button
            type="button"
            className="primary-button ab-compare-btn"
            disabled={!runAId || !runBId || runAId === runBId || loadingCompare}
            onClick={startCompare}
          >
            {loadingCompare ? (
              <LoaderCircle size={14} className="spin" />
            ) : (
              <GitCompareArrows size={14} />
            )}
            {tr('Confronta A/B', 'Compare A/B')}
          </button>
        </div>
      </div>

      {compareError && (
        <div className="ab-error-banner" role="alert">
          {compareError}
        </div>
      )}

      {comparedRunA && comparedRunB && chunkDiff && configDiff && (
        <section className="ab-compare-panel" aria-label={tr('Confronto A/B', 'A/B comparison')}>
          <div className="ab-compare-header">
            <div>
              <span className="eyebrow">{tr('CONFRONTO A/B', 'A/B COMPARISON')}</span>
              <h3>
                Run A ({comparedRunA.run_id.slice(0, 8)}) vs Run B ({comparedRunB.run_id.slice(0, 8)})
              </h3>
            </div>
            <div className="ab-compare-header-actions">
              <button type="button" className="secondary-button" onClick={swapSelection}>
                <ArrowLeftRight size={14} /> {tr('Scambia A ↔ B', 'Swap A ↔ B')}
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => setCompareIds(null)}
                aria-label={tr('Chiudi confronto A/B', 'Close A/B comparison')}
              >
                <X size={14} /> {tr('Chiudi confronto', 'Close comparison')}
              </button>
            </div>
          </div>

          <div className="ab-section">
            <h4>{tr('1. Risposte affiancate', '1. Side-by-side answers')}</h4>
            <div className="ab-grid-two">
              {renderCompareAnswerColumn('Run A', comparedRunA)}
              {renderCompareAnswerColumn('Run B', comparedRunB)}
            </div>
          </div>

          <div className="ab-section">
            <h4>{tr('Revisioni dei nodi salvati', 'Saved node revisions')}</h4>
            {revisionDiff.length ? (
              <div className="ab-revision-diff">
                {revisionDiff.map(change => {
                  const before = change.runA;
                  const after = change.runB;
                  return <article key={change.key}>
                    <strong>{after?.name ?? before?.name ?? change.key}</strong>
                    <small>{change.key}</small>
                    <span>{before ? `${tr('A', 'A')}: ${before.revision_id.slice(0, 12)} · ${before.config_hash.slice(0, 12)}` : tr('A: assente', 'A: absent')}</span>
                    <span>{after ? `${tr('B', 'B')}: ${after.revision_id.slice(0, 12)} · ${after.config_hash.slice(0, 12)}` : tr('B: assente', 'B: absent')}</span>
                  </article>;
                })}
              </div>
            ) : (
              <p className="ab-empty-note">{tr('Nessuna differenza nelle revisioni salvate usate.', 'No differences in the saved revisions used.')}</p>
            )}
          </div>

          <div className="ab-section">
            <h4>{tr('Dipendenze effettive', 'Effective dependencies')}</h4>
            {workspaceDependencyDiff.length ? <div className="ab-revision-diff">
              {workspaceDependencyDiff.map(change => <article key={change.key}>
                <strong>{change.name}</strong><small>{change.nodePath}</small>
                <span>{change.before ? `A: ${change.before.slice(0, 12)}` : tr('A: assente', 'A: absent')}</span>
                <span>{change.after ? `B: ${change.after.slice(0, 12)}` : tr('B: assente', 'B: absent')}</span>
              </article>)}
            </div> : <p className="ab-empty-note">{tr('Nessuna differenza nelle dipendenze.', 'No differences in dependencies.')}</p>}
          </div>

          <div className="ab-section">
            <div className="ab-section-heading">
              <h4>{tr('2. Metriche e delta (B − A)', '2. Metrics & delta (B − A)')}</h4>
              {(isPartialCost(comparedRunA) || isPartialCost(comparedRunB)) && (
                <span className="tag orange">{tr('Costo parziale su almeno una run', 'Partial cost on at least one run')}</span>
              )}
            </div>
            {metricDeltas.length === 0 ? (
              <p className="ab-empty-note">{tr('Nessuna metrica numerica disponibile per il confronto.', 'No numeric metrics available for comparison.')}</p>
            ) : (
              <div className="ab-table-wrap">
                <table className="ab-metrics-table">
                  <thead>
                    <tr>
                      <th>{tr('Metrica', 'Metric')}</th>
                      <th>Run A</th>
                      <th>Run B</th>
                      <th>Delta (B − A)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {metricDeltas.map(row => (
                      <tr key={row.key}>
                        <td>{row.label}</td>
                        <td>{formatMetricValue(row.valueA, row.unit, locale)}</td>
                        <td>{formatMetricValue(row.valueB, row.unit, locale)}</td>
                        <td>
                          <span
                            className={`ab-delta-pill ${
                              row.improved === true
                                ? 'good'
                                : row.improved === false
                                  ? 'bad'
                                  : 'neutral'
                            }`}
                          >
                            {formatMetricDelta(row.delta, row.unit, locale)}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="ab-section">
            <div className="ab-section-heading">
              <h4>{tr('3. Citazioni e chunk recuperati', '3. Citations & retrieved chunks')}</h4>
              <div className="ab-chunk-summary-pills">
                <span className="tag green">{tr('Condivisi', 'Shared')}: {chunkDiff.shared.length}</span>
                <span className="tag purple">{tr('Solo A', 'A only')}: {chunkDiff.onlyA.length}</span>
                <span className="tag orange">{tr('Solo B', 'B only')}: {chunkDiff.onlyB.length}</span>
              </div>
            </div>
            <div className="ab-grid-two">
              {renderCompareChunksColumn('Run A', comparedRunA)}
              {renderCompareChunksColumn('Run B', comparedRunB)}
            </div>
          </div>

          <div className="ab-section">
            <h4>{tr('4. Differenze di parametri e Flowgraph', '4. Parameter & Flowgraph differences')}</h4>
            {!configDiff.hasChanges ? (
              <p className="ab-empty-note">
                {tr(
                  'Nessuna differenza di parametri o struttura Flowgraph tra Run A e Run B.',
                  'No parameter or Flowgraph structure differences between Run A and Run B.',
                )}
              </p>
            ) : (
              <div className="ab-config-diffs">
                {configDiff.topLevel.length > 0 && (
                  <div className="ab-table-wrap">
                    <table className="ab-metrics-table">
                      <thead>
                        <tr>
                          <th>{tr('Configurazione', 'Configuration')}</th>
                          <th>Run A</th>
                          <th>Run B</th>
                        </tr>
                      </thead>
                      <tbody>
                        {configDiff.topLevel.map(item => (
                          <tr key={item.key}>
                            <td>{item.label}</td>
                            <td>
                              <code>{formatConfigValue(item.valueA, locale)}</code>
                            </td>
                            <td>
                              <code>{formatConfigValue(item.valueB, locale)}</code>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {(configDiff.addedNodes.length > 0 || configDiff.removedNodes.length > 0) && (
                  <div className="ab-diff-chips">
                    {configDiff.addedNodes.map(n => (
                      <span key={`add-${n.id}`} className="tag green">
                        {tr('+ Nodo in B', '+ Node in B')}: {n.id} ({n.type})
                      </span>
                    ))}
                    {configDiff.removedNodes.map(n => (
                      <span key={`rem-${n.id}`} className="tag orange">
                        {tr('− Nodo rimosso in B', '− Node removed in B')}: {n.id} ({n.type})
                      </span>
                    ))}
                  </div>
                )}

                {configDiff.modifiedNodes.map(node => (
                  <div key={node.nodeId} className="ab-node-diff-card">
                    <div className="ab-node-diff-title">
                      <strong>{tr('Nodo', 'Node')}: {node.nodeId}</strong>
                      <span className="tiny-label">
                        {node.typeChanged ? `${node.typeA} → ${node.typeB}` : node.typeA}
                      </span>
                    </div>
                    {node.params.length > 0 && (
                      <table className="ab-metrics-table">
                        <thead>
                          <tr>
                            <th>{tr('Parametro', 'Parameter')}</th>
                            <th>Run A</th>
                            <th>Run B</th>
                          </tr>
                        </thead>
                        <tbody>
                          {node.params.map(p => (
                            <tr key={p.key}>
                              <td>
                                <code>{p.key}</code>
                              </td>
                              <td>
                                <code>{formatConfigValue(p.valueA, locale)}</code>
                              </td>
                              <td>
                                <code>{formatConfigValue(p.valueB, locale)}</code>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>
                ))}

                {(configDiff.addedEdges.length > 0 || configDiff.removedEdges.length > 0) && (
                  <div className="ab-diff-chips">
                    {configDiff.addedEdges.map(e => (
                      <span
                        key={`edge-add-${e.source}-${e.source_port}-${e.target}-${e.target_port}`}
                        className="tag green"
                      >
                        {tr('+ Arco', '+ Edge')}: {e.source}.{e.source_port} → {e.target}.{e.target_port}
                      </span>
                    ))}
                    {configDiff.removedEdges.map(e => (
                      <span
                        key={`edge-rem-${e.source}-${e.source_port}-${e.target}-${e.target_port}`}
                        className="tag orange"
                      >
                        {tr('− Arco', '− Edge')}: {e.source}.{e.source_port} → {e.target}.{e.target_port}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </section>
      )}

      {recent.length === 0 ? (
        <p className="ab-empty-note">{tr('Le tue esecuzioni appariranno qui.', 'Your runs will appear here.')}</p>
      ) : (
        <>
          <div className="compact-filter-bar">
            <label className="searchable-picker-search">
              <Search size={14} aria-hidden="true" />
              <input
                type="search"
                aria-label={tr('Cerca nello storico run', 'Search run history')}
                placeholder={tr('Cerca domanda, modello o modalità…', 'Search question, model, or mode…')}
                value={historyQuery}
                onChange={e => setHistoryQuery(e.target.value)}
              />
            </label>
            <div className="searchable-picker-chips" role="group" aria-label={tr('Filtro stato run', 'Run status filter')}>
              {([
                ['all', tr('Tutte', 'All')],
                ['completed', tr('Completate', 'Completed')],
                ['retrieval_only', tr('Solo retrieval', 'Retrieval only')],
                ['issues', tr('Annullate/Errori', 'Cancelled/Errors')],
              ] as const).map(([id, label]) => (
                <button
                  type="button"
                  key={id}
                  className={`picker-chip ${historyCategory === id ? 'active' : ''}`}
                  aria-pressed={historyCategory === id}
                  onClick={() => setHistoryCategory(id)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          {filteredRecent.length === 0 ? (
            <p className="ab-empty-note">{tr('Nessuna esecuzione corrisponde ai filtri.', 'No runs match the filters.')}</p>
          ) : (
            <div className="workspace-history-list">
              {filteredRecent.map(item => {
            const meta = statusMeta(item.status, locale);
            const isA = runAId === item.id;
            const isB = runBId === item.id;
            return (
              <div
                className={`workspace-history-item ${isA || isB ? 'ab-selected' : ''}`}
                key={item.id}
              >
                <button
                  type="button"
                  className="workspace-history-open"
                  data-run-id={item.id}
                  disabled={locked || deletingRunId === item.id}
                  onClick={() => onOpenRun(item.id)}
                >
                  <History size={14} className="workspace-history-icon" />
                  <div className="workspace-history-body">
                    <div className="workspace-history-title-row">
                      <span className={`tag ${meta.tone}`}>{meta.label}</span>
                      {item.mode && <span className="tag">{item.mode}</span>}
                      <span className="workspace-history-date">
                        {formatDateTime(item.started_at, locale)}
                      </span>
                      <strong className="workspace-history-question">{item.question}</strong>
                    </div>
                    <div className="workspace-history-meta">
                      <span>
                        {tr('Modello', 'Model')}:{' '}
                        <strong>
                          {item.model ??
                            (item.generation_enabled === false ? tr('Solo retrieval', 'Retrieval only') : '—')}
                        </strong>
                      </span>
                      <span>
                        {tr('Latenza', 'Latency')}: <strong>{formatTime(item.duration_ms, locale)}</strong>
                      </span>
                      <span>
                        {tr('Costo', 'Cost')}: <strong>{formatMoney(item.cost_reported_usd, item.cost_source, locale)}</strong>
                        {item.cost_partial && (
                          <span className="tag orange workspace-history-partial">{tr('parziale', 'partial')}</span>
                        )}
                      </span>
                      {!!item.node_revisions?.length && <span className="workspace-history-revisions">
                        {tr('Revisioni', 'Revisions')}: <strong>{item.node_revisions.map(revision => `${revision.name} ${revision.revision_id.slice(0, 8)}`).join(' · ')}</strong>
                      </span>}
                    </div>
                  </div>
                </button>

                <div className="workspace-history-actions">
                  <button
                    type="button"
                    className={`ab-pick-btn ${isA ? 'selected' : ''}`}
                    aria-pressed={isA}
                    aria-label={tr(`Seleziona run ${item.id.slice(0, 8)} come Run A`, `Select run ${item.id.slice(0, 8)} as Run A`)}
                    title={tr('Seleziona come Run A', 'Select as Run A')}
                    onClick={() => selectSlot('A', item.id)}
                  >
                    A
                  </button>
                  <button
                    type="button"
                    className={`ab-pick-btn ${isB ? 'selected' : ''}`}
                    aria-pressed={isB}
                    aria-label={tr(`Seleziona run ${item.id.slice(0, 8)} come Run B`, `Select run ${item.id.slice(0, 8)} as Run B`)}
                    title={tr('Seleziona come Run B', 'Select as Run B')}
                    onClick={() => selectSlot('B', item.id)}
                  >
                    B
                  </button>

                  {confirmDeleteRunId === item.id ? (
                    <span
                      className="workspace-history-confirm"
                      role="group"
                      aria-label={tr(`Conferma eliminazione run ${item.id.slice(0, 8)}`, `Confirm deleting run ${item.id.slice(0, 8)}`)}
                    >
                      <button
                        type="button"
                        className="studio-remove"
                        disabled={locked || deletingRunId === item.id}
                        onClick={() => onDeleteRun(item.id)}
                      >
                        <Trash2 size={13} />
                        {tr('Conferma', 'Confirm')}
                      </button>
                      <button
                        type="button"
                        className="text-button"
                        disabled={deletingRunId === item.id}
                        onClick={() => onSetConfirmDeleteRunId(null)}
                      >
                        {tr('Annulla', 'Cancel')}
                      </button>
                    </span>
                  ) : (
                    <button
                      type="button"
                      className="studio-icon-button"
                      aria-label={tr(`Elimina run ${item.id.slice(0, 8)}`, `Delete run ${item.id.slice(0, 8)}`)}
                      title={tr('Elimina run', 'Delete run')}
                      disabled={locked || deletingRunId === item.id}
                      onClick={() => onSetConfirmDeleteRunId(item.id)}
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
              </div>
            );
              })}
            </div>
          )}
        </>
      )}
    </section>
  );
}
