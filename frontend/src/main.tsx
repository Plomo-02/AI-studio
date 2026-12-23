import React, { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Activity,
  ArrowDownToLine,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Bot,
  Check,
  ChevronDown,
  CircleHelp,
  ClipboardCheck,
  Clock3,
  Database,
  FileText,
  Layers3,
  LoaderCircle,
  MessageSquare,
  Network,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  Square,
  Terminal,
  Workflow,
  X,
  Zap,
} from 'lucide-react';
import '@xyflow/react/dist/style.css';
import './style.css';
import './retrieval.css';
import './workspace.css';
import './setup.css';
import './experiments.css';
import { api } from './api';
import { shortName } from './formatters';
import { formatLocalCostSuffix } from './providerCapabilities';
import { chunkingLabel, type ChunkConfig } from './ChunkingPanel';
import { ConversationTopbar } from './ConversationTopbar';
import { FlowIcon, getStateLabel } from './GraphFlow';
import { repeatExitSummary } from './runRevisions';
import { QuickModelSwitcher } from './QuickModelSwitcher';
import { invalidateProviderCache } from './ProviderOverrideField';
import { GraphAgentResult } from './GraphAgentResult';
import type { StudioIndex } from './GraphStudio';
import type { Graph } from './graphTypes';
import { assertJobCompleted, cancelJob, formatJobProgress, startAndPollJob, type AsyncJob } from './jobs';
import type { Conversation } from './memoryTypes';
import {
  getSectionMetadata,
  isAdvisorBetaEnabled,
  parseSectionFromHash,
  sanitizeSection,
  sectionToHash,
  setAdvisorBetaEnabled,
  type WorkspaceSection,
} from './navigation';
import { RewriteResult } from './RewriteResult';
import { UIPreferencesBar, UIPreferencesProvider, useUIPreferences } from './uiPreferences';
import { WorkspaceOnboardingBanner } from './WorkspaceOnboardingBanner';
import type { Citation, Example, Judgment, Recent, Run, SearchMode, SourceView, Status } from './types';

const AdvisorPanel = lazy(() => import('./AdvisorPanel').then(m => ({ default: m.AdvisorPanel })));
const DocumentsIngestionPanel = lazy(() =>
  import('./DocumentsIngestionPanel').then(m => ({ default: m.DocumentsIngestionPanel })),
);
const GoldenDatasetPanel = lazy(() =>
  import('./GoldenDatasetPanel').then(m => ({ default: m.GoldenDatasetPanel })),
);
const GraphRagPanel = lazy(() => import('./GraphRagPanel').then(m => ({ default: m.GraphRagPanel })));
const GraphStudio = lazy(() => import('./GraphStudio').then(m => ({ default: m.GraphStudio })));
const RunHistoryCompare = lazy(() =>
  import('./RunHistoryCompare').then(m => ({ default: m.RunHistoryCompare })),
);
const SetupPanel = lazy(() => import('./SetupPanel').then(m => ({ default: m.SetupPanel })));

const getSearchLabel = (mode: SearchMode | 'graph', locale: 'it' | 'en') =>
  ({
    bm25: locale === 'it' ? 'Lessicale BM25' : 'Lexical BM25',
    dense: locale === 'it' ? 'Semantica densa' : 'Dense semantic',
    hybrid: locale === 'it' ? 'Ibrida RRF' : 'Hybrid RRF',
    graph: 'GraphRAG',
  })[mode] ?? mode;

const money = (n: number | null | undefined) => (n == null ? '—' : `$${n.toFixed(6)}`);
const unicodeSlice = (value: string, start: number, end?: number) =>
  Array.from(value).slice(start, end).join('');
const errorText = (error: unknown, fallback = 'An error occurred.') =>
  error instanceof Error ? error.message : fallback;

function App() {
  const { locale, tr, setThemeMode, setLocaleMode } = useUIPreferences();
  const number = (n: number | null | undefined, digits = 0) =>
    n == null ? '—' : n.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US', { maximumFractionDigits: digits });
  const time = (ms: number | null | undefined) =>
    ms == null ? '—' : ms < 1000 ? `${number(ms, 1)} ms` : `${number(ms / 1000, 2)} s`;
  const percent = (n: number | null | undefined) =>
    n == null ? '—' : `${number(n * 100, 1)}%`;
  const [advisorBetaEnabled, setAdvisorBetaState] = useState<boolean>(() => isAdvisorBetaEnabled());
  const [section, setSection] = useState<WorkspaceSection>(() =>
    parseSectionFromHash(window.location.hash, { advisorEnabled: isAdvisorBetaEnabled() }),
  );

  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [useRewrite, setUseRewrite] = useState(true);
  const [status, setStatus] = useState<Status | null>(null);
  const [examples, setExamples] = useState<Example[]>([]);
  const [recent, setRecent] = useState<Recent[]>([]);
  const [question, setQuestion] = useState('');
  const [exampleId, setExampleId] = useState('');
  const [topK, setTopK] = useState(5);
  const [contextTokens, setContextTokens] = useState(2400);
  const [documentName, setDocumentName] = useState('');
  const [generate, setGenerate] = useState(true);
  const [searchMode, setSearchMode] = useState<SearchMode>('bm25');
  const [candidateK, setCandidateK] = useState(20);
  const [rrfK, setRrfK] = useState(60);
  const [minScore, setMinScore] = useState<number | null>(null);
  const [maxPerDocument, setMaxPerDocument] = useState<number | null>(null);
  const [sectionContains, setSectionContains] = useState('');
  const [indexing, setIndexing] = useState(false);
  const [semanticJob, setSemanticJob] = useState<AsyncJob | null>(null);
  const [chunkingBusy, setChunkingBusy] = useState(false);
  const [graphBusy, setGraphBusy] = useState(false);
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState(false);
  const [judging, setJudging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState('answer');

  const [chunkingTarget, setChunkingTarget] = useState<{ nodeId: string; source: StudioIndex } | null>(null);
  const [indexUpdate, setIndexUpdate] = useState<{ nodeId: string; indexId: string; revision: number } | null>(null);
  const [graphRevision, setGraphRevision] = useState(0);
  const [indexesRevision, setIndexesRevision] = useState(0);
  const [indexVersions, setIndexVersions] = useState<
    { id: string; name?: string; documents: number; chunks: number }[]
  >([]);
  const [advisorGraph, setAdvisorGraph] = useState<Graph | null>(null);
  const [incomingGraph, setIncomingGraph] = useState<{ graph: Graph; name: string; revision: number } | null>(null);
  const [experimentRevision, setExperimentRevision] = useState(0);
  const [chunkDraft, setChunkDraft] = useState<ChunkConfig | null>(null);
  const [pendingImport, setPendingImport] = useState<string | null>(null);

  const [expanded, setExpanded] = useState<string | null>(null);
  const [source, setSource] = useState<SourceView | null>(null);
  const [loadingSource, setLoadingSource] = useState(false);
  const [confirmDeleteRunId, setConfirmDeleteRunId] = useState<string | null>(null);
  const [deletingRunId, setDeletingRunId] = useState<string | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [legalOpen, setLegalOpen] = useState(false);

  const modalRef = useRef<HTMLDialogElement>(null);
  const legalModalRef = useRef<HTMLDialogElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const locked = busy || judging || indexing || chunkingBusy || graphBusy;

  const navigate = useCallback(
    (target: WorkspaceSection, options?: { keepChunkingTarget?: boolean }) => {
      const next = sanitizeSection(target, advisorBetaEnabled);
      if (next !== 'documents' || !options?.keepChunkingTarget) {
        setChunkingTarget(null);
      }
      if (next !== 'documents') {
        setPendingImport(null);
      }
      setSection(next);
      const nextHash = sectionToHash(next, advisorBetaEnabled);
      if (window.location.hash !== nextHash) {
        window.location.hash = nextHash;
      }
    },
    [advisorBetaEnabled],
  );

  // Normalize initial hash and keep browser Back/Forward synchronized
  useEffect(() => {
    const resolved = parseSectionFromHash(window.location.hash, {
      advisorEnabled: advisorBetaEnabled,
    });
    setSection(resolved);
    const canonical = sectionToHash(resolved, advisorBetaEnabled);
    if (window.location.hash !== canonical) {
      window.history.replaceState(null, '', canonical);
    }

    const onHashChange = () => {
      const next = parseSectionFromHash(window.location.hash, {
        advisorEnabled: advisorBetaEnabled,
      });
      const expected = sectionToHash(next, advisorBetaEnabled);
      if (window.location.hash !== expected) {
        window.history.replaceState(null, '', expected);
      }
      if (next !== 'documents') {
        setPendingImport(null);
        setChunkingTarget(null);
      }
      setSection(next);
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, [advisorBetaEnabled]);

  useEffect(() => {
    setChunkDraft(null);
  }, [status?.index?.id]);

  function toggleAdvisorBeta(enabled: boolean) {
    setAdvisorBetaEnabled(enabled);
    setAdvisorBetaState(enabled);
    api.put('/api/ui-preferences', { advisor_beta: enabled }).catch(() => {});
    if (!enabled && section === 'advisor') {
      setSection('graphs');
      window.history.replaceState(null, '', sectionToHash('graphs', false));
    }
  }

  async function refreshIndexesList() {
    try {
      const res = await api<{
        versions: { id: string; name?: string; documents: number; chunks: number }[];
      }>('/api/indexes');
      setIndexVersions(res.versions ?? []);
    } catch {
      setIndexVersions([]);
    }
  }

  async function indexChanged() {
    const [nextStatus, nextExamples] = await Promise.all([
      api<Status>('/api/status'),
      api<Example[]>('/api/questions').catch(() => [] as Example[]),
    ]);
    setStatus(nextStatus);
    setExamples(nextExamples);
    setIndexesRevision(v => v + 1);
    setRun(null);
    setExpanded(null);
    setExampleId('');
    setDocumentName('');
    void refreshIndexesList();
  }

  async function refreshStatusOnly() {
    invalidateProviderCache();
    const nextStatus = await api<Status>('/api/status');
    setStatus(nextStatus);
    setIndexesRevision(v => v + 1);
    void refreshIndexesList();
  }

  async function switchActiveIndex(nextIndexId: string) {
    if (!nextIndexId || nextIndexId === status?.index?.id || locked) return;
    setError(null);
    try {
      await api.post(`/api/indexes/${nextIndexId}/activate`, {});
      await indexChanged();
    } catch (e) {
      setError(errorText(e));
    }
  }

  function selectConversation(next: Conversation | null) {
    if (next?.id !== conversation?.id) setRun(null);
    setConversation(next);
  }

  async function acceptRun(result: Run) {
    setRun(result);
    setQuestion(result.question);
    setExampleId('');
    await refreshHistory();
    if (result.conversation_id) {
      setConversation(await api<Conversation>(`/api/conversations/${result.conversation_id}`));
    }
  }

  async function refreshHistory() {
    setRecent(await api<Recent[]>('/api/runs'));
  }

  async function deleteRun(id: string) {
    if (locked || deletingRunId) return;
    setDeletingRunId(id);
    setError(null);
    try {
      await api.delete<{ deleted: boolean }>(`/api/runs/${id}`);
      setRecent(previous => previous.filter(item => item.id !== id));
      if (run?.run_id === id) setRun(null);
      setConfirmDeleteRunId(null);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setDeletingRunId(null);
    }
  }

  useEffect(() => {
    api<Status>('/api/status').then(setStatus).catch(e => setError(errorText(e)));
    api<Example[]>('/api/questions').then(setExamples).catch(() => setExamples([]));
    api<{ configured: boolean; theme: 'light' | 'dark'; locale: 'it' | 'en'; advisor_beta: boolean }>(
      '/api/ui-preferences',
    )
      .then(prefs => {
        if (!prefs?.configured) return;
        setThemeMode(prefs.theme);
        setLocaleMode(prefs.locale);
        setAdvisorBetaEnabled(prefs.advisor_beta);
        setAdvisorBetaState(prefs.advisor_beta);
      })
      .catch(() => {});
    refreshHistory().catch(e => setError(errorText(e)));
    void refreshIndexesList();
  }, [setThemeMode, setLocaleMode]);

  useEffect(() => {
    if (source) modalRef.current?.showModal();
    else modalRef.current?.close();
  }, [source]);

  useEffect(() => {
    const dialog = legalModalRef.current;
    if (!dialog) return;
    if (legalOpen) {
      if (!dialog.open) dialog.showModal();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [legalOpen]);

  async function prepareSemantic() {
    setIndexing(true);
    setError(null);
    try {
      const terminal = await startAndPollJob('/api/semantic-index', {}, { onUpdate: setSemanticJob });
      if (terminal.status !== 'cancelled') {
        assertJobCompleted(
          terminal,
          tr('Indicizzazione semantica non completata.', 'Semantic indexing did not complete.'),
        );
      }
      setStatus(await api<Status>('/api/status'));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setIndexing(false);
      setSemanticJob(null);
    }
  }

  function chooseExample(id: string) {
    setExampleId(id);
    const example = examples.find(e => e.id === id);
    if (example) setQuestion(example.question);
    textarea.current?.focus();
  }

  async function submit(event?: React.FormEvent) {
    event?.preventDefault();
    if (!question.trim() || locked) return;
    setBusy(true);
    setError(null);
    setRun(null);
    setExpanded(null);
    setTab('answer');
    try {
      const result = await api<Run>('/api/query', {
        question,
        top_k: topK,
        context_tokens: contextTokens,
        document_name: documentName || null,
        benchmark_id: exampleId || null,
        generate,
        mode: searchMode,
        candidate_k: candidateK,
        rrf_k: rrfK,
        min_score: minScore,
        max_per_document: maxPerDocument,
        section_contains: sectionContains || null,
        conversation_id: conversation?.id ?? null,
        conversation_revision: conversation?.revision ?? null,
        rewrite: conversation && useRewrite ? {} : null,
      });
      await acceptRun(result);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function openHistory(id: string) {
    if (locked) return;
    setError(null);
    setBusy(true);
    navigate('playground');
    try {
      const result = await api<Run>(`/api/runs/${id}`);
      setRun(result);
      if (result.conversation_id && result.index_id === status?.index?.id) {
        setConversation(await api<Conversation>(`/api/conversations/${result.conversation_id}`));
      }
      setQuestion(result.question);
      setSearchMode(
        result.retrieval?.mode === 'graph' ? 'bm25' : result.retrieval?.mode ?? 'bm25',
      );
      setExampleId('');
      setTab('answer');
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function openSource(path: string) {
    setLoadingSource(true);
    try {
      setSource(await api<SourceView>(path));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setLoadingSource(false);
    }
  }

  async function judge() {
    if (!run || locked) return;
    const id = run.run_id;
    setJudging(true);
    setError(null);
    try {
      const result = await api<Judgment>(`/api/runs/${id}/judge`, {});
      setRun(previous => (previous?.run_id === id ? { ...previous, judgment: result } : previous));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setJudging(false);
    }
  }

  const m = run?.metrics;
  const index = status?.index ?? null;
  const runMode = run?.retrieval?.mode ?? 'bm25';
  const scoreType = run?.retrieval?.score_type ?? runMode;
  const scoreHelp =
    scoreType === 'evidence_merge'
      ? tr(
          'Risultati uniti e deduplicati: prima A, poi B. Gli score conservano la scala della propria ricerca.',
          'Merged and deduplicated results: A first, then B. Scores retain their original search scale.',
        )
      : scoreType === 'graph_rrf'
        ? tr(
            'Fusione RRF pesata tra ranking del grafo e ranking dei chunk. Non è una probabilità.',
            'Weighted RRF fusion between graph ranking and chunk ranking. Not a probability.',
          )
        : scoreType === 'graph'
          ? tr(
              'Supporto dei nodi visitati e rilevanza BM25, normalizzati sul gruppo di candidati. Non è una probabilità.',
              'Visited node support and BM25 relevance, normalized across candidates. Not a probability.',
            )
          : scoreType === 'mmr'
            ? tr(
                'MMR: rilevanza in ingresso normalizzata min–max, meno ridondanza coseno. I risultati seguono l’ordine di selezione, non lo score decrescente.',
                'MMR: min–max normalized input relevance minus cosine redundancy. Results follow selection order rather than descending score.',
              )
            : scoreType === 'rerank'
              ? tr(
                  'Score del modello reranker Provider AI; non è una probabilità di correttezza.',
                  'AI Provider reranker model score; not a correctness probability.',
                )
              : scoreType === 'query_rrf'
                ? tr(
                    'RRF tra i ranking delle diverse query. Non è una probabilità.',
                    'RRF across multiple query rankings. Not a probability.',
                  )
                : runMode === 'bm25'
                  ? tr(
                      'BM25: punteggio lessicale non limitato, non una probabilità.',
                      'BM25: unbounded lexical score, not a probability.',
                    )
                  : runMode === 'dense'
                    ? tr(
                        'Similarità coseno tra vettori normalizzati, da -1 a 1. Non è una probabilità.',
                        'Cosine similarity between normalized vectors, from -1 to 1. Not a probability.',
                      )
                    : tr(
                        'RRF: somma di 1 / (costante + posizione) nelle due classifiche. Non è una probabilità.',
                        'RRF: sum of 1 / (constant + rank) across both rankings. Not a probability.',
                      );

  const navItems: {
    id: WorkspaceSection;
    title: string;
    ariaLabel: string;
    label: string;
    icon: React.ReactNode;
  }[] = [
    {
      id: 'graphs',
      title: tr('Workspace Flowgraph', 'Flowgraph Workspace'),
      ariaLabel: tr('Apri Flowgraph', 'Open Flowgraph'),
      label: tr('Flowgraph', 'Flowgraph'),
      icon: <Workflow size={20} />,
    },
    {
      id: 'documents',
      title: tr('Documenti & Ingestion', 'Documents & Ingestion'),
      ariaLabel: tr('Apri documenti e ingestion', 'Open documents and ingestion'),
      label: tr('Documenti', 'Documents'),
      icon: <Database size={20} />,
    },
    {
      id: 'playground',
      title: tr('Risultati e test', 'Results and Playground'),
      ariaLabel: tr('Apri risultati e test', 'Open results and playground'),
      label: tr('Risultati', 'Results'),
      icon: <MessageSquare size={20} />,
    },
    {
      id: 'knowledge',
      title: tr('Conoscenza GraphRAG', 'GraphRAG Knowledge'),
      ariaLabel: tr('Apri conoscenza GraphRAG', 'Open GraphRAG knowledge'),
      label: tr('Conoscenza', 'Knowledge'),
      icon: <Network size={20} />,
    },
    {
      id: 'golden',
      title: tr('Golden dataset', 'Golden dataset'),
      ariaLabel: tr('Apri golden dataset', 'Open golden dataset'),
      label: 'Golden',
      icon: <ClipboardCheck size={20} />,
    },
    ...(advisorBetaEnabled
      ? [
          {
            id: 'advisor' as const,
            title: tr('Consulente (Beta / In pausa)', 'Advisor (Beta / Paused)'),
            ariaLabel: tr('Apri consulente di progetto', 'Open project advisor'),
            label: tr('Consulente', 'Advisor'),
            icon: <Bot size={20} />,
          },
        ]
      : []),
    {
      id: 'settings',
      title: tr('Impostazioni', 'Settings'),
      ariaLabel: tr('Apri impostazioni', 'Open settings'),
      label: tr('Impostazioni', 'Settings'),
      icon: <Settings2 size={20} />,
    },
  ];

  const meta = getSectionMetadata(section, locale);

  return (
    <div className="app-shell">
      <aside className="workspace-rail" aria-label={tr('Strumenti del workspace', 'Workspace navigation')}>
        <button
          type="button"
          className="rail-brand"
          aria-label={tr('Torna al Flowgraph', 'Back to Flowgraph')}
          onClick={() => navigate('graphs')}
        >
          A
        </button>
        {navItems.map(item => (
          <button
            key={item.id}
            type="button"
            className={section === item.id ? 'active' : ''}
            aria-current={section === item.id ? 'page' : undefined}
            title={item.title}
            aria-label={item.ariaLabel}
            onClick={() => navigate(item.id)}
          >
            {item.icon}
            <small>{item.label}</small>
          </button>
        ))}
        <button
          type="button"
          className="rail-legal-btn"
          title={tr('Licenza e note legali', 'License & legal notices')}
          aria-label={tr('Licenza e note legali', 'License & legal notices')}
          onClick={() => setLegalOpen(true)}
        >
          <ShieldCheck size={18} />
          <small>{tr('Licenza', 'License')}</small>
        </button>
      </aside>

      <div className="main-shell">
        <header className="topbar">
          <div className="topbar-left">
            <strong className="workspace-brand">AI Studio</strong>
            <span>/</span>
            <span>{meta.railLabel}</span>
          </div>

          {(section === 'graphs' || section === 'playground' || section === 'knowledge') && (
            <ConversationTopbar
              indexId={index?.id ?? null}
              session={conversation}
              onSelect={selectConversation}
              locked={locked}
              model={status?.model ?? ''}
            />
          )}

          <div className="connection" style={{ gap: '10px' }}>
            <UIPreferencesBar />
            <QuickModelSwitcher
              status={status}
              disabled={locked}
              onChanged={refreshStatusOnly}
              onOpenSettings={() => navigate('settings')}
              onError={e => setError(errorText(e))}
            />
          </div>
        </header>

        <main className={`workspace-main ${section === 'graphs' ? 'workspace-main-studio' : ''}`}>
          {error && (
            <div role="alert" className="error-banner">
              <Activity size={17} />
              <span>{error}</span>
              <button
                type="button"
                aria-label={tr('Chiudi errore', 'Close error')}
                onClick={() => setError(null)}
              >
                <X size={15} />
              </button>
            </div>
          )}

          {section !== 'graphs' && (
            <div className="page-heading">
              <div>
                <span className="eyebrow">
                  <span />
                  {meta.eyebrow}
                </span>
                <h1>{meta.title}</h1>
                <p>{meta.description}</p>
              </div>
            </div>
          )}

          <WorkspaceOnboardingBanner
            section={section}
            status={status}
            hasIndex={Boolean(index)}
            onNavigate={navigate}
            onDetected={async () => {
              await refreshStatusOnly();
            }}
            onError={err => setError(errorText(err))}
          />

          {/* Flowgraph stays mounted while hidden so canvas zoom/undo state persists across sections, with keyboard shortcuts disabled when inactive */}
          <div className="workspace-studio-host" hidden={section !== 'graphs'}>
            {status ? (
              <Suspense fallback={<div className="studio-loading">{tr('Caricamento Flowgraph Studio…', 'Loading Flowgraph Studio…')}</div>}>
                <GraphStudio
                  active={section === 'graphs'}
                  incomingGraph={incomingGraph}
                  onGraphChange={setAdvisorGraph}
                  experimentRevision={experimentRevision}
                  onDocuments={() => navigate('documents')}
                  loadRevision={graphRevision}
                  conversation={conversation}
                  status={status}
                  examples={examples}
                  locked={locked}
                  lastRun={run}
                  onBusy={setGraphBusy}
                  onRun={async result => {
                    await acceptRun(result);
                    setSearchMode(
                      result.retrieval?.mode === 'graph'
                        ? 'bm25'
                        : result.retrieval?.mode ?? 'bm25',
                    );
                  }}
                  onOpenResult={() => {
                    navigate('playground');
                    setTab('answer');
                  }}
                  indexUpdate={indexUpdate}
                  indexesRevision={indexesRevision}
                  onStatusChanged={refreshStatusOnly}
                  onChunking={(nodeId, nodeSource) => {
                    setChunkingTarget({ nodeId, source: nodeSource });
                    setChunkDraft(nodeSource.chunk_config);
                    navigate('documents', { keepChunkingTarget: true });
                  }}
                  onKnowledge={() => navigate('knowledge')}
                  onGoldenDatasets={() => navigate('golden')}
                  onPrepareDense={() => {
                    navigate('documents');
                  }}
                />
              </Suspense>
            ) : (
              <section className="workspace-empty panel">
                <Workflow size={42} />
                <h2>
                  {error
                    ? tr('Il workspace non è disponibile.', 'Workspace is unavailable.')
                    : tr('Caricamento del workspace…', 'Loading workspace…')}
                </h2>
                <p>{error ?? tr('Caricamento del Flowgraph…', 'Loading Flowgraph…')}</p>
              </section>
            )}
          </div>

          <Suspense fallback={<div className="studio-loading">{tr('Caricamento sezione…', 'Loading section…')}</div>}>
            {section === 'documents' && (
              <DocumentsIngestionPanel
                status={status}
                initialImportId={pendingImport}
                onClearInitialImport={() => setPendingImport(null)}
                onChanged={indexChanged}
                locked={locked}
                onBusy={setChunkingBusy}
                onOpenDocumentInPlayground={name => {
                  setDocumentName(name);
                  navigate('playground');
                  setShowSettings(true);
                  window.setTimeout(() => textarea.current?.focus(), 60);
                }}
                onGoToSettings={() => navigate('settings')}
                chunkingTarget={chunkingTarget}
                chunkDraft={chunkDraft}
                onChunkDraftChange={setChunkDraft}
                onAppliedNodeChunking={async result => {
                  if (!chunkingTarget) return;
                  const nextSource = await api<StudioIndex>(`/api/indexes/${result.index_id}`);
                  setIndexUpdate({
                    nodeId: chunkingTarget.nodeId,
                    indexId: result.index_id,
                    revision: Date.now(),
                  });
                  setChunkingTarget({ ...chunkingTarget, source: nextSource });
                  setChunkDraft(nextSource.chunk_config);
                }}
                onClearChunkingTarget={() => {
                  setChunkingTarget(null);
                  setChunkDraft(null);
                }}
                onReturnToFlowgraph={() => navigate('graphs')}
              />
            )}

            {section === 'knowledge' && (
              status && index ? (
                <GraphRagPanel
                  status={status}
                  locked={locked}
                  conversation={conversation}
                  indexVersions={indexVersions}
                  onSwitchIndex={switchActiveIndex}
                  lastRun={run}
                  onBusy={setGraphBusy}
                  onRun={acceptRun}
                  onOpenResult={() => {
                    navigate('playground');
                    setTab('answer');
                  }}
                  onOpenSource={openSource}
                  onUseGraph={() => {
                    setGraphRevision(previous => previous + 1);
                    navigate('graphs');
                  }}
                />
              ) : (
                <section className="panel workspace-empty-state" aria-label={tr('Conoscenza GraphRAG vuota', 'Empty GraphRAG knowledge')}>
                  <Network size={36} />
                  <h2>{tr('Nessun indice disponibile per GraphRAG', 'No index available for GraphRAG')}</h2>
                  <p>
                    {tr(
                      'Per costruire ed esplorare un grafo di conoscenza devi prima caricare e indicizzare almeno un documento nella sezione Documenti & Ingestion.',
                      'To build and explore a knowledge graph, first upload and index at least one document in Documents & Ingestion.',
                    )}
                  </p>
                  <div className="workspace-onboarding-actions">
                    <button
                      type="button"
                      className="primary-button"
                      onClick={() => navigate('documents')}
                    >
                      <Database size={15} />
                      {tr('Vai a Documenti & Ingestion', 'Go to Documents & Ingestion')}
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => navigate('settings')}
                    >
                      <Settings2 size={15} />
                      {tr('Apri Impostazioni', 'Open Settings')}
                    </button>
                  </div>
                </section>
              )
            )}

            {section === 'golden' && (
              <GoldenDatasetPanel
                index={index}
                locked={locked}
                onActivated={indexChanged}
                onSetup={() => navigate('documents')}
                onExperiments={() => {
                  navigate('graphs');
                  setExperimentRevision(value => value + 1);
                }}
              />
            )}

            {section === 'settings' && (
              <SetupPanel
                onChanged={indexChanged}
                locked={locked}
                onBusy={setChunkingBusy}
                advisorBetaEnabled={advisorBetaEnabled}
                onToggleAdvisorBeta={toggleAdvisorBeta}
                allowLocalExecution={status?.allow_local_execution}
              />
            )}

            {section === 'advisor' && advisorBetaEnabled && (
              <AdvisorPanel
                index={index}
                graph={advisorGraph}
                configured={status?.llm_configured ?? false}
                model={status?.model ?? ''}
                locked={locked}
                onSetup={() => navigate('settings')}
                onUse={(graph, name) => {
                  setIncomingGraph({ graph, name, revision: Date.now() });
                  navigate('graphs');
                }}
              />
            )}
          </Suspense>

          {section === 'playground' && (
            <>
              {!index && !run ? (
                <section className="panel workspace-empty-state" aria-label={tr('Playground vuoto', 'Empty playground')}>
                  <MessageSquare size={34} />
                  <h2>{tr('Prepara il corpus per eseguire domande', 'Prepare your corpus to ask questions')}</h2>
                  <p>
                    {tr(
                      'Carica i tuoi file PDF o Markdown in Documenti & Ingestion per creare il primo indice, poi torna qui per interrogare i documenti e confrontare i risultati.',
                      'Upload your PDF or Markdown files in Documents & Ingestion to build your first index, then return here to query documents and compare results.',
                    )}
                  </p>
                  <div className="workspace-onboarding-actions">
                    <button
                      type="button"
                      className="primary-button"
                      onClick={() => navigate('documents')}
                    >
                      <Database size={15} />
                      {tr('Vai a Documenti & Ingestion', 'Go to Documents & Ingestion')}
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => navigate('settings')}
                    >
                      <Settings2 size={15} />
                      {tr('Apri Impostazioni', 'Open Settings')}
                    </button>
                  </div>
                </section>
              ) : (
                <>
                  <form className="query-panel panel" onSubmit={submit}>
                    <div className="query-chunking">
                      <span>
                        <Layers3 size={14} />
                        <strong>{index?.name || (index ? `v.${index.id.slice(0, 8)}` : '—')}</strong> ·{' '}
                        {chunkingLabel(index?.chunk_config.strategy ?? 'tokens', locale)} ·{' '}
                        {index?.chunks ?? 0} {tr('chunk', 'chunks')}
                      </span>
                      <div className="setup-actions" style={{ margin: 0, gap: '8px' }}>
                        {indexVersions.length > 1 && index && (
                          <select
                            aria-label={tr('Cambia indice attivo', 'Switch active index')}
                            disabled={locked}
                            value={index.id}
                            onChange={e => void switchActiveIndex(e.target.value)}
                          >
                            {indexVersions.map(v => (
                              <option key={v.id} value={v.id}>
                                {v.name ? `${v.name} · ` : ''}{v.documents} {tr('doc', 'docs')} · {v.id.slice(0, 8)}
                              </option>
                            ))}
                          </select>
                        )}
                        <button
                          type="button"
                          disabled={locked}
                          onClick={() => {
                            setChunkingTarget(null);
                            setChunkDraft(null);
                            navigate('documents');
                          }}
                        >
                          {tr('Configura chunking in Documenti', 'Configure chunking in Documents')}
                        </button>
                      </div>
                    </div>
                    {run && (run.source_index_ids?.length ?? 0) > 1 ? (
                      <p className="run-version-note">
                        {tr(
                          `Questa esecuzione usa ${run.source_index_ids?.length} versioni di indice. Apri Flowgraph per vedere il chunking e la ricerca di ciascun ramo.`,
                          `This run uses ${run.source_index_ids?.length} index versions. Open Flowgraph to inspect chunking and retrieval per branch.`,
                        )}
                      </p>
                    ) : (
                      run &&
                      index &&
                      run.index_id &&
                      run.chunk_config &&
                      run.index_id !== index.id && (
                        <p className="run-version-note">
                          {tr(
                            `Questa esecuzione usa la versione ${run.index_id.slice(0, 8)} (${chunkingLabel(run.chunk_config.strategy, 'it')}). La prossima domanda userà l’indice attivo.`,
                            `This run uses version ${run.index_id.slice(0, 8)} (${chunkingLabel(run.chunk_config.strategy, 'en')}). The next question will use the active index.`,
                          )}
                        </p>
                      )
                    )}
                    {run?.graph?.nodes.some(n =>
                      [
                        'multi_query',
                        'hyde',
                        'mmr',
                        'rerank',
                        'graph_retrieve',
                        'graph_agent',
                        'rewrite',
                      ].includes(n.type),
                    ) && (
                      <p className="graph-result-note">
                        {tr('Questo risultato usa una pipeline Flowgraph.', 'This result uses a Flowgraph pipeline.')}{' '}
                        <button type="button" onClick={() => navigate('graphs')}>
                          {tr('Apri Flowgraph per ripetere il percorso', 'Open Flowgraph to inspect or rerun')}
                        </button>
                        .
                      </p>
                    )}
                    <div className="rewrite-toggle">
                      <label className="studio-checkbox">
                        <input
                          type="checkbox"
                          aria-label={tr('Rewrite conversazionale Playground', 'Playground conversational rewrite')}
                          disabled={locked}
                          checked={useRewrite}
                          onChange={e => setUseRewrite(e.target.checked)}
                        />
                        {tr('Rewrite con memoria', 'Rewrite with memory')}
                      </label>
                      <small>
                        {conversation
                          ? conversation.title
                          : tr('Attivo quando selezioni una chat nella barra in alto', 'Enabled when a chat is selected in the top bar')}
                      </small>
                    </div>
                    <div className="query-top">
                      <label htmlFor="question">
                        <MessageSquare size={16} />
                        {tr('La tua domanda', 'Your question')}
                      </label>
                      <label className="examples-select">
                        <Sparkles size={13} />
                        <select
                          aria-label={tr('Domande di esempio', 'Sample questions')}
                          value={exampleId}
                          disabled={locked}
                          onChange={e => chooseExample(e.target.value)}
                        >
                          <option value="">{tr('Prova una domanda annotata', 'Try a sample question')}</option>
                          {examples.map(e => (
                            <option key={e.id} value={e.id}>
                              {e.id} · {e.question}
                            </option>
                          ))}
                        </select>
                        <ChevronDown size={13} />
                      </label>
                    </div>
                    <div
                      className="search-type-picker"
                      role="radiogroup"
                      aria-label={tr('Tipo di ricerca', 'Search mode')}
                    >
                      {(['bm25', 'dense', 'hybrid'] as SearchMode[]).map(mode => (
                        <button
                          key={mode}
                          type="button"
                          role="radio"
                          aria-checked={searchMode === mode}
                          disabled={locked}
                          className={searchMode === mode ? 'selected' : ''}
                          onClick={() => setSearchMode(mode)}
                        >
                          {mode === 'bm25' ? (
                            <Search size={16} />
                          ) : mode === 'dense' ? (
                            <Sparkles size={16} />
                          ) : (
                            <Layers3 size={16} />
                          )}
                          <span>
                            <strong>
                              {mode === 'bm25'
                                ? tr('Lessicale BM25', 'Lexical BM25')
                                : mode === 'dense'
                                  ? tr('Semantica densa', 'Dense semantic')
                                  : tr('Ibrida RRF', 'Hybrid RRF')}
                            </strong>
                            <small>
                              {mode === 'bm25'
                                ? tr('Corrispondenza tra parole', 'Exact term matching')
                                : mode === 'dense'
                                  ? tr('Significato · embedding', 'Meaning · embeddings')
                                  : tr('BM25 + semantica', 'BM25 + semantic')}
                            </small>
                          </span>
                          <span className="radio-indicator" />
                        </button>
                      ))}
                    </div>
                    {searchMode !== 'bm25' && (
                      <div className={`semantic-notice ${status?.semantic?.ready ? 'ready' : ''}`}>
                        <div>
                          {status?.semantic?.ready ? <Check size={15} /> : <Database size={15} />}
                          <span>
                            <strong>
                              {status?.semantic?.ready
                                ? tr('Indice semantico pronto', 'Semantic index ready')
                                : indexing
                                  ? `${tr('Preparazione degli embedding…', 'Preparing embeddings…')} ${formatJobProgress(semanticJob, locale)}`
                                  : tr('Prepara l’indice semantico', 'Prepare semantic index')}
                            </strong>
                            <small>
                              {status?.semantic?.ready
                                ? `${status.semantic.model} · ${status.semantic.dimensions} ${tr('dimensioni', 'dims')} · ${status.semantic.provider ?? tr('Provider AI', 'AI Provider')}`
                                : `${status?.semantic?.cached_chunks ?? 0}/${index?.chunks ?? 0} ${tr('chunk in cache · fino a', 'cached chunks · up to')} ${status?.semantic?.calls ?? '—'} ${tr('chiamate · stima', 'calls · est.')} ${money(status?.semantic?.cost_upper_bound_estimate_usd)} USD`}
                            </small>
                          </span>
                        </div>
                        {!status?.semantic?.ready &&
                          (semanticJob?.status === 'running' ? (
                            <button
                              type="button"
                              className="secondary-button"
                              onClick={() =>
                                cancelJob(semanticJob.job_id).catch(e => setError(errorText(e)))
                              }
                            >
                              <Square size={13} />
                              {tr('Annulla', 'Cancel')}
                            </button>
                          ) : (
                            <button
                              className="secondary-button"
                              type="button"
                              disabled={
                                locked ||
                                !(status?.semantic?.embedding_configured ?? status?.llm_configured) ||
                                !status?.semantic?.within_budget
                              }
                              onClick={prepareSemantic}
                            >
                              {indexing ? (
                                <LoaderCircle className="spin" size={14} />
                              ) : (
                                <Zap size={14} />
                              )}{' '}
                              {indexing ? tr('Indicizzazione…', 'Indexing…') : tr('Prepara embedding', 'Prepare embeddings')}
                            </button>
                          ))}
                      </div>
                    )}
                    <textarea
                      id="question"
                      ref={textarea}
                      placeholder={tr('Fai una domanda sui tuoi documenti…', 'Ask a question about your documents…')}
                      value={question}
                      disabled={locked}
                      onChange={e => {
                        setQuestion(e.target.value);
                        setExampleId('');
                      }}
                      onKeyDown={e => {
                        if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                          e.preventDefault();
                          submit();
                        }
                      }}
                      maxLength={4000}
                    />
                    <p className="query-help">
                      {searchMode === 'bm25'
                        ? tr(
                            'La ricerca lessicale confronta le parole della domanda con quelle presenti nei documenti.',
                            'Lexical search matches question keywords against your indexed documents.',
                          )
                        : tr(
                            'Ricerca semantica tramite vettori configurati nel Provider AI.',
                            'Semantic vector search via your configured AI Provider embeddings.',
                          )}
                    </p>
                    {showSettings && (
                      <div className="settings-row">
                        <label>
                          Top-k
                          <input
                            aria-label="Top-k"
                            type="number"
                            min="1"
                            max="20"
                            value={topK}
                            onChange={e => setTopK(Number(e.target.value))}
                            disabled={locked}
                          />
                        </label>
                        <label>
                          {tr('Budget contesto', 'Context budget')}
                          <input
                            aria-label={tr('Budget contesto', 'Context budget')}
                            type="number"
                            min="128"
                            max="8000"
                            step="1"
                            value={contextTokens}
                            onChange={e => setContextTokens(Number(e.target.value))}
                            disabled={locked}
                          />
                        </label>
                        <label className="document-filter">
                          {tr('Documenti', 'Documents')}
                          <select
                            aria-label={tr('Filtro documento', 'Document filter')}
                            value={documentName}
                            onChange={e => setDocumentName(e.target.value)}
                            disabled={locked}
                          >
                            <option value="">{tr('Tutto il corpus', 'All documents')}</option>
                            {index?.names.map(name => (
                              <option value={name} key={name}>
                                {shortName(name)}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label>
                          {tr('Candidati per ricerca', 'Search candidates')}
                          <input
                            aria-label={tr('Candidati per ricerca', 'Search candidates')}
                            type="number"
                            min={topK}
                            max="100"
                            value={candidateK}
                            onChange={e => setCandidateK(Number(e.target.value))}
                            disabled={locked}
                          />
                        </label>
                        {searchMode === 'hybrid' && (
                          <label>
                            {tr('Costante RRF', 'RRF constant')}
                            <input
                              aria-label={tr('Costante RRF', 'RRF constant')}
                              type="number"
                              min="1"
                              max="1000"
                              value={rrfK}
                              onChange={e => setRrfK(Number(e.target.value))}
                              disabled={locked}
                            />
                          </label>
                        )}
                        <label>
                          {tr('Score minimo', 'Min score')}
                          <input
                            aria-label={tr('Score minimo retrieval', 'Minimum retrieval score')}
                            type="number"
                            min="-1"
                            step="0.01"
                            value={minScore ?? ''}
                            placeholder={tr('Nessuna soglia', 'No threshold')}
                            onChange={e =>
                              setMinScore(e.target.value === '' ? null : Number(e.target.value))
                            }
                            disabled={locked}
                          />
                        </label>
                        <label>
                          {tr('Chunk per documento', 'Chunks per document')}
                          <input
                            aria-label={tr('Massimo chunk per documento retrieval', 'Max chunks per document')}
                            type="number"
                            min="1"
                            max="100"
                            value={maxPerDocument ?? ''}
                            placeholder={tr('Nessun limite', 'No limit')}
                            onChange={e =>
                              setMaxPerDocument(
                                e.target.value === '' ? null : Number(e.target.value),
                              )
                            }
                            disabled={locked}
                          />
                        </label>
                        <label className="section-filter">
                          {tr('La sezione contiene', 'Section contains')}
                          <input
                            aria-label={tr('Filtro sezione retrieval', 'Retrieval section filter')}
                            value={sectionContains}
                            maxLength={200}
                            placeholder={tr('Nessun filtro', 'No filter')}
                            onChange={e => setSectionContains(e.target.value)}
                            disabled={locked}
                          />
                        </label>
                        <small className="retrieval-threshold-note">
                          {tr(
                            'La soglia usa lo score grezzo del metodo scelto: BM25, coseno o RRF.',
                            'Threshold filters on raw scores from the chosen method: BM25, cosine, or RRF.',
                          )}
                        </small>
                      </div>
                    )}
                    <div className="query-footer">
                      <div className="query-options">
                        <button
                          className={`settings-toggle ${showSettings ? 'is-active' : ''}`}
                          type="button"
                          aria-expanded={showSettings}
                          onClick={() => setShowSettings(!showSettings)}
                        >
                          <Settings2 size={15} />
                          {tr('Parametri', 'Parameters')}<span>{topK} {tr('chunk', 'chunks')}</span>
                        </button>
                        <div className="mode-switch" aria-label={tr('Modalità di esecuzione', 'Execution mode')}>
                          <button
                            type="button"
                            className={generate ? 'selected' : ''}
                            disabled={locked}
                            onClick={() => setGenerate(true)}
                          >
                            {tr('RAG completo', 'Full RAG')}
                          </button>
                          <button
                            type="button"
                            className={!generate ? 'selected' : ''}
                            disabled={locked}
                            onClick={() => setGenerate(false)}
                          >
                            {tr('Solo retrieval', 'Retrieval only')}
                          </button>
                        </div>
                      </div>
                      <button
                        className="primary-button"
                        type="submit"
                        disabled={
                          !question.trim() ||
                          locked ||
                          !index ||
                          (searchMode !== 'bm25' && !status?.semantic?.ready)
                        }
                      >
                        {busy ? (
                          <LoaderCircle className="spin" size={16} />
                        ) : (
                          <ArrowRight size={16} />
                        )}
                        <span>{busy ? tr('Esecuzione in corso…', 'Running…') : tr('Esegui domanda', 'Run query')}</span>
                        <kbd>Ctrl ↵</kbd>
                      </button>
                    </div>
                    {status && !status.llm_configured && (
                      <p className="configuration-note">
                        {status.configuration_error} · {tr('Puoi usare la modalità Solo retrieval.', 'You can use Retrieval-only mode.')}
                      </p>
                    )}
                  </form>

                  <div className="overview-metrics">
                    <Metric
                      icon={<Clock3 size={16} />}
                      label={tr('Tempo totale', 'Total latency')}
                      value={time(m?.total_ms)}
                      note={m ? `Retrieval ${time(m.retrieval_ms)}` : tr('Dalla domanda al risultato', 'End-to-end duration')}
                    />
                    <Metric
                      icon={<Layers3 size={16} />}
                      label={tr('Chunk recuperati', 'Retrieved chunks')}
                      value={m ? `${m.retrieved_chunks}` : '—'}
                      note={
                        m
                          ? `${m.context_chunks} ${tr('nel contesto', 'in context')} · ${m.retrieved_documents} ${tr('documenti', 'documents')}`
                          : tr(`Top-k impostato a ${topK}`, `Top-k set to ${topK}`)
                      }
                    />
                    <Metric
                      icon={<Zap size={16} />}
                      label={tr('Token risposta finale', 'Final answer tokens')}
                      value={number(m?.total_tokens)}
                      note={
                        m
                          ? `${number(m.prompt_tokens)} input / ${number(m.completion_tokens)} output`
                          : tr('Consumo riportato dal Provider AI', 'Usage reported by AI Provider')
                      }
                    />
                    <Metric
                      icon={<Activity size={16} />}
                      label={tr('Costo query', 'Query cost')}
                      value={
                        money(m?.query_cost_usd ?? m?.cost_usd) +
                        ((m?.query_cost_usd ?? m?.cost_usd) != null
                          ? formatLocalCostSuffix(m?.cost_source, locale)
                          : '')
                      }
                      note={
                        m?.cost_source === 'local'
                          ? tr('Locale ($0.00)', 'Local ($0.00)')
                          : (m?.query_cost_usd ?? m?.cost_usd) != null
                            ? tr('USD · riportato dal Provider AI', 'USD · reported by AI Provider')
                            : tr('Generazione + embedding domanda', 'Generation + query embedding')
                      }
                    />
                  </div>

                  <div className="results-grid">
                    <section className="response-panel panel">
                      <div className="tabs" role="tablist" aria-label={tr('Risultato', 'Result')}>
                        {[
                          ['answer', tr('Risposta', 'Answer')],
                          ['metrics', tr('Metriche', 'Metrics')],
                          ['trace', tr('Trace', 'Trace')],
                        ].map(([key, title]) => (
                          <button
                            key={key}
                            type="button"
                            role="tab"
                            aria-selected={tab === key}
                            onClick={() => setTab(key)}
                            className={tab === key ? 'selected' : ''}
                          >
                            {key === 'answer' ? (
                              <MessageSquare size={15} />
                            ) : key === 'metrics' ? (
                              <Activity size={15} />
                            ) : (
                              <Terminal size={15} />
                            )}{' '}
                            {title}
                          </button>
                        ))}
                        {run && (
                          <a
                            className="export-button"
                            href={`/api/runs/${run.run_id}/export`}
                            title={tr('Scarica run JSON', 'Download run JSON')}
                            aria-label={tr('Scarica run JSON', 'Download run JSON')}
                          >
                            <ArrowDownToLine size={16} />
                          </a>
                        )}
                      </div>
                      {!run ? (
                        <div className="empty-result">
                          <div className={`empty-symbol ${busy ? 'working' : ''}`}>
                            {busy ? (
                              <LoaderCircle size={29} className="spin" />
                            ) : (
                              <MessageSquare size={28} />
                            )}
                          </div>
                          <h2>
                            {busy
                              ? tr('La ricerca è in corso', 'Searching…')
                              : tr('Ogni risposta parte da una fonte.', 'Every answer starts from a source.')}
                          </h2>
                          <p>
                            {busy
                              ? tr(
                                  'Recuperiamo i passaggi utili e costruiamo una risposta dai documenti.',
                                  'Retrieving relevant passages and composing an answer from your documents.',
                                )
                              : tr(
                                  'Inserisci una domanda per vedere la risposta, le citazioni e ciò che accade nella pipeline.',
                                  'Ask a question to view the grounded answer, citations, and pipeline trace.',
                                )}
                          </p>
                          {!busy && examples.length > 0 && (
                            <button
                              type="button"
                              className="text-button"
                              onClick={() =>
                                chooseExample(
                                  examples.find(e => e.id === 'dev-07')?.id ??
                                    examples[0]?.id ??
                                    '',
                                )
                              }
                            >
                              {tr('Prova un esempio', 'Try an example')} <ArrowRight size={14} />
                            </button>
                          )}
                        </div>
                      ) : tab === 'answer' ? (
                        <div className="answer-content">
                          <div className="answer-status">
                            <span
                              className={`tag ${run.status === 'completed' ? 'green' : run.status === 'retrieval_only' ? '' : 'orange'}`}
                            >
                              {run.status === 'completed' ? (
                                <Check size={12} />
                              ) : (
                                <Activity size={12} />
                              )}{' '}
                              {run.status === 'completed'
                                ? run.answer?.abstained
                                  ? tr('Astensione', 'Abstained')
                                  : tr('Risposta completata', 'Answer completed')
                                : run.status === 'retrieval_only'
                                  ? tr('Solo retrieval', 'Retrieval only')
                                  : tr('Generazione non completata', 'Generation incomplete')}
                            </span>
                            <span className="tiny-label">{run.run_id.slice(0, 8)}</span>
                          </div>
                          <RewriteResult value={run.rewrite} />
                          <GraphAgentResult decision={run.agent_decision} />
                          <div className="answer-text">
                            {run.answer?.text ??
                              (run.status === 'retrieval_only'
                                ? tr(
                                    'Le fonti sono pronte. Esplora i chunk recuperati nel pannello a destra oppure esegui la domanda in modalità RAG completo.',
                                    'Sources are ready. Inspect retrieved chunks on the right or run in Full RAG mode.',
                                  )
                                : run.error ?? tr('Nessuna risposta disponibile.', 'No answer available.'))}
                          </div>
                          {!!run.answer?.citations.length && (
                            <div className="answer-sources">
                              <h3>
                                <BookOpen size={14} />
                                {tr('Fonti citate', 'Cited sources')}
                              </h3>
                              {run.answer.citations.map(c => (
                                <button
                                  type="button"
                                  key={c.label}
                                  disabled={loadingSource}
                                  onClick={() =>
                                    openSource(`/api/runs/${run.run_id}/source/${c.label}`)
                                  }
                                >
                                  <span>{c.label}</span>
                                  <div>
                                    {shortName(c.name)}
                                    <small>
                                      {c.page
                                        ? `${tr('Pagina', 'Page')} ${c.page}`
                                        : tr('Apri il passaggio nel documento', 'Open passage in document')}
                                    </small>
                                  </div>
                                  <ArrowUpRight size={15} />
                                </button>
                              ))}
                            </div>
                          )}
                          <div className="answer-provenance">
                            <ShieldCheck size={14} />
                            <span>
                              {run.model ?? status?.model}{' '}
                              {run.upstream_provider ? `· ${run.upstream_provider}` : ''}
                              <small>
                                {tr(
                                  'Le citazioni verificano i riferimenti; il supporto delle affermazioni richiede una valutazione.',
                                  'Citations verify character spans; claim support should be reviewed with metrics.',
                                )}
                              </small>
                            </span>
                          </div>
                        </div>
                      ) : tab === 'metrics' ? (
                        <div className="metrics-content">
                          <div className="metric-section-heading">
                            <div>
                              <h2>{tr('Qualità del retrieval', 'Retrieval quality')}</h2>
                              <p>
                                {m?.quality.available
                                  ? tr('Misurata sulle evidenze annotate della domanda.', 'Measured against annotated evidence spans.')
                                  : tr('Seleziona una domanda annotata per misurare il recupero.', 'Select an annotated question to measure retrieval.')}
                              </p>
                            </div>
                            <span className="tag">Ground truth</span>
                          </div>
                          <div className="quality-grid">
                            <Score
                              label="Evidence Recall@5"
                              value={percent(m?.quality.evidence_recall_at_5)}
                              help={tr('Evidenze coperte almeno all’80% dall’unione dei primi 5 chunk.', 'Evidence spans covered ≥80% by top 5 chunks.')}
                            />
                            <Score
                              label={`Precision@${m?.quality.k ?? topK}`}
                              value={percent(m?.quality.precision_at_k)}
                              help={tr('Chunk che intersecano un’evidenza annotata divisi per k; risultati mancanti contano come non rilevanti.', 'Chunks overlapping annotated evidence divided by k.')}
                            />
                            <Score
                              label={`MRR@${m?.quality.k ?? topK}`}
                              value={number(m?.quality.mrr_at_k, 3)}
                              help={tr('Reciproco della posizione del primo chunk che interseca un’evidenza.', 'Reciprocal rank of the first relevant chunk.')}
                            />
                            <Score
                              label={`nDCG@${m?.quality.k ?? topK}`}
                              value={number(m?.quality.ndcg_at_k, 3)}
                              help={tr('Qualità del ranking con rilevanza binaria e sconto logaritmico.', 'Ranking quality with binary relevance and log discount.')}
                            />
                          </div>
                          <div className="inline-metric">
                            <span>{tr('Insieme completo di evidenze', 'Full evidence coverage')}</span>
                            <strong>
                              {m?.quality.complete_evidence == null
                                ? tr('Non misurato', 'Not measured')
                                : m.quality.complete_evidence
                                  ? tr('Recuperato', 'Covered')
                                  : tr('Incompleto', 'Incomplete')}
                            </strong>
                          </div>
                          <div
                            className="inline-metric"
                            title={tr(
                              'Copertura delle evidenze annotate nel contesto effettivo, dopo espansione e budget.',
                              'Annotated evidence coverage inside the actual model context after budget limits.',
                            )}
                          >
                            <span>{tr('Evidenze nel contesto del modello', 'Evidence in model context')}</span>
                            <strong>{percent(m?.context_evidence_recall)}</strong>
                          </div>
                          <div className="inline-metric">
                            <span>{tr('Validità dei riferimenti citati', 'Citation span validity')}</span>
                            <strong>{percent(m?.citation_validity)}</strong>
                          </div>
                          <div className="metric-section-heading judge-heading">
                            <div>
                              <h2>{tr('Qualità della risposta', 'Answer quality')}</h2>
                              <p>{tr('Valutazione del modello su rubrica 0 / 0,5 / 1. Da verificare.', 'LLM rubric evaluation (0 / 0.5 / 1). Verify outputs.')}</p>
                            </div>
                            <span className="tag purple">{tr('Stima LLM', 'LLM Judge')}</span>
                          </div>
                          {run.judgment ? (
                            <>
                              {run.judgment.status === 'completed' && run.judgment.grades ? (
                                <div className="judge-scores">
                                  {[
                                    ['faithfulness', 'Faithfulness'],
                                    ['answer_relevance', tr('Pertinenza', 'Relevance')],
                                    ['answer_correctness', tr('Correttezza', 'Correctness')],
                                  ].map(([key, title]) => {
                                    const grade =
                                      run.judgment!.grades![
                                        key as keyof NonNullable<Judgment['grades']>
                                      ];
                                    return (
                                      <div key={key}>
                                        <div>
                                          <strong>{title}</strong>
                                          <span>
                                            {grade.score == null
                                              ? tr('Non valutabile', 'N/A')
                                              : number(grade.score, 1)}
                                          </span>
                                        </div>
                                        <p>{grade.explanation}</p>
                                      </div>
                                    );
                                  })}
                                </div>
                              ) : (
                                <p className="inline-error">{run.judgment.error}</p>
                              )}
                              <p className="judge-footnote">
                                {tr('Valutazione salvata', 'Evaluation saved')} · {time(run.judgment.duration_ms)} ·{' '}
                                {money(run.judgment.cost)} USD · {run.judgment.model}
                              </p>
                            </>
                          ) : (
                            <div className="judge-invitation">
                              <p>
                                {tr(
                                  'Controlla supporto nelle fonti e pertinenza. La correttezza richiede una risposta di riferimento.',
                                  'Checks source faithfulness and relevance. Correctness requires a reference answer.',
                                )}
                              </p>
                              <button
                                type="button"
                                className="secondary-button"
                                disabled={run.status !== 'completed' || locked}
                                onClick={judge}
                              >
                                {judging ? (
                                  <LoaderCircle size={15} className="spin" />
                                ) : (
                                  <Sparkles size={15} />
                                )}{' '}
                                {judging ? tr('Valutazione in corso…', 'Evaluating…') : tr('Valuta qualità · 1 chiamata', 'Evaluate quality · 1 call')}
                              </button>
                              <small>
                                {tr(
                                  'Chiamata Provider AI aggiuntiva, contabilizzata separatamente.',
                                  'Additional AI Provider call, tracked separately.',
                                )}
                              </small>
                            </div>
                          )}
                          {run.benchmark && (
                            <details className="reference-answer">
                              <summary>
                                {tr('Risposta di riferimento', 'Reference answer')} <ChevronDown size={14} />
                              </summary>
                              <p>{run.benchmark.expected_answer}</p>
                              <small>{tr('Annotazione di sviluppo · revisione umana da completare', 'Dev annotation · human review pending')}</small>
                            </details>
                          )}
                          {run.retrieval?.embedding_config && (
                            <div className="embedding-details">
                              <span>
                                {tr('Embedding domanda', 'Query embedding')} · {run.retrieval?.embedding_config?.model}
                              </span>
                              <span>
                                {m?.embedding_cache_hit
                                  ? tr('Da cache · nessuna chiamata', 'Cache hit · 0 calls')
                                  : `${number(m?.embedding_tokens)} token · ${time(m?.embedding_ms)} · ${money(m?.embedding_cost_usd)} USD`}
                              </span>
                            </div>
                          )}
                          {run.pipeline && (
                            <div className="pipeline-cost-details">
                              {run.pipeline.requests_attempted} {tr('richieste API complessive', 'total API requests')} ·{' '}
                              {number(m?.api_total_tokens)} {tr('token API', 'API tokens')} ·{' '}
                              {money(m?.retrieval_enhancement_cost_usd)} USD.
                            </div>
                          )}
                          <div className="runtime-grid">
                            <Score
                              label={tr('Generazione', 'Generation')}
                              value={time(m?.generation_ms)}
                              help={tr('Durata del nodo generativo, comprensiva della richiesta API.', 'Generation node duration including API latency.')}
                            />
                            <Score
                              label={tr('Contesto', 'Context')}
                              value={`${number(m?.context_tokens_e5)} token`}
                              help={tr('Conteggio con tokenizer E5, distinto dai token fatturati dal generatore.', 'Token count using E5 tokenizer.')}
                            />
                          </div>
                        </div>
                      ) : (
                        <div className="trace-content">
                          <div className="metric-section-heading">
                            <div>
                              <h2>{tr('Una domanda, ogni passaggio', 'One question, every step')}</h2>
                              <p>{tr('Eventi del motore eseguiti per questa run.', 'Engine trace events for this run.')}</p>
                            </div>
                          </div>
                          {run.trace.map(event => (
                            <div className="trace-row" key={event.sequence}>
                              <span
                                className={`trace-icon ${event.status === 'failed' ? 'failed' : ''}`}
                              >
                                <FlowIcon
                                  state={event.diagnostics?.skipped ? 'skipped' : event.status}
                                />
                              </span>
                              <div>
                                <strong>
                                  {event.node_revision?.name ?? ({
                                    query: tr('Domanda', 'Query'),
                                    index_ref: tr('Indice', 'Index'),
                                    rewrite: tr('Riscrittura e memoria', 'Rewrite & memory'),
                                    graph_agent: tr('Decisione Agent Graph', 'Agent Graph decision'),
                                    graph_retrieve: tr('Ricerca e traversata GraphRAG', 'GraphRAG search & traversal'),
                                    retrieve:
                                      runMode === 'bm25'
                                        ? tr('Recupero BM25', 'BM25 retrieval')
                                        : runMode === 'dense'
                                          ? tr('Ricerca semantica', 'Semantic search')
                                          : tr('Fusione RRF', 'RRF fusion'),
                                    multi_query: tr('Varianti della domanda', 'Query variants'),
                                    hyde: tr('Passaggi ipotetici HyDE', 'HyDE hypothetical passages'),
                                    mmr: tr('Diversificazione MMR', 'MMR diversification'),
                                    rerank: tr('Reranking Provider AI', 'AI Provider Reranking'),
                                    context: tr('Composizione del contesto', 'Context composition'),
                                    generate: tr('Generazione', 'Generation'),
                                  } as Record<string, string>)[event.node_type] ??
                                    event.node_type}
                                </strong>
                                <small>
                                  {event.node_revision?.revision_id && `${event.node_revision.revision_id.slice(0, 10)} · `}
                                  {event.error ??
                                    (typeof event.diagnostics?.reason === 'string'
                                      ? event.diagnostics.reason
                                      : getStateLabel(
                                          event.diagnostics?.skipped ? 'skipped' : event.status,
                                          locale,
                                        ))}
                                  {event.node_type === 'repeat' && repeatExitSummary(event.diagnostics, locale) && ` · ${repeatExitSummary(event.diagnostics, locale)}`}
                                </small>
                              </div>
                              <span>{time(event.duration_ms)}</span>
                            </div>
                          ))}
                          <a
                            className="text-button trace-export"
                            href={`/api/runs/${run.run_id}/export`}
                          >
                            {tr('Scarica la trace completa', 'Download full trace')} <ArrowDownToLine size={14} />
                          </a>
                        </div>
                      )}
                    </section>

                    <section className="chunks-panel panel">
                      <div className="panel-title">
                        <div>
                          <Layers3 size={16} />
                          <h2>{tr('Chunk recuperati', 'Retrieved chunks')}</h2>
                          <span className="count-pill">{run?.retrieved.length ?? 0}</span>
                        </div>
                        <span className="tiny-label" title={scoreHelp}>
                          {scoreType === 'evidence_merge'
                            ? tr('RISULTATI UNITI', 'MERGED RESULTS')
                            : scoreType === 'graph_rrf'
                              ? tr('RRF GRAFO ↓', 'GRAPH RRF ↓')
                              : scoreType === 'graph'
                                ? tr('GRAFO ↓', 'GRAPH ↓')
                                : scoreType === 'mmr'
                                  ? tr('MMR · SELEZIONE', 'MMR · SELECTION')
                                  : scoreType === 'rerank'
                                    ? 'RERANK ↓'
                                    : scoreType === 'query_rrf'
                                      ? 'RRF QUERY ↓'
                                      : runMode === 'bm25'
                                        ? 'BM25 ↓'
                                        : runMode === 'dense'
                                          ? tr('COSENO ↓', 'COSINE ↓')
                                          : 'RRF ↓'}
                        </span>
                      </div>
                      {!run?.retrieved.length ? (
                        <div className="empty-chunks">
                          <Search size={28} />
                          <h3>
                            {run
                              ? tr('Nessun passaggio trovato', 'No passages found')
                              : tr('Le evidenze, in primo piano.', 'Evidence front and center.')}
                          </h3>
                          <p>
                            {run
                              ? tr('Prova termini presenti nei documenti o amplia il filtro.', 'Try different terms or broaden your filters.')
                              : tr('Qui vedrai i passaggi recuperati, il punteggio e le fonti originali.', 'Retrieved passages, scores, and original sources appear here.')}
                          </p>
                          <div className="ghost-chunk">
                            <span />
                            <span />
                            <span />
                          </div>
                        </div>
                      ) : (
                        <div className="chunk-list">
                          {run.retrieved.map((hit, rank) => {
                            const contains = (c: Citation) =>
                              c.source.document_id === hit.chunk.source.document_id &&
                              c.source.start <= hit.chunk.source.start &&
                              c.source.end >= hit.chunk.source.end;
                            const c = run.context_citations.find(contains);
                            const cited = run.answer?.citations.some(contains);
                            const isExpanded = expanded === hit.chunk.id;
                            return (
                              <article
                                key={hit.chunk.id}
                                className={`chunk-card ${isExpanded ? 'expanded' : ''}`}
                              >
                                <div className="chunk-top">
                                  <span className="chunk-rank">
                                    {String(rank + 1).padStart(2, '0')}
                                  </span>
                                  <span className={`tag ${cited ? 'green' : ''}`}>
                                    {cited
                                      ? tr('Citato', 'Cited')
                                      : c
                                        ? tr('Nel contesto', 'In context')
                                        : tr('Fuori contesto', 'Out of context')}
                                  </span>
                                  <span className="bm25-score" title={scoreHelp}>
                                    {hit.score.toFixed(runMode === 'hybrid' ? 6 : 3)}{' '}
                                    <small>score</small>
                                  </span>
                                </div>
                                <h3>
                                  <FileText size={14} />
                                  {shortName(hit.chunk.metadata.name ?? '')}
                                </h3>
                                <p className="chunk-section">
                                  {hit.chunk.page ? `${tr('Pagina', 'Page')} ${hit.chunk.page} · ` : ''}
                                  {hit.chunk.section ?? tr('Testo del documento', 'Document text')}
                                </p>
                                {runMode === 'hybrid' && (
                                  <p className="chunk-components">
                                    BM25 #{hit.components?.bm25_rank ?? '—'} · {tr('coseno', 'cosine')} #
                                    {hit.components?.cosine_rank ?? '—'}{' '}
                                    {hit.components?.cosine != null
                                      ? `(${hit.components.cosine.toFixed(3)})`
                                      : ''}
                                  </p>
                                )}
                                <pre className={isExpanded ? '' : 'clamped'}>{hit.chunk.text}</pre>
                                <div className="chunk-expanded-note">
                                  {hit.chunk.context_source && (
                                    <>
                                      {hit.chunk.context_kind === 'parent'
                                        ? tr('Ricerca sul child · contesto parent', 'Child search · parent context')
                                        : tr('Ricerca sulla frase · contesto con frasi vicine', 'Sentence search · neighboring sentence context')}
                                      {c && (
                                        <>
                                          {' '}
                                          ·{' '}
                                          <button
                                            type="button"
                                            disabled={loadingSource}
                                            onClick={() =>
                                              openSource(`/api/runs/${run.run_id}/source/${c.label}`)
                                            }
                                          >
                                            {tr('Apri contesto', 'Open context')} {c.label}
                                          </button>
                                        </>
                                      )}
                                      {run.context_expansions?.some(
                                        e => e.chunk_id === hit.chunk.id && e.fallback_to_child,
                                      )
                                        ? tr(' · budget: usato solo il passaggio', ' · budget: passage only used')
                                        : ''}
                                    </>
                                  )}
                                </div>
                                <div className="chunk-footer">
                                  <span>
                                    {hit.chunk.metadata.element_type
                                      ? `${hit.chunk.metadata.element_type} · `
                                      : ''}
                                    {hit.chunk.metadata.evidence_type?.startsWith('model_')
                                      ? tr('Derivato AI · ', 'AI-derived · ')
                                      : ''}
                                    {hit.chunk.token_count} token · {c?.label ?? `R${rank + 1}`}
                                  </span>
                                  <div>
                                    <button
                                      type="button"
                                      onClick={() =>
                                        setExpanded(isExpanded ? null : hit.chunk.id)
                                      }
                                      aria-label={`${isExpanded ? tr('Riduci', 'Collapse') : tr('Espandi', 'Expand')} chunk ${rank + 1}`}
                                    >
                                      {isExpanded ? tr('Riduci', 'Collapse') : tr('Espandi', 'Expand')}
                                      <ChevronDown size={12} />
                                    </button>
                                    <button
                                      type="button"
                                      disabled={loadingSource}
                                      aria-label={tr(`Apri fonte chunk ${rank + 1}`, `Open chunk ${rank + 1} source`)}
                                      title={tr('Apri fonte originale', 'Open original source')}
                                      onClick={() =>
                                        openSource(
                                          `/api/runs/${run.run_id}/chunks/${hit.chunk.id}/source`,
                                        )
                                      }
                                    >
                                      <ArrowUpRight size={15} />
                                    </button>
                                  </div>
                                </div>
                              </article>
                            );
                          })}
                        </div>
                      )}
                    </section>
                  </div>
                </>
              )}

              <Suspense fallback={<div className="studio-loading">{tr('Caricamento storico run…', 'Loading run history…')}</div>}>
                <RunHistoryCompare
                  recent={recent}
                  currentRun={run}
                  locked={locked}
                  deletingRunId={deletingRunId}
                  confirmDeleteRunId={confirmDeleteRunId}
                  onSetConfirmDeleteRunId={setConfirmDeleteRunId}
                  onOpenRun={openHistory}
                  onDeleteRun={deleteRun}
                  onOpenSource={openSource}
                />
              </Suspense>

              <footer className="page-footer">
                <span>
                  <ShieldCheck size={13} />
                  {tr('Fonti versionate · esecuzioni tracciate', 'Versioned sources · traced runs')}
                </span>
                <span>
                  {index
                    ? `${index.documents} ${tr('documenti', 'documents')} / ${index.chunks} ${tr('chunk', 'chunks')}`
                    : tr('Corpus non indicizzato', 'Corpus not indexed')}
                  <span className="footer-dot" />
                  {getSearchLabel(run ? runMode : searchMode, locale)}
                </span>
              </footer>
            </>
          )}
        </main>
      </div>

      <dialog
        ref={modalRef}
        className="source-dialog"
        onCancel={() => setSource(null)}
        onClick={e => {
          if (e.target === modalRef.current) setSource(null);
        }}
      >
        <div className="source-dialog-header">
          <div>
            <span className="eyebrow">{tr('FONTE E PROVENIENZA', 'SOURCE & PROVENANCE')}</span>
            <h2>{source ? shortName(source.name) : ''}</h2>
          </div>
          <button type="button" aria-label={tr('Chiudi fonte', 'Close source')} onClick={() => setSource(null)}>
            <X size={20} />
          </button>
        </div>
        {source && (
          <>
            <div className="source-metadata">
              <span>{source.citation.page ? `${tr('Pagina', 'Page')} ${source.citation.page}` : tr('Testo canonico', 'Canonical text')}</span>
              <span>{tr('Versione', 'Version')} {source.citation.source.document_id.slice(0, 12)}</span>
              {run && (
                <a
                  className="text-button"
                  href={`/api/documents/${run.index_id}/${source.citation.source.document_id}/original`}
                >
                  {tr('Scarica originale', 'Download original')}
                </a>
              )}
              <span>
                {tr('Caratteri', 'Chars')} {source.citation.source.start}–{source.citation.source.end}
              </span>
            </div>
            {source.citation.metadata?.image_artifact && (
              <img
                className="source-image"
                src={`/api/assets/${source.citation.metadata.image_artifact}`}
                alt={tr('Regione originale della fonte', 'Original source region')}
              />
            )}
            {source.citation.metadata?.evidence_type?.startsWith('model_') && (
              <p className="evidence-origin">
                {tr('Contenuto derivato dal modello:', 'Model-derived content:')}{' '}
                {source.citation.metadata.evidence_type} ·{' '}
                {source.citation.metadata.model}.{' '}
                {tr('Verifica la regione originale.', 'Verify the original region.')}
              </p>
            )}
            <pre className="source-text">
              {unicodeSlice(source.text, 0, source.citation.source.start)}
              <mark
                ref={el => {
                  if (el) window.setTimeout(() => el.scrollIntoView({ block: 'center' }), 80);
                }}
              >
                {unicodeSlice(
                  source.text,
                  source.citation.source.start,
                  source.citation.source.end,
                )}
              </mark>
              {unicodeSlice(source.text, source.citation.source.end)}
            </pre>
          </>
        )}
      </dialog>

      <dialog
        ref={legalModalRef}
        className="source-dialog legal-dialog"
        onCancel={() => setLegalOpen(false)}
        onClick={e => {
          if (e.target === legalModalRef.current) setLegalOpen(false);
        }}
      >
        <div className="source-dialog-header">
          <div>
            <span className="eyebrow">{tr('NOTE LEGALI E LICENZA', 'LEGAL & LICENSE')}</span>
            <h2>AI Studio</h2>
          </div>
          <button
            type="button"
            aria-label={tr('Chiudi note legali', 'Close legal notices')}
            onClick={() => setLegalOpen(false)}
          >
            <X size={20} />
          </button>
        </div>
        <div className="legal-dialog-body">
          <p>
            <strong>Copyright (c) 2026 Filippo Piombino.</strong>
          </p>
          <p>
            {tr(
              'AI Studio è distribuito con doppia licenza: GNU Affero General Public License v3.0 (AGPL-3.0-only) per l’uso open source e una Licenza Commerciale per usi proprietari o SaaS senza obblighi di rilascio del codice sorgente.',
              'AI Studio is dual-licensed under the GNU Affero General Public License v3.0 (AGPL-3.0-only) for open-source use and a Commercial License for proprietary or SaaS deployments without source-disclosure obligations.',
            )}
          </p>
          <p>
            {tr(
              'Nessuna garanzia (AGPL-3.0 §15): questo programma è distribuito nella speranza che sia utile, ma SENZA ALCUNA GARANZIA, nemmeno la garanzia implicita di COMMERCIABILITÀ o IDONEITÀ PER UNO SCOPO PARTICOLARE.',
              'No Warranty (AGPL-3.0 §15): this program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.',
            )}
          </p>
          <div className="legal-dialog-links">
            <a href="https://github.com/Plomo-02/AI-studio" target="_blank" rel="noopener noreferrer">
              {tr('Codice sorgente (GitHub)', 'Source code (GitHub)')}
            </a>
            <a
              href="https://github.com/Plomo-02/AI-studio/blob/main/LICENSE"
              target="_blank"
              rel="noopener noreferrer"
            >
              {tr('Licenza AGPL-3.0', 'AGPL-3.0 License')}
            </a>
            <a
              href="https://github.com/Plomo-02/AI-studio/blob/main/COMMERCIAL.md"
              target="_blank"
              rel="noopener noreferrer"
            >
              {tr('Licenza Commerciale', 'Commercial License')}
            </a>
          </div>
          <p className="legal-dialog-disclaimer">
            {tr(
              'Progetto indipendente, non affiliato, approvato né sponsorizzato da OpenRouter, Google (Google AI Studio), Ollama, vLLM o altri provider AI di terze parti.',
              'Independent project, not affiliated with, endorsed by, or sponsored by OpenRouter, Google (Google AI Studio), Ollama, vLLM, or any other third-party AI provider.',
            )}
          </p>
        </div>
      </dialog>
    </div>
  );
}

function Metric({
  icon,
  label,
  value,
  note,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  note: string;
}) {
  return (
    <div className="metric-card">
      <div className="metric-label">
        {icon}
        {label}
      </div>
      <strong>{value}</strong>
      <p>{note}</p>
    </div>
  );
}

function Score({ label, value, help }: { label: string; value: string; help: string }) {
  return (
    <div className="score-card">
      <div>
        {label}
        <span title={help} tabIndex={0} aria-label={help}>
          <CircleHelp size={12} />
        </span>
      </div>
      <strong>{value}</strong>
    </div>
  );
}

createRoot(document.getElementById('root')!).render(
  <UIPreferencesProvider>
    <App />
  </UIPreferencesProvider>,
);
