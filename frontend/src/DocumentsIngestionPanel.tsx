import { useEffect, useRef, useState } from 'react';
import {
  ArrowLeft,
  ArrowUpRight,
  Check,
  Database,
  FileText,
  FileUp,
  Globe,
  LoaderCircle,
  Search,
  Square,
  Zap,
} from 'lucide-react';
import { api } from './api';
import {
  documentFormatBadge,
  matchesDocumentFilter,
  type DocumentFormatFilter,
} from './documentFormats';
import { shortName } from './formatters';
import { ChunkingPanel, chunkingLabel, type ChunkConfig } from './ChunkingPanel';
import type { StudioIndex } from './GraphStudio';
import { assertJobCompleted, cancelJob, formatJobProgress, startAndPollJob, type AsyncJob } from './jobs';
import { ParsingDefaultsPanel, type ParsingDefaults } from './ParsingDefaultsPanel';
import { ParsingFields } from './ParsingFields';
import {
  checkLateChunkingCapability,
  resolveEffectiveProvider,
  type AIProviderProfile,
  type LateChunkingMode,
  type RoleDefaults,
} from './providerCapabilities';
import { ProviderOverrideField } from './ProviderOverrideField';
import type { Status } from './types';
import { useUIPreferences } from './uiPreferences';

type Config = Record<string, unknown>;
type Unit = {
  start: number;
  end: number;
  page: number | null;
  section: string | null;
  metadata: Record<string, string>;
};
type Doc = {
  id: string;
  name: string;
  text: string;
  units: Unit[];
  parse_report: { complete?: boolean; warnings?: string[]; pages?: unknown[] };
};
type ImportJob = {
  id: string;
  status: string;
  error?: string;
  index_id?: string;
  files: { name: string; bytes: number }[];
  documents?: Doc[];
  parsing_runs?: unknown[];
  pipeline?: { requests_attempted: number; cost_reported_usd: number | null };
};
type Plan = {
  estimated_tokens: number;
  max_api_calls: number;
  within_budget: boolean;
  files: { name: string; pages: number; tables: number; images: number; warnings: string[] }[];
};

const parseDefaults: Config = {
  mode: 'layout',
  table_detection: 'auto',
  markdown_tables: true,
  table_strategy: 'header_rows',
  header_policy: 'first_rows',
  header_rows: 1,
  explicit_headers: [],
  rows_per_block: 1,
  fill_merged_cells: false,
  image_strategy: 'description',
  image_source: 'auto',
  image_context_chars: 1000,
  min_image_area: 0.01,
  ocr: 'auto',
  min_text_chars: 32,
  model: null,
  output_adapter: 'json',
  pdf_engine: 'native',
  max_output_tokens: 4096,
  max_pages: 50,
  dpi: 144,
  max_image_side: 1600,
  on_error: 'stop',
  cache_revision: 'pdf-elements-v1',
  max_rows_per_sheet: 5000,
  include_speaker_notes: true,
  html_exclude_tags: ['script', 'style', 'nav', 'footer', 'aside', 'noscript'],
  html_main_selector: '',
  vision_prompt: '',
  office_extract_images: false,
};

const chunkDefaults: Config = {
  strategy: 'tokens',
  max_tokens: 384,
  overlap: 48,
  parent_tokens: 1536,
  window_sentences: 1,
  character_size: 1200,
  semantic_threshold: 0.25,
  semantic_min_tokens: 64,
  semantic_buffer: 0,
  contextual_mode: 'none',
  contextual_template: '',
  contextual_prompt: '',
  contextual_provider_id: null,
  contextual_model: '',
  contextual_max_calls: 50,
};

const strategies: Record<string, string> = {
  tokens: 'Token',
  characters: 'Caratteri',
  sentences: 'Frasi',
  paragraphs: 'Paragrafi',
  recursive: 'Ricorsivo',
  structure: 'Structure-aware',
  code: 'Code-aware',
  semantic: 'Semantico · Provider AI',
  parent_child: 'Parent–child',
  sentence_window: 'Sentence window',
};

const money = (n: number | null | undefined) => (n == null ? '—' : `$${n.toFixed(6)}`);

export function DocumentsIngestionPanel({
  status,
  initialImportId,
  onClearInitialImport,
  onChanged,
  locked,
  onBusy,
  onOpenDocumentInPlayground,
  onGoToSettings,
  chunkingTarget,
  chunkDraft,
  onChunkDraftChange,
  onAppliedNodeChunking,
  onClearChunkingTarget,
  onReturnToFlowgraph,
}: {
  status: Status | null;
  initialImportId?: string | null;
  onClearInitialImport: () => void;
  onChanged: () => Promise<void>;
  locked: boolean;
  onBusy: (value: boolean) => void;
  onOpenDocumentInPlayground: (name: string) => void;
  onGoToSettings: () => void;
  chunkingTarget: { nodeId: string; source: StudioIndex } | null;
  chunkDraft: ChunkConfig | null;
  onChunkDraftChange: (config: ChunkConfig) => void;
  onAppliedNodeChunking: (result: { index_id: string; chunks: number; documents: number }) => Promise<void>;
  onClearChunkingTarget: () => void;
  onReturnToFlowgraph: () => void;
}) {
  const { tr } = useUIPreferences();
  const [jobs, setJobs] = useState<ImportJob[]>([]);
  const [job, setJob] = useState<ImportJob | null>(null);
  const [parse, setParse] = useState<Config>(parseDefaults);
  const [chunks, setChunks] = useState<Config>(chunkDefaults);
  const [collection, setCollection] = useState('replace');
  const [plan, setPlan] = useState<Plan | null>(null);
  const [maxCalls, setMaxCalls] = useState(30);
  const [maxTokens, setMaxTokens] = useState(300000);
  const [chunkCalls, setChunkCalls] = useState(50);
  const [chunkTokens, setChunkTokens] = useState(500000);
  const [busy, setBusy] = useState('');
  const [activeBgJob, setActiveBgJob] = useState<AsyncJob | null>(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [docId, setDocId] = useState('');
  const [unitIndex, setUnitIndex] = useState(0);
  const [dirtyParse, setDirtyParse] = useState(false);
  const [docSearch, setDocSearch] = useState('');
  const [docFormat, setDocFormat] = useState<DocumentFormatFilter>('all');
  const [importUrl, setImportUrl] = useState('');
  const [step, setStep] = useState<1 | 2 | 3 | 4 | 'all'>(() => (chunkingTarget ? 3 : 1));
  const [providerProfiles, setProviderProfiles] = useState<AIProviderProfile[]>([]);
  const [roleDefaults, setRoleDefaults] = useState<RoleDefaults | null>(null);
  const [lateChunkingMode, setLateChunkingMode] = useState<LateChunkingMode>(
    () => status?.semantic?.late_chunking_mode ?? 'off',
  );
  const importSectionRef = useRef<HTMLElement>(null);

  const showStep = (target: 1 | 2 | 3 | 4) => step === 'all' || step === target;

  const index = status?.index ?? null;
  const visionModel = roleDefaults?.vision_model || status?.vision_model || 'google/gemini-2.5-flash-lite';
  const effectiveVisionProfile = resolveEffectiveProvider(
    typeof parse.provider_id === 'string' ? parse.provider_id : null,
    roleDefaults?.vision_provider_id,
    providerProfiles,
  );
  const visionReady = Boolean(
    status?.vision_configured ||
      status?.llm_configured ||
      (effectiveVisionProfile && (effectiveVisionProfile.kind !== 'openrouter' || effectiveVisionProfile.has_api_key)),
  );
  const disabled = locked || !!busy;
  const effectiveEmbedProfile = resolveEffectiveProvider(
    status?.semantic?.provider_id,
    roleDefaults?.embedding_provider_id,
    providerProfiles,
  );
  const lateCheck = checkLateChunkingCapability(
    lateChunkingMode,
    effectiveEmbedProfile,
    Boolean(status?.semantic?.local_ml_available),
  );
  const hasPdf = !!job?.files.some(f => f.name.toLowerCase().endsWith('.pdf'));
  const hasMarkdown = !!job?.files.some(f => f.name.toLowerCase().endsWith('.md'));

  useEffect(() => {
    api<ImportJob[]>('/api/imports')
      .then(setJobs)
      .catch(e => setError(e instanceof Error ? e.message : 'Errore caricamento importazioni'));
    Promise.all([
      api<AIProviderProfile[]>('/api/providers'),
      api<RoleDefaults>('/api/providers/roles'),
    ])
      .then(([profiles, roles]) => {
        setProviderProfiles(profiles);
        setRoleDefaults(roles);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!initialImportId) return;
    chooseJob(initialImportId).finally(() => {
      onClearInitialImport();
    });
  }, [initialImportId]);

  useEffect(() => {
    if (chunkingTarget) {
      setStep(prev => (prev === 'all' ? 'all' : 3));
    }
  }, [chunkingTarget]);

  async function action(name: string, fn: () => Promise<void>) {
    setBusy(name);
    onBusy(true);
    setError('');
    setMessage('');
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Operazione non completata.');
      if (job) {
        api<ImportJob>(`/api/imports/${job.id}`).then(setJob).catch(() => {});
      }
    } finally {
      setBusy('');
      setActiveBgJob(null);
      onBusy(false);
    }
  }

  async function chooseJob(id: string) {
    if (!id) {
      setJob(null);
      setPlan(null);
      setDirtyParse(false);
      onClearInitialImport();
      return;
    }
    await action('Caricamento', async () => {
      const next = await api<ImportJob>(`/api/imports/${id}`);
      setJob(next);
      setDocId(next.documents?.[0]?.id ?? '');
      setUnitIndex(0);
      setPlan(null);
      setDirtyParse(!['parsed', 'indexed'].includes(next.status));
      if ('source_index_id' in next) setCollection('append');
      if ('chunking_config' in next) setChunks(next.chunking_config as Config);
      if ('parsing_config' in next) setParse(next.parsing_config as Config);
      if ('parsing_budget' in next) {
        const budget = next.parsing_budget as { max_calls: number; max_tokens: number };
        setMaxCalls(budget.max_calls);
        setMaxTokens(budget.max_tokens);
      }
    });
  }

  async function editParsing(name: string) {
    if (!index) return;
    await action('Re-parsing', async () => {
      const result = await api<{ id: string }>('/api/documents/reparse', {
        index_id: index.id,
        document_names: [name],
      });
      const next = await api<ImportJob>(`/api/imports/${result.id}`);
      setJob(next);
      setDocId(next.documents?.[0]?.id ?? '');
      setUnitIndex(0);
      setPlan(null);
      setDirtyParse(!['parsed', 'indexed'].includes(next.status));
      if ('source_index_id' in next) setCollection('append');
      if ('chunking_config' in next) setChunks(next.chunking_config as Config);
      if ('parsing_config' in next) setParse(next.parsing_config as Config);
      setJobs(await api<ImportJob[]>('/api/imports'));
      onClearInitialImport();
      setStep(prev => (prev === 'all' ? 'all' : 2));
      importSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  }

  async function runParseJob() {
    if (!job) return;
    await action('Parsing', async () => {
      const terminal = await startAndPollJob<ImportJob>(
        `/api/imports/${job.id}/parse`,
        { config: parse, max_calls: maxCalls, max_tokens: maxTokens },
        { onUpdate: setActiveBgJob },
      );
      if (terminal.status === 'cancelled') {
        const refreshed = await api<ImportJob>(`/api/imports/${job.id}`);
        setJob(refreshed);
        setJobs(await api<ImportJob[]>('/api/imports'));
        onClearInitialImport();
        setMessage('Parsing annullato dall’utente.');
        return;
      }
      assertJobCompleted(terminal, 'Parsing non completato.');
      const next = await api<ImportJob>(`/api/imports/${job.id}`);
      setJob(next);
      setDocId(next.documents?.[0]?.id ?? '');
      setUnitIndex(0);
      setDirtyParse(false);
      setJobs(await api<ImportJob[]>('/api/imports'));
      onClearInitialImport();
      setMessage('Parsing completato. Controlla anteprima e copertura prima di indicizzare.');
    });
  }

  async function runImportIndexJob() {
    if (!job) return;
    await action('Indicizzazione', async () => {
      type IndexResult = { index_id: string; documents: number; chunks: number };
      const terminal = await startAndPollJob<IndexResult>(
        `/api/imports/${job.id}/index`,
        {
          chunking: chunks,
          collection_mode: collection,
          max_embedding_calls: chunkCalls,
          max_embedding_tokens: chunkTokens,
        },
        { onUpdate: setActiveBgJob },
      );
      if (terminal.status === 'cancelled') {
        setMessage('Indicizzazione annullata dall’utente.');
        return;
      }
      const result = assertJobCompleted(terminal, 'Indicizzazione non completata.');
      setJob(await api<ImportJob>(`/api/imports/${job.id}`));
      setJobs(await api<ImportJob[]>('/api/imports'));
      onClearInitialImport();
      await onChanged();
      setStep(prev => (prev === 'all' ? 'all' : 4));
      setMessage(
        `Indice attivo: ${result.documents} documenti, ${result.chunks} chunk. Puoi aprire Risultati o Flowgraph.`,
      );
    });
  }

  async function runSemanticIndexJob() {
    await action('Embedding', async () => {
      const terminal = await startAndPollJob(
        '/api/semantic-index',
        { late_chunking_mode: lateChunkingMode },
        { onUpdate: setActiveBgJob },
      );
      if (terminal.status === 'cancelled') {
        setMessage('Preparazione indice semantico annullata.');
        return;
      }
      assertJobCompleted(terminal, 'Preparazione indice semantico non completata.');
      await onChanged();
      setMessage('Indice semantico pronto per ricerche dense e ibride.');
    });
  }

  function updateParse(key: string, value: unknown) {
    setParse(c => ({ ...c, [key]: value }));
    setPlan(null);
    setDirtyParse(true);
  }

  const selectField = (
    target: Config,
    change: (key: string, value: unknown) => void,
    key: string,
    label: string,
    choices: Record<string, string>,
  ) => (
    <label>
      {label}
      <select
        aria-label={label}
        disabled={disabled}
        value={String(target[key] ?? '')}
        onChange={e => change(key, e.target.value)}
      >
        {Object.entries(choices).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  );

  const numberField = (
    target: Config,
    change: (key: string, value: unknown) => void,
    key: string,
    label: string,
    min: number,
    max: number,
    step = 1,
  ) => (
    <label>
      {label}
      <input
        aria-label={label}
        disabled={disabled}
        type="number"
        min={min}
        max={max}
        step={step}
        value={Number(target[key] ?? min)}
        onChange={e => change(key, Number(e.target.value))}
      />
    </label>
  );

  const setChunk = (key: string, value: unknown) =>
    setChunks(c => {
      const next = { ...c, [key]: value };
      if (key === 'max_tokens') {
        next.overlap = Math.min(Number(next.overlap), Number(value) - 1);
        next.parent_tokens = Math.max(Number(next.parent_tokens), Number(value));
        next.semantic_min_tokens = Math.min(Number(next.semantic_min_tokens), Number(value));
      }
      return next;
    });

  const doc = job?.documents?.find(d => d.id === docId) ?? job?.documents?.[0];
  const unit = doc?.units[unitIndex];
  const chunkingIndex = chunkingTarget?.source ?? index;
  const filteredIndexNames = (index?.names ?? []).filter(name =>
    matchesDocumentFilter(name, docFormat, docSearch),
  );

  const stepMeta: { id: 1 | 2 | 3 | 4; label: string; done: boolean }[] = [
    { id: 1, label: tr('Sorgenti File/URL', 'Sources File/URL'), done: Boolean(job || index) },
    { id: 2, label: tr('Parsing & Anteprima', 'Parsing & Preview'), done: Boolean(doc || index) },
    { id: 3, label: tr('Chunking & Contesto', 'Chunking & Context'), done: Boolean(index) },
    { id: 4, label: tr('Indice & Embedding', 'Index & Embeddings'), done: Boolean(status?.semantic?.ready) },
  ];

  return (
    <div className="setup-page documents-ingestion-page">
      {error && (
        <p role="alert" className="setup-error">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="setup-success">
          <Check size={15} />
          {message}
        </p>
      )}
      {activeBgJob?.status === 'running' && (
        <div className="job-progress-bar panel" role="status">
          <span>
            <LoaderCircle className="spin" size={15} />
            Operazione in corso ({busy}): {formatJobProgress(activeBgJob)}
          </span>
          <button
            type="button"
            className="secondary-button"
            onClick={() =>
              cancelJob(activeBgJob.job_id).catch(e =>
                setError(e instanceof Error ? e.message : 'Errore annullamento'),
              )
            }
          >
            <Square size={13} />
            Annulla operazione
          </button>
        </div>
      )}

      <nav className="ingestion-stepper" aria-label="Fasi preparazione corpus">
        <div className="ingestion-stepper-list" role="tablist" aria-label="Step ingestion">
          {stepMeta.map(item => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={step === item.id}
              className={`ingestion-step-btn ${step === item.id ? 'active' : ''} ${item.done ? 'done' : ''}`}
              onClick={() => setStep(item.id)}
            >
              <span>{item.id}</span>
              {item.label}
            </button>
          ))}
        </div>
        <button
          type="button"
          className={`picker-chip ${step === 'all' ? 'active' : ''}`}
          aria-pressed={step === 'all'}
          onClick={() => setStep(step === 'all' ? 1 : 'all')}
        >
          {step === 'all' ? tr('Vista a step', 'Stepper view') : tr('Mostra tutte le fasi', 'Show all steps')}
        </button>
      </nav>

      {showStep(4) && (
      <section className="corpus-panel panel">
        <div className="panel-title">
          <div>
            <Database size={17} />
            <h2>{tr('Indice attivo & Embedding', 'Active Index & Embeddings')}</h2>
            <span className="tag">
              {index?.documents ?? 0} {tr('documenti', 'documents')} · {index?.chunks ?? 0} {tr('chunk', 'chunks')}
            </span>
          </div>
          {index && (
            <span className="tiny-label">
              {chunkingLabel(index.chunk_config.strategy)} · v.{index.id.slice(0, 8)}
            </span>
          )}
        </div>

        {index ? (
          <>
          <div className="semantic-notice-row">
            <div className={`semantic-notice ${status?.semantic?.ready ? 'ready' : ''}`}>
              <div>
                {status?.semantic?.ready ? <Check size={15} /> : <Database size={15} />}
                <span>
                  <strong>
                    {status?.semantic?.ready
                      ? tr('Indice semantico pronto', 'Semantic index ready')
                      : tr('Indice semantico da preparare', 'Semantic index pending')}
                  </strong>
                  <small>
                    {status?.semantic?.ready
                      ? `${status.semantic.model} · ${status.semantic.dimensions ?? 'auto'} ${tr('dimensioni', 'dims')} · ${effectiveEmbedProfile?.name ?? 'Provider AI'}${status.semantic.late_chunking_mode && status.semantic.late_chunking_mode !== 'off' ? ` · Late Chunking (${status.semantic.late_chunking_mode})` : ''}`
                      : `${status?.semantic?.cached_chunks ?? 0}/${index.chunks} ${tr('chunk in cache · fino a', 'cached chunks · up to')} ${status?.semantic?.calls ?? '—'} ${tr('chiamate · stima', 'calls · est.')} ${money(status?.semantic?.cost_upper_bound_estimate_usd)} USD · ${effectiveEmbedProfile?.capabilities?.late_chunking ? tr('profilo compatibile late_chunking', 'late_chunking supported') : tr('late_chunking non dichiarato dal profilo', 'late_chunking not advertised')}`}
                  </small>
                </span>
              </div>
              {(!status?.semantic?.ready || lateChunkingMode !== (status?.semantic?.late_chunking_mode ?? 'off')) && (
                <button
                  className="secondary-button"
                  type="button"
                  disabled={
                    disabled ||
                    !lateCheck.compatible ||
                    (!status?.llm_configured &&
                      lateChunkingMode !== 'local' &&
                      (!effectiveEmbedProfile || effectiveEmbedProfile.kind === 'openrouter')) ||
                    !status?.semantic?.within_budget
                  }
                  onClick={runSemanticIndexJob}
                >
                  <Zap size={14} />
                  {tr('Prepara embedding', 'Prepare embeddings')}
                </button>
              )}
            </div>
          </div>
          <div className="setup-grid" style={{ marginTop: '12px' }}>
            <label>
              Late Chunking (Step 4)
              <select
                aria-label="Late Chunking Step 4"
                disabled={disabled}
                value={lateChunkingMode}
                onChange={e => setLateChunkingMode(e.target.value as LateChunkingMode)}
              >
                <option value="off">{tr('Disattivato (embedding standard per chunk)', 'Disabled (standard chunk embeddings)')}</option>
                <option value="http">{tr('HTTP compatibile (late_chunking=true · Jina/TEI)', 'HTTP compatible (late_chunking=true · Jina/TEI)')}</option>
                <option value="local">{tr('Locale opzionale (.[local-ml] MPS/CPU)', 'Local optional (.[local-ml] MPS/CPU)')}</option>
              </select>
            </label>
            <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: '4px' }}>
              <span className="tiny-label">{tr('DIAGNOSTICA PROFILO EMBEDDING', 'EMBEDDING PROFILE DIAGNOSTICS')}</span>
              <small>
                {effectiveEmbedProfile
                  ? `${effectiveEmbedProfile.name} · late_chunking=${effectiveEmbedProfile.capabilities?.late_chunking ? tr('sì', 'yes') : 'no'}`
                  : tr('Profilo Provider AI predefinito', 'Default AI Provider profile')}{' '}
                · {tr('locale ML', 'local ML')}: {status?.semantic?.local_ml_available ? tr('installato', 'installed') : tr('.[local-ml] non installato', '.[local-ml] not installed')}
              </small>
            </div>
          </div>
          {lateCheck.warning && (
            <p role="alert" className="setup-error" style={{ marginTop: '8px' }}>
              {lateCheck.warning}
            </p>
          )}
          </>
        ) : (
          <div className="documents-empty-banner">
            <p>
              {tr(
                'Nessun indice attivo nel workspace. Carica le tue fonti nello Step 1 per eseguire parsing, chunking e creare il primo indice, oppure configura i provider nelle Impostazioni.',
                'No active index in this workspace. Upload your sources in Step 1 to parse, chunk, and build your first index, or configure AI Providers in Settings.',
              )}
            </p>
            <div className="setup-actions">
              <button type="button" className="primary-button" onClick={() => setStep(1)}>
                {tr('Vai allo Step 1 · Sorgenti', 'Go to Step 1 · Sources')}
              </button>
              <button type="button" className="secondary-button" onClick={onGoToSettings}>
                {tr('Apri Impostazioni', 'Open Settings')}
              </button>
            </div>
          </div>
        )}
      </section>
      )}

      {showStep(1) && (
      <section className="corpus-panel panel">
        <div className="panel-title">
          <div>
            <FileUp size={17} />
            <h2>{tr('1 / Sorgenti File/URL & Corpus', '1 / File/URL Sources & Corpus')}</h2>
            <span className="tag">{index?.documents ?? 0} {tr('indicizzati', 'indexed')}</span>
          </div>
        </div>
        <div style={{ padding: '16px 22px' }}>
          <p className="chunk-note" style={{ marginTop: 0 }}>
            {tr(
              'PDF, Markdown, Office (DOCX, XLSX, CSV, PPTX), HTML e immagini PNG/JPEG/WebP allegate · 20 MiB per file · fino a 30 file. Il caricamento conserva gli originali e non chiama modelli.',
              'PDF, Markdown, Office (DOCX, XLSX, CSV, PPTX), HTML, and attached PNG/JPEG/WebP images · 20 MiB/file · up to 30 files. Uploads preserve originals without LLM calls.',
            )}
          </p>
          <div className="setup-actions" style={{ marginTop: '12px' }}>
            <label className="secondary-button setup-upload">
              <FileUp size={15} />
              {tr('Carica documenti', 'Upload documents')}
              <input
                aria-label="Carica documenti"
                type="file"
                accept=".pdf,.md,.docx,.xlsx,.csv,.pptx,.html,.htm,.png,.jpg,.jpeg,.webp"
                multiple
                disabled={disabled}
                onChange={e => {
                  const files = Array.from(e.target.files ?? []);
                  if (!files.length) return;
                  const form = new FormData();
                  files.forEach(f => form.append('files', f));
                  action('Upload', async () => {
                    const next = await api<ImportJob>('/api/documents/upload', form);
                    setJob(next);
                    setDocId('');
                    setUnitIndex(0);
                    if ('parsing_config' in next) setParse(next.parsing_config as Config);
                    if ('parsing_budget' in next) {
                      const budget = next.parsing_budget as { max_calls: number; max_tokens: number };
                      setMaxCalls(budget.max_calls);
                      setMaxTokens(budget.max_tokens);
                    }
                    setJobs(await api<ImportJob[]>('/api/imports'));
                    setPlan(null);
                    setDirtyParse(true);
                    onClearInitialImport();
                    setStep(prev => (prev === 'all' ? 'all' : 2));
                    setMessage('File caricati. Configura il parser e controlla il piano prima di eseguirlo.');
                  });
                  e.target.value = '';
                }}
              />
            </label>
            <label>
              Importazioni
              <select
                aria-label="Importazioni documenti"
                value={job?.id ?? ''}
                disabled={disabled}
                onChange={e => {
                  chooseJob(e.target.value);
                  if (e.target.value) setStep(prev => (prev === 'all' ? 'all' : 2));
                }}
              >
                <option value="">Scegli un caricamento</option>
                {jobs.map(j => (
                  <option key={j.id} value={j.id}>
                    {j.files.map(f => f.name).join(', ')} · {j.status}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="setup-actions" style={{ marginTop: '10px' }}>
            <label style={{ flex: '1 1 260px' }}>
              Importa da URL pubblico (snapshot HTML anti-SSRF)
              <input
                aria-label="URL pagina da importare"
                type="url"
                placeholder="https://docs.example.com/guida.html"
                value={importUrl}
                disabled={disabled}
                onChange={e => setImportUrl(e.target.value)}
              />
            </label>
            <button
              type="button"
              className="secondary-button"
              disabled={disabled || !importUrl.trim()}
              onClick={() => {
                const targetUrl = importUrl.trim();
                if (!targetUrl) return;
                action('Import URL', async () => {
                  const next = await api<ImportJob>('/api/imports/from-url', { url: targetUrl });
                  setJob(next);
                  setDocId('');
                  setUnitIndex(0);
                  if ('parsing_config' in next) setParse(next.parsing_config as Config);
                  if ('parsing_budget' in next) {
                    const budget = next.parsing_budget as { max_calls: number; max_tokens: number };
                    setMaxCalls(budget.max_calls);
                    setMaxTokens(budget.max_tokens);
                  }
                  setJobs(await api<ImportJob[]>('/api/imports'));
                  setPlan(null);
                  setDirtyParse(true);
                  setImportUrl('');
                  onClearInitialImport();
                  setStep(prev => (prev === 'all' ? 'all' : 2));
                  setMessage('Snapshot HTML salvato. Configura il parser e controlla il piano prima di eseguirlo.');
                });
              }}
            >
              <Globe size={15} />
              {tr('Importa da URL', 'Import from URL')}
            </button>
          </div>
          {index ? (
            <>
              <div className="compact-filter-bar" style={{ marginTop: '18px' }}>
                <label className="searchable-picker-search">
                  <Search size={15} />
                  <input
                    aria-label="Cerca nel corpus"
                    placeholder={tr('Cerca un documento…', 'Search documents…')}
                    value={docSearch}
                    onChange={e => setDocSearch(e.target.value)}
                  />
                </label>
                <div className="searchable-picker-chips" role="group" aria-label={tr('Filtro formato documenti', 'Document format filter')}>
                  {(
                    [
                      ['all', tr('Tutti', 'All')],
                      ['pdf', 'PDF'],
                      ['md', 'Markdown'],
                      ['office', 'Office'],
                      ['html', 'HTML'],
                    ] as const
                  ).map(([id, label]) => (
                    <button
                      key={id}
                      type="button"
                      className={`picker-chip ${docFormat === id ? 'active' : ''}`}
                      aria-pressed={docFormat === id}
                      onClick={() => setDocFormat(id)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              <div className="document-grid" style={{ padding: 0 }}>
                {filteredIndexNames.map(name => (
                  <div className="corpus-document" key={name}>
                    <button type="button" onClick={() => onOpenDocumentInPlayground(name)}>
                      <FileText size={22} />
                      <div>
                        <strong>{shortName(name)}</strong>
                        <small>
                          {documentFormatBadge(name)} · {tr('versione', 'version')} {index.id.slice(0, 8)}
                        </small>
                      </div>
                      <ArrowUpRight size={16} />
                    </button>
                    <button
                      type="button"
                      className="text-button corpus-reparse"
                      disabled={disabled}
                      aria-label={`Modifica parsing ${name}`}
                      onClick={() => editParsing(name)}
                    >
                      {tr('Modifica parsing · OCR, tabelle e immagini', 'Edit parsing · OCR, tables & images')}
                    </button>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <div className="documents-empty-banner" style={{ marginTop: '14px' }}>
              <p>
                {tr(
                  'Nessun indice attivo nel workspace. Carica i file qui sopra oppure apri le Impostazioni per configurare credenziali e modelli.',
                  'No active index yet. Upload files above or open Settings to configure credentials and models.',
                )}
              </p>
              <button type="button" className="secondary-button" onClick={onGoToSettings}>
                {tr('Apri Impostazioni Provider AI', 'Open AI Provider Settings')}
              </button>
            </div>
          )}
          {step !== 'all' && (
            <div className="ingestion-step-footer">
              <button type="button" className="primary-button" onClick={() => setStep(2)}>
                {tr('Continua a Parsing & Anteprima →', 'Continue to Parsing & Preview →')}
              </button>
            </div>
          )}
        </div>
      </section>
      )}

      {showStep(2) && (
        <details className="advanced-drawer" style={{ marginTop: 0, marginBottom: '16px' }}>
          <summary>Predefiniti di parsing del workspace</summary>
          <ParsingDefaultsPanel
            locked={disabled}
            onBusy={onBusy}
            model={visionModel}
            onSaved={() => {
              onChanged().catch(() => {});
            }}
          />
        </details>
      )}

      {showStep(2) && (
      <section className="panel setup-card" ref={importSectionRef}>
        <div className="setup-heading">
          <div>
            <span className="eyebrow">{tr('02 / PARSING E ANTEPRIMA', '02 / PARSING & PREVIEW')}</span>
            <h2>{tr('Estrazione e struttura dei documenti.', 'Document extraction & structure.')}</h2>
            <p>
              {tr(
                'Scegli i file caricati nello Step 1 o seleziona un\'importazione precedente per ispezionare le unità estratte.',
                'Select uploaded files from Step 1 or a previous import to inspect extracted units.',
              )}
            </p>
          </div>
          {!job && (
            <button type="button" className="secondary-button" onClick={() => setStep(1)}>
              {tr('← Vai a Sorgenti', '← Go to Sources')}
            </button>
          )}
        </div>
        {!job ? (
          <p className="chunk-note">
            {tr(
              'Nessun caricamento selezionato. Carica dei file nello Step 1 oppure scegli un\'importazione esistente.',
              'No import selected. Upload files in Step 1 or pick an existing import.',
            )}
          </p>
        ) : (
          <>
            <div className="setup-actions">
              <button
                type="button"
                className="secondary-button"
                disabled={disabled}
                onClick={() =>
                  action('Caricamento predefiniti', async () => {
                    const saved = await api<ParsingDefaults>('/api/parsing-defaults');
                    setParse(saved.config);
                    setMaxCalls(saved.max_calls);
                    setMaxTokens(saved.max_tokens);
                    setPlan(null);
                    setDirtyParse(true);
                    setMessage(
                      'Predefiniti salvati applicati a questa importazione. Calcola il piano ed esegui il parsing per usarli.',
                    );
                  })
                }
              >
                Usa predefiniti salvati per questa importazione
              </button>
              <button
                type="button"
                className="text-button"
                disabled={disabled}
                onClick={() => {
                  setJob(null);
                  setPlan(null);
                  setDirtyParse(false);
                  onClearInitialImport();
                }}
              >
                Chiudi importazione
              </button>
            </div>
            <p>
              {job.files
                .map(f => `${f.name} (${(f.bytes / 1024).toFixed(1)} KiB)`)
                .join(' · ')}
            </p>
            <ParsingFields
              value={parse}
              onChange={updateParse}
              disabled={disabled}
              hasPdf={hasPdf}
              hasMarkdown={hasMarkdown}
              model={visionModel}
            />
            <details className="advanced-drawer">
              <summary>Opzioni avanzate budget parsing</summary>
              <div className="setup-grid">
                <label>
                  Massimo chiamate parsing
                  <input
                    aria-label="Massimo chiamate parsing"
                    type="number"
                    min={0}
                    max={500}
                    value={maxCalls}
                    disabled={disabled}
                    onChange={e => {
                      setMaxCalls(Number(e.target.value));
                      setPlan(null);
                    }}
                  />
                </label>
                <label>
                  Budget token stimati parsing
                  <input
                    aria-label="Budget token stimati parsing"
                    type="number"
                    min={1000}
                    max={5000000}
                    value={maxTokens}
                    disabled={disabled}
                    onChange={e => {
                      setMaxTokens(Number(e.target.value));
                      setPlan(null);
                    }}
                  />
                </label>
              </div>
            </details>
            <div className="setup-actions">
              <button
                type="button"
                className="secondary-button"
                disabled={disabled}
                onClick={() =>
                  action('Piano', async () =>
                    setPlan(
                      await api<Plan>(`/api/imports/${job.id}/plan`, {
                        config: parse,
                        max_calls: maxCalls,
                        max_tokens: maxTokens,
                      }),
                    ),
                  )
                }
              >
                {tr('Calcola piano · nessuna inferenza', 'Compute plan · no inference')}
              </button>
              <button
                type="button"
                className="primary-button"
                disabled={
                  disabled ||
                  !plan?.within_budget ||
                  (plan.max_api_calls > 0 && !visionReady)
                }
                onClick={runParseJob}
              >
                {busy === 'Parsing' ? (
                  <LoaderCircle size={15} className="spin" />
                ) : (
                  <FileUp size={15} />
                )}
                {tr('Esegui parsing', 'Run parsing')}
                {plan ? ` · ${tr(`fino a ${plan.max_api_calls} chiamate Provider AI`, `up to ${plan.max_api_calls} AI Provider calls`)}` : ''}
              </button>
            </div>
            {plan && (
              <div className="setup-plan">
                <strong>
                  Fino a {plan.max_api_calls} chiamate ·{' '}
                  {plan.estimated_tokens.toLocaleString('it-IT')} token stimati ·{' '}
                  {plan.within_budget ? 'entro il cap' : 'cap superato'}
                </strong>
                {plan.files.map(f => (
                  <p key={f.name}>
                    {f.name}: {f.pages} pagine · {f.tables} tabelle · {f.images} figure
                    {f.warnings.length ? ` · ${f.warnings.join('; ')}` : ''}
                  </p>
                ))}
                <small>
                  Il riuso della cache può ridurre le chiamate. Consumi e costi effettivi sono
                  registrati; motori PDF e modelli possono avere tariffe diverse.
                </small>
              </div>
            )}
            {job.error && <p className="setup-error">{job.error}</p>}
            {doc && (
              <div className="setup-preview">
                <div className="setup-grid">
                  <label>
                    Documento in anteprima
                    <select
                      aria-label="Documento in anteprima"
                      disabled={disabled}
                      value={doc.id}
                      onChange={e => {
                        setDocId(e.target.value);
                        setUnitIndex(0);
                      }}
                    >
                      {job.documents?.map(d => (
                        <option key={d.id} value={d.id}>
                          {d.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Elemento estratto
                    <select
                      aria-label="Elemento estratto"
                      value={unitIndex}
                      onChange={e => setUnitIndex(Number(e.target.value))}
                    >
                      {doc.units.map((u, i) => (
                        <option key={i} value={i}>
                          {i + 1} · pag. {u.page ?? '—'} · {u.section ?? 'Testo'} ·{' '}
                          {u.metadata?.evidence_type ?? 'estratto'}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                {unit?.metadata.image_artifact && (
                  <img
                    src={`/api/assets/${unit.metadata.image_artifact}`}
                    alt="Regione originale della pagina"
                  />
                )}
                <pre>
                  {unit
                    ? Array.from(doc.text).slice(unit.start, unit.end).join('')
                    : doc.text.slice(0, 20000)}
                </pre>
                {doc.parse_report?.warnings?.map((w, i) => (
                  <p className="setup-error" key={i}>
                    {w}
                  </p>
                ))}
                <details>
                  <summary>Copertura e provenienza del parsing</summary>
                  <pre>
                    {JSON.stringify(
                      {
                        ...doc.parse_report,
                        elemento: unit?.metadata,
                        chiamate: job.pipeline,
                        storico_parsing: job.parsing_runs,
                      },
                      null,
                      2,
                    )}
                  </pre>
                </details>
              </div>
            )}
            {job.pipeline && (
              <p>
                {job.pipeline.requests_attempted} richieste API · costo riportato:{' '}
                {job.pipeline.cost_reported_usd == null
                  ? 'non disponibile'
                  : `${job.pipeline.cost_reported_usd.toFixed(8)} USD`}
              </p>
            )}
            {step !== 'all' && doc && (
              <div className="ingestion-step-footer">
                <button type="button" className="primary-button" onClick={() => setStep(3)}>
                  {tr('Continua a Chunking & Indice →', 'Continue to Chunking & Index →')}
                </button>
              </div>
            )}
          </>
        )}
      </section>
      )}

      {showStep(3) && job && doc && (
        <section className="panel setup-card">
          <div className="setup-index" style={{ borderTop: 0, paddingTop: 0, marginTop: 0 }}>
            <span className="eyebrow">03 / CREA L’INDICE DALL&apos;IMPORTAZIONE</span>
            <div className="setup-grid">
              {selectField(
                chunks,
                setChunk,
                'strategy',
                'Chunking dei documenti caricati',
                strategies,
              )}
              {numberField(
                chunks,
                setChunk,
                'max_tokens',
                'Token massimi chunk caricati',
                8,
                8192,
              )}
              {!['semantic', 'sentence_window'].includes(String(chunks.strategy)) &&
                numberField(
                  chunks,
                  setChunk,
                  'overlap',
                  'Overlap chunk caricati',
                  0,
                  Math.max(0, Number(chunks.max_tokens) - 1),
                )}
              <label>
                Destinazione documenti
                <select
                  aria-label="Destinazione documenti"
                  disabled={disabled}
                  value={collection}
                  onChange={e => setCollection(e.target.value)}
                >
                  <option value="replace">
                    Nuova raccolta · conserva gli indici precedenti
                  </option>
                  <option value="append">
                    Aggiungi all’indice attivo · sostituisci file omonimi
                  </option>
                </select>
              </label>
            </div>
            <details
              className="advanced-drawer"
              open={chunks.strategy !== 'tokens' || String(chunks.contextual_mode ?? 'none') !== 'none'}
            >
              <summary>Opzioni avanzate chunking importazione</summary>
              <div className="setup-grid">
                {['parent_child', 'sentence_window'].includes(String(chunks.strategy)) &&
                  numberField(
                    chunks,
                    setChunk,
                    'parent_tokens',
                    chunks.strategy === 'parent_child'
                      ? 'Token massimi parent caricati'
                      : 'Token massimi finestra caricati',
                    64,
                    16384,
                  )}
                {chunks.strategy === 'sentence_window' &&
                  numberField(
                    chunks,
                    setChunk,
                    'window_sentences',
                    'Frasi vicine dei documenti caricati',
                    0,
                    5,
                  )}
                {chunks.strategy === 'characters' &&
                  numberField(
                    chunks,
                    setChunk,
                    'character_size',
                    'Caratteri per chunk caricati',
                    32,
                    16000,
                  )}
                {chunks.strategy === 'semantic' && (
                  <>
                    {numberField(
                      chunks,
                      setChunk,
                      'semantic_threshold',
                      'Soglia semantica documenti caricati',
                      0,
                      2,
                      0.01,
                    )}
                    {numberField(
                      chunks,
                      setChunk,
                      'semantic_min_tokens',
                      'Token minimi semantici caricati',
                      8,
                      Number(chunks.max_tokens),
                    )}
                    {numberField(
                      chunks,
                      setChunk,
                      'semantic_buffer',
                      'Gruppi vicini per embedding caricati',
                      0,
                      2,
                    )}
                    <label>
                      Massimo chiamate chunking semantico
                      <input
                        aria-label="Massimo chiamate chunking semantico"
                        disabled={disabled}
                        type="number"
                        min={1}
                        max={100}
                        value={chunkCalls}
                        onChange={e => setChunkCalls(Number(e.target.value))}
                      />
                    </label>
                    <label>
                      Budget token chunking semantico
                      <input
                        aria-label="Budget token chunking semantico"
                        disabled={disabled}
                        type="number"
                        min={1000}
                        max={5000000}
                        value={chunkTokens}
                        onChange={e => setChunkTokens(Number(e.target.value))}
                      />
                    </label>
                  </>
                )}
                {selectField(
                  chunks,
                  setChunk,
                  'contextual_mode',
                  'Contextual Chunking importazione',
                  {
                    none: 'Nessuno (solo testo originale)',
                    structural: 'Strutturale (deterministico · $0.00)',
                    llm: 'LLM (contesto situazionale · cache)',
                  },
                )}
                {chunks.contextual_mode === 'llm' &&
                  numberField(
                    chunks,
                    setChunk,
                    'contextual_max_calls',
                    'Budget chiamate contesto LLM importazione',
                    1,
                    5000,
                  )}
              </div>
              {chunks.contextual_mode === 'structural' && (
                <div className="setup-grid" style={{ marginTop: '10px' }}>
                  <label style={{ gridColumn: '1 / -1' }}>
                    Template contesto strutturale importazione
                    <input
                      aria-label="Template contesto strutturale importazione"
                      disabled={disabled}
                      maxLength={500}
                      placeholder="[Documento: {document} | Sezione: {section} | {location}]"
                      value={String(chunks.contextual_template ?? '')}
                      onChange={e => setChunk('contextual_template', e.target.value)}
                    />
                  </label>
                </div>
              )}
              {chunks.contextual_mode === 'llm' && (
                <div className="setup-grid" style={{ marginTop: '10px' }}>
                  <label style={{ gridColumn: '1 / -1' }}>
                    Prompt contesto LLM importazione
                    <textarea
                      aria-label="Prompt contesto LLM importazione"
                      disabled={disabled}
                      maxLength={2000}
                      rows={2}
                      placeholder="Fornisci un breve contesto situazionale (1-2 frasi) per collocare questo chunk."
                      value={String(chunks.contextual_prompt ?? '')}
                      onChange={e => setChunk('contextual_prompt', e.target.value)}
                    />
                  </label>
                  <ProviderOverrideField
                    capability="chat"
                    label="Profilo AI contesto LLM importazione"
                    providerId={(chunks.contextual_provider_id as string | null | undefined) ?? null}
                    modelValue={(chunks.contextual_model as string | null | undefined) ?? null}
                    onProviderChange={next => setChunk('contextual_provider_id', next)}
                    onModelChange={next => setChunk('contextual_model', next)}
                    disabled={disabled}
                  />
                  <label>
                    Modello contesto LLM importazione
                    <input
                      aria-label="Modello contesto LLM importazione"
                      disabled={disabled}
                      maxLength={150}
                      placeholder="Usa modello del profilo / ruolo"
                      value={String(chunks.contextual_model ?? '')}
                      onChange={e => setChunk('contextual_model', e.target.value)}
                    />
                  </label>
                </div>
              )}
            </details>
            {dirtyParse && (
              <p className="setup-error">
                Le impostazioni del parser sono cambiate: esegui nuovamente il parsing prima di
                indicizzare.
              </p>
            )}
            <button
              type="button"
              className="primary-button"
              style={{ marginTop: '12px' }}
              disabled={
                disabled || dirtyParse || !['parsed', 'indexed'].includes(job.status)
              }
              onClick={runImportIndexJob}
            >
              {busy === 'Indicizzazione' ? (
                <LoaderCircle size={15} className="spin" />
              ) : (
                <Database size={15} />
              )}
              {tr('Crea e attiva indice', 'Create & activate index')}
              {chunks.strategy === 'semantic'
                ? tr(' · embedding Provider AI', ' · AI Provider embeddings')
                : tr(' · locale', ' · local')}
            </button>
          </div>
        </section>
      )}

      {showStep(3) && chunkingIndex && (
        <section className="documents-chunking-section">
          {chunkingTarget && (
            <div className="panel setup-plan" style={{ marginBottom: '16px', marginTop: 0 }}>
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: '12px',
                  flexWrap: 'wrap',
                }}
              >
                <div>
                  <strong>
                    {tr(
                      `Modifica chunking per il nodo Flowgraph «${chunkingTarget.nodeId}»`,
                      `Edit chunking for Flowgraph node «${chunkingTarget.nodeId}»`,
                    )}
                  </strong>
                  <p style={{ marginTop: '4px' }}>
                    {tr(
                      'La nuova versione verrà collegata soltanto a questo nodo indice.',
                      'The new version will only be attached to this index node.',
                    )}
                  </p>
                </div>
                <div style={{ display: 'flex', gap: '8px' }}>
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={onClearChunkingTarget}
                  >
                    {tr('Passa all’indice attivo', 'Switch to active index')}
                  </button>
                  <button
                    type="button"
                    className="primary-button"
                    onClick={onReturnToFlowgraph}
                  >
                    <ArrowLeft size={14} />
                    {tr('Torna al Flowgraph', 'Back to Flowgraph')}
                  </button>
                </div>
              </div>
            </div>
          )}
          <ChunkingPanel
            activateResult={!chunkingTarget}
            onApplied={chunkingTarget ? onAppliedNodeChunking : undefined}
            initialConfig={chunkDraft ?? undefined}
            onConfigChange={onChunkDraftChange}
            index={chunkingIndex}
            locked={disabled}
            configured={status?.llm_configured ?? false}
            onBusy={onBusy}
            onChange={onChanged}
          />
        </section>
      )}
    </div>
  );
}
