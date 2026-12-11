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
import { useUIPreferences } from './uiPreferences';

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

const formatNumber = (n: number | null | undefined, digits = 0) =>
  n == null ? '—' : n.toLocaleString('it-IT', { maximumFractionDigits: digits });

const formatTime = (ms: number | null | undefined) =>
  ms == null ? '—' : ms < 1000 ? `${formatNumber(ms, 1)} ms` : `${formatNumber(ms / 1000, 2)} s`;

const formatMoney = (n: number | null | undefined, costSource?: string | null) =>
  n == null ? '—' : `$${n.toFixed(6)}${formatLocalCostSuffix(costSource)}`;

const formatPercent = (n: number | null | undefined) =>
  n == null ? '—' : `${formatNumber(n * 100, 1)}%`;

function formatDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso || '—';
  return date.toLocaleString('it-IT', { dateStyle: 'short', timeStyle: 'short' });
}

function statusMeta(status: string): { label: string; tone: 'green' | 'orange' | 'purple' | '' } {
  switch (status) {
    case 'completed':
      return { label: 'Completata', tone: 'green' };
    case 'retrieval_only':
      return { label: 'Solo retrieval', tone: '' };
    case 'running':
      return { label: 'In corso', tone: 'purple' };
    case 'cancelled':
      return { label: 'Annullata', tone: 'orange' };
    case 'interrupted':
      return { label: 'Interrotta', tone: 'orange' };
    case 'blocked_configuration':
      return { label: 'Bloccata', tone: 'orange' };
    case 'needs_clarification':
      return { label: 'Chiarimento', tone: 'orange' };
    case 'no_result':
      return { label: 'Nessun risultato', tone: 'orange' };
    case 'failed':
      return { label: 'Errore', tone: 'orange' };
    default:
      return { label: status, tone: '' };
  }
}

function formatMetricValue(value: number | null, unit: MetricDelta['unit']): string {
  if (value == null) return '—';
  switch (unit) {
    case 'ms':
      return formatTime(value);
    case 'tokens':
      return formatNumber(value);
    case 'usd':
      return formatMoney(value);
    case 'percent':
      return formatPercent(value);
    case 'score':
      return formatNumber(value, 3);
  }
}

function formatMetricDelta(delta: number | null, unit: MetricDelta['unit']): string {
  if (delta == null) return '—';
  if (delta === 0) return '0';
  const sign = delta > 0 ? '+' : '−';
  const abs = Math.abs(delta);
  switch (unit) {
    case 'ms':
      return `${sign}${formatTime(abs)}`;
    case 'tokens':
      return `${sign}${formatNumber(abs)}`;
    case 'usd':
      return `${sign}$${abs.toFixed(6)}`;
    case 'percent':
      return `${sign}${formatNumber(abs * 100, 1)} pp`;
    case 'score':
      return `${sign}${formatNumber(abs, 3)}`;
  }
}

function formatConfigValue(value: unknown): string {
  if (value === undefined) return 'non impostato';
  if (value === null) return '—';
  if (typeof value === 'boolean') return value ? 'Sì' : 'No';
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
    const q = historyQuery.trim().toLocaleLowerCase('it');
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
  }, [recent, historyQuery, historyCategory]);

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
      setCompareError(e instanceof Error ? e.message : 'Impossibile caricare le run per il confronto.');
    } finally {
      setLoadingCompare(false);
    }
  }

  const comparedRunA = compareIds ? runCache[compareIds.a] ?? null : null;
  const comparedRunB = compareIds ? runCache[compareIds.b] ?? null : null;

  const metricDeltas = useMemo(
    () => (comparedRunA && comparedRunB ? computeMetricDeltas(comparedRunA, comparedRunB) : []),
    [comparedRunA, comparedRunB],
  );
  const chunkDiff = useMemo(
    () => (comparedRunA && comparedRunB ? diffRunChunks(comparedRunA, comparedRunB) : null),
    [comparedRunA, comparedRunB],
  );
  const configDiff = useMemo(
    () => (comparedRunA && comparedRunB ? diffRunConfigs(comparedRunA, comparedRunB) : null),
    [comparedRunA, comparedRunB],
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
    const meta = statusMeta(item.status);
    const summary = recentById[item.run_id];
    const isPartial = isPartialCost(item);
    return (
      <div className="ab-column panel">
        <div className="ab-column-header">
          <div className="ab-column-badges">
            <span className="ab-slot-badge">{label}</span>
            <span className={`tag ${meta.tone}`}>{meta.label}</span>
            {item.retrieval?.mode && <span className="tag">{item.retrieval.mode}</span>}
            {isPartial && <span className="tag orange">Costo parziale</span>}
          </div>
          <span className="tiny-label">{item.run_id.slice(0, 8)}</span>
        </div>
        <p className="ab-question">{item.question}</p>
        <div className="ab-meta-strip">
          <span>{summary ? formatDateTime(summary.started_at) : '—'}</span>
          <span>
            {item.model ?? (item.generation_enabled === false ? 'Solo retrieval' : 'Modello n/d')}
          </span>
          <span>{formatTime(item.metrics?.total_ms)}</span>
          <span>
            {formatMoney(
              item.metrics?.query_cost_usd ?? item.pipeline?.cost_reported_usd ?? item.metrics?.cost_usd,
              item.metrics?.cost_source ?? item.pipeline?.cost_source,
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
        {!!item.workspace_dependencies?.length && <small className="run-workspace-dependencies">HTTP: {item.workspace_dependencies.map(dependency => `${dependency.name} ${dependency.config_hash.slice(0, 8)}`).join(' · ')}</small>}
        <div className="ab-answer-text">
          {item.answer?.text ??
            (item.status === 'retrieval_only'
              ? 'Solo retrieval: nessuna risposta generata.'
              : item.error ?? 'Nessuna risposta disponibile.')}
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
            {label} · {item.retrieved.length} chunk / {citations.length} citazioni
          </strong>
        </div>
        {citations.length > 0 && (
          <div className="ab-citations">
            <span className="ab-sublabel">
              <BookOpen size={13} /> Fonti citate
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
          <p className="ab-empty-note">Nessun chunk recuperato.</p>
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
                  ? 'Condiviso'
                  : side === 'A'
                    ? 'Solo A'
                    : 'Solo B';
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
                      {hit.chunk.page ? `Pagina ${hit.chunk.page} · ` : ''}
                      {hit.chunk.section ?? 'Testo del documento'}
                    </small>
                  </div>
                  <pre className={isExpanded ? '' : 'clamped'}>{hit.chunk.text}</pre>
                  <div className="ab-chunk-actions">
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => toggleChunkExpanded(expandKey)}
                    >
                      {isExpanded ? 'Riduci' : 'Espandi'} <ChevronDown size={12} />
                    </button>
                    <button
                      type="button"
                      className="text-button"
                      onClick={() =>
                        onOpenSource(`/api/runs/${item.run_id}/chunks/${hit.chunk.id}/source`)
                      }
                    >
                      Apri fonte <ArrowUpRight size={13} />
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
          <h2>Esecuzioni recenti</h2>
          <p>
            Seleziona una run per aprirla oppure scegli <strong>A</strong> e <strong>B</strong> per
            il confronto affiancato.
          </p>
        </div>
        <div className="ab-toolbar" aria-label="Controlli confronto A/B">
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
                title="Scambia Run A e Run B"
              >
                <ArrowLeftRight size={13} /> Scambia
              </button>
              <button
                type="button"
                className="text-button"
                onClick={clearSelection}
              >
                Azzera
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
            Confronta A/B
          </button>
        </div>
      </div>

      {compareError && (
        <div className="ab-error-banner" role="alert">
          {compareError}
        </div>
      )}

      {comparedRunA && comparedRunB && chunkDiff && configDiff && (
        <section className="ab-compare-panel" aria-label="Confronto A/B">
          <div className="ab-compare-header">
            <div>
              <span className="eyebrow">CONFRONTO A/B</span>
              <h3>
                Run A ({comparedRunA.run_id.slice(0, 8)}) vs Run B ({comparedRunB.run_id.slice(0, 8)})
              </h3>
            </div>
            <div className="ab-compare-header-actions">
              <button type="button" className="secondary-button" onClick={swapSelection}>
                <ArrowLeftRight size={14} /> Scambia A ↔ B
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => setCompareIds(null)}
                aria-label="Chiudi confronto A/B"
              >
                <X size={14} /> Chiudi confronto
              </button>
            </div>
          </div>

          <div className="ab-section">
            <h4>1. Risposte affiancate</h4>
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
            <h4>{tr('Dipendenze HTTP effettive', 'Effective HTTP dependencies')}</h4>
            {workspaceDependencyDiff.length ? <div className="ab-revision-diff">
              {workspaceDependencyDiff.map(change => <article key={change.key}>
                <strong>{change.name}</strong><small>{change.key}</small>
                <span>{change.before ? `A: ${change.before.slice(0, 12)}` : tr('A: assente', 'A: absent')}</span>
                <span>{change.after ? `B: ${change.after.slice(0, 12)}` : tr('B: assente', 'B: absent')}</span>
              </article>)}
            </div> : <p className="ab-empty-note">{tr('Nessuna differenza nelle dipendenze HTTP.', 'No differences in HTTP dependencies.')}</p>}
          </div>

          <div className="ab-section">
            <div className="ab-section-heading">
              <h4>2. Metriche e delta (B − A)</h4>
              {(isPartialCost(comparedRunA) || isPartialCost(comparedRunB)) && (
                <span className="tag orange">Costo parziale su almeno una run</span>
              )}
            </div>
            {metricDeltas.length === 0 ? (
              <p className="ab-empty-note">Nessuna metrica numerica disponibile per il confronto.</p>
            ) : (
              <div className="ab-table-wrap">
                <table className="ab-metrics-table">
                  <thead>
                    <tr>
                      <th>Metrica</th>
                      <th>Run A</th>
                      <th>Run B</th>
                      <th>Delta (B − A)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {metricDeltas.map(row => (
                      <tr key={row.key}>
                        <td>{row.label}</td>
                        <td>{formatMetricValue(row.valueA, row.unit)}</td>
                        <td>{formatMetricValue(row.valueB, row.unit)}</td>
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
                            {formatMetricDelta(row.delta, row.unit)}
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
              <h4>3. Citazioni e chunk recuperati</h4>
              <div className="ab-chunk-summary-pills">
                <span className="tag green">Condivisi: {chunkDiff.shared.length}</span>
                <span className="tag purple">Solo A: {chunkDiff.onlyA.length}</span>
                <span className="tag orange">Solo B: {chunkDiff.onlyB.length}</span>
              </div>
            </div>
            <div className="ab-grid-two">
              {renderCompareChunksColumn('Run A', comparedRunA)}
              {renderCompareChunksColumn('Run B', comparedRunB)}
            </div>
          </div>

          <div className="ab-section">
            <h4>4. Differenze di parametri e Flowgraph</h4>
            {!configDiff.hasChanges ? (
              <p className="ab-empty-note">
                Nessuna differenza di parametri o struttura Flowgraph tra Run A e Run B.
              </p>
            ) : (
              <div className="ab-config-diffs">
                {configDiff.topLevel.length > 0 && (
                  <div className="ab-table-wrap">
                    <table className="ab-metrics-table">
                      <thead>
                        <tr>
                          <th>Configurazione</th>
                          <th>Run A</th>
                          <th>Run B</th>
                        </tr>
                      </thead>
                      <tbody>
                        {configDiff.topLevel.map(item => (
                          <tr key={item.key}>
                            <td>{item.label}</td>
                            <td>
                              <code>{formatConfigValue(item.valueA)}</code>
                            </td>
                            <td>
                              <code>{formatConfigValue(item.valueB)}</code>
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
                        + Nodo in B: {n.id} ({n.type})
                      </span>
                    ))}
                    {configDiff.removedNodes.map(n => (
                      <span key={`rem-${n.id}`} className="tag orange">
                        − Nodo rimosso in B: {n.id} ({n.type})
                      </span>
                    ))}
                  </div>
                )}

                {configDiff.modifiedNodes.map(node => (
                  <div key={node.nodeId} className="ab-node-diff-card">
                    <div className="ab-node-diff-title">
                      <strong>Nodo: {node.nodeId}</strong>
                      <span className="tiny-label">
                        {node.typeChanged ? `${node.typeA} → ${node.typeB}` : node.typeA}
                      </span>
                    </div>
                    {node.params.length > 0 && (
                      <table className="ab-metrics-table">
                        <thead>
                          <tr>
                            <th>Parametro</th>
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
                                <code>{formatConfigValue(p.valueA)}</code>
                              </td>
                              <td>
                                <code>{formatConfigValue(p.valueB)}</code>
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
                        + Arco: {e.source}.{e.source_port} → {e.target}.{e.target_port}
                      </span>
                    ))}
                    {configDiff.removedEdges.map(e => (
                      <span
                        key={`edge-rem-${e.source}-${e.source_port}-${e.target}-${e.target_port}`}
                        className="tag orange"
                      >
                        − Arco: {e.source}.{e.source_port} → {e.target}.{e.target_port}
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
        <p className="ab-empty-note">Le tue esecuzioni appariranno qui.</p>
      ) : (
        <>
          <div className="compact-filter-bar">
            <label className="searchable-picker-search">
              <Search size={14} aria-hidden="true" />
              <input
                type="search"
                aria-label="Cerca nello storico run"
                placeholder="Cerca domanda, modello o modalità…"
                value={historyQuery}
                onChange={e => setHistoryQuery(e.target.value)}
              />
            </label>
            <div className="searchable-picker-chips" role="group" aria-label="Filtro stato run">
              {[
                ['all', 'Tutte'],
                ['completed', 'Completate'],
                ['retrieval_only', 'Solo retrieval'],
                ['issues', 'Annullate/Errori'],
              ].map(([id, label]) => (
                <button
                  type="button"
                  key={id}
                  className={`picker-chip ${historyCategory === id ? 'active' : ''}`}
                  aria-pressed={historyCategory === id}
                  onClick={() => setHistoryCategory(id as typeof historyCategory)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          {filteredRecent.length === 0 ? (
            <p className="ab-empty-note">Nessuna esecuzione corrisponde ai filtri.</p>
          ) : (
            <div className="workspace-history-list">
              {filteredRecent.map(item => {
            const meta = statusMeta(item.status);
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
                        {formatDateTime(item.started_at)}
                      </span>
                      <strong className="workspace-history-question">{item.question}</strong>
                    </div>
                    <div className="workspace-history-meta">
                      <span>
                        Modello:{' '}
                        <strong>
                          {item.model ??
                            (item.generation_enabled === false ? 'Solo retrieval' : '—')}
                        </strong>
                      </span>
                      <span>
                        Latenza: <strong>{formatTime(item.duration_ms)}</strong>
                      </span>
                      <span>
                        Costo: <strong>{formatMoney(item.cost_reported_usd, item.cost_source)}</strong>
                        {item.cost_partial && (
                          <span className="tag orange workspace-history-partial">parziale</span>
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
                    aria-label={`Seleziona run ${item.id.slice(0, 8)} come Run A`}
                    title="Seleziona come Run A"
                    onClick={() => selectSlot('A', item.id)}
                  >
                    A
                  </button>
                  <button
                    type="button"
                    className={`ab-pick-btn ${isB ? 'selected' : ''}`}
                    aria-pressed={isB}
                    aria-label={`Seleziona run ${item.id.slice(0, 8)} come Run B`}
                    title="Seleziona come Run B"
                    onClick={() => selectSlot('B', item.id)}
                  >
                    B
                  </button>

                  {confirmDeleteRunId === item.id ? (
                    <span
                      className="workspace-history-confirm"
                      role="group"
                      aria-label={`Conferma eliminazione run ${item.id.slice(0, 8)}`}
                    >
                      <button
                        type="button"
                        className="studio-remove"
                        disabled={locked || deletingRunId === item.id}
                        onClick={() => onDeleteRun(item.id)}
                      >
                        <Trash2 size={13} />
                        Conferma
                      </button>
                      <button
                        type="button"
                        className="text-button"
                        disabled={deletingRunId === item.id}
                        onClick={() => onSetConfirmDeleteRunId(null)}
                      >
                        Annulla
                      </button>
                    </span>
                  ) : (
                    <button
                      type="button"
                      className="studio-icon-button"
                      aria-label={`Elimina run ${item.id.slice(0, 8)}`}
                      title="Elimina run"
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
