import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowUpRight,
  BookmarkPlus,
  Check,
  Database,
  FileText,
  FileUp,
  FolderUp,
  Globe,
  LoaderCircle,
  Pencil,
  Save,
  Search,
  SlidersHorizontal,
  Square,
  Trash2,
  Zap,
} from 'lucide-react';
import { api } from './api';
import {
  BUILT_IN_DEFAULT_PIPELINE_ID,
  deleteIngestionPipeline,
  listIngestionPipelines,
  saveIngestionPipeline,
  summarizeIngestionPipeline,
  type IngestionPipeline,
} from './ingestionPipelines';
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
import { prepareFolderUpload } from './uploadHelpers';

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

function getStrategies(locale: 'en' | 'it'): Record<string, string> {
  return {
    tokens: 'Token',
    characters: locale === 'it' ? 'Caratteri' : 'Characters',
    sentences: locale === 'it' ? 'Frasi' : 'Sentences',
    paragraphs: locale === 'it' ? 'Paragrafi' : 'Paragraphs',
    recursive: locale === 'it' ? 'Ricorsivo' : 'Recursive',
    structure: 'Structure-aware',
    code: 'Code-aware',
    semantic: locale === 'it' ? 'Semantico · Provider AI' : 'Semantic · AI Provider',
    parent_child: 'Parent–child',
    sentence_window: 'Sentence window',
  };
}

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
  const { locale, tr } = useUIPreferences();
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
  const [ingestionMode, setIngestionMode] = useState<'default' | 'custom'>(() => (chunkingTarget ? 'custom' : 'default'));
  const [step, setStep] = useState<1 | 2 | 3 | 4 | 'all'>(() => (chunkingTarget ? 3 : 1));
  const [pipelines, setPipelines] = useState<IngestionPipeline[]>([]);
  const [selectedPipelineId, setSelectedPipelineId] = useState<string>(BUILT_IN_DEFAULT_PIPELINE_ID);
  const [pipelineName, setPipelineName] = useState('');
  const [pipelineDesc, setPipelineDesc] = useState('');
  const [showSavePipelineForm, setShowSavePipelineForm] = useState(false);
  const [savingPipeline, setSavingPipeline] = useState(false);
  const [indexNameDraft, setIndexNameDraft] = useState('');
  const [indexVersions, setIndexVersions] = useState<
    {
      id: string;
      name?: string;
      created_at: number;
      documents: number;
      chunks: number;
      config: { strategy: string; max_tokens: number };
    }[]
  >([]);
  const [renamingIndex, setRenamingIndex] = useState(false);
  const [renameIndexValue, setRenameIndexValue] = useState('');
  const [confirmDeletePipelineId, setConfirmDeletePipelineId] = useState<string | null>(null);
  const [confirmDeleteIndex, setConfirmDeleteIndex] = useState(false);
  const [indexDeleteError, setIndexDeleteError] = useState('');
  const [providerProfiles, setProviderProfiles] = useState<AIProviderProfile[]>([]);
  const [roleDefaults, setRoleDefaults] = useState<RoleDefaults | null>(null);
  const [embedProviderId, setEmbedProviderId] = useState<string | null>(null);
  const [embedModel, setEmbedModel] = useState<string>('');
  const [lateChunkingMode, setLateChunkingMode] = useState<LateChunkingMode>(
    () => status?.semantic?.late_chunking_mode ?? 'off',
  );
  const [autoQuickIndex, setAutoQuickIndex] = useState(true);
  const [quickPrepareEmbeddings, setQuickPrepareEmbeddings] = useState(true);
  const [quickEmbeddingsTouched, setQuickEmbeddingsTouched] = useState(false);
  const importSectionRef = useRef<HTMLElement>(null);
  const sourcesSectionRef = useRef<HTMLElement>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);

  const showStep = (target: 1 | 2 | 3 | 4) =>
    ingestionMode === 'custom' ? step === 'all' || step === target : target === 1 || target === 4;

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
    embedProviderId ?? status?.semantic?.provider_id,
    roleDefaults?.embedding_provider_id,
    providerProfiles,
  );
  const embedReady = Boolean(
    lateChunkingMode === 'local' ||
      (effectiveEmbedProfile
        ? effectiveEmbedProfile.kind !== 'openrouter' ||
          effectiveEmbedProfile.has_api_key ||
          Boolean(status?.semantic?.embedding_configured && status?.semantic?.provider_id === effectiveEmbedProfile.id)
        : status?.semantic?.embedding_configured || status?.llm_configured),
  );
  const embedDirty =
    roleDefaults !== null &&
    (embedProviderId !== (roleDefaults.embedding_provider_id ?? null) ||
      (embedModel.trim() || null) !== (roleDefaults.embedding_model ?? null));
  const localEmbedMissingModel = Boolean(
    effectiveEmbedProfile &&
      effectiveEmbedProfile.kind !== 'openrouter' &&
      !embedModel.trim() &&
      !(effectiveEmbedProfile.models_cache ?? []).length,
  );
  const embedBudgetExceeded = Boolean(
    status?.semantic && 'within_budget' in status.semantic && status.semantic.within_budget === false,
  );
  const lateCheck = checkLateChunkingCapability(
    lateChunkingMode,
    effectiveEmbedProfile,
    Boolean(status?.semantic?.local_ml_available),
    locale,
  );
  const embedDisabledReason = !lateCheck.compatible
    ? lateCheck.warning
    : !embedReady
      ? tr(
          'OpenRouter selezionato per gli embedding senza API key: scegli un profilo locale (es. Ollama) qui sotto oppure aggiungi la chiave in Impostazioni.',
          'OpenRouter is selected for embeddings without an API key: choose a local profile (e.g. Ollama) below or add a key in Settings.',
        )
      : localEmbedMissingModel
        ? tr(
            'Inserisci o seleziona il nome del modello embedding locale (es. nomic-embed-text).',
            'Enter or select a local embedding model name (e.g. nomic-embed-text).',
          )
        : embedBudgetExceeded
          ? tr(
              `Le chiamate o i token stimati (${status?.semantic?.calls ?? '—'}/${status?.semantic?.max_index_calls ?? 500}) superano il budget del workspace. Aumenta il limite in Impostazioni → Opzioni avanzate.`,
              `Estimated embedding calls or tokens (${status?.semantic?.calls ?? '—'}/${status?.semantic?.max_index_calls ?? 500}) exceed the workspace budget. Increase the cap in Settings → Advanced options.`,
            )
          : status?.semantic?.error || '';
  const hasPdf = !!job?.files.some(f => f.name.toLowerCase().endsWith('.pdf'));
  const hasMarkdown = !!job?.files.some(f => f.name.toLowerCase().endsWith('.md'));

  const refreshIndexes = () =>
    api<{
      active_id: string | null;
      versions: {
        id: string;
        name?: string;
        created_at: number;
        documents: number;
        chunks: number;
        config: { strategy: string; max_tokens: number };
      }[];
    }>('/api/indexes')
      .then(res => setIndexVersions(res.versions ?? []))
      .catch(() => {});

  useEffect(() => {
    api<ImportJob[]>('/api/imports')
      .then(setJobs)
      .catch(e => setError(e instanceof Error ? e.message : tr('Errore caricamento importazioni', 'Failed to load imports')));
    listIngestionPipelines()
      .then(setPipelines)
      .catch(() => {});
    refreshIndexes();
    api<{ config?: Config; max_calls?: number; max_tokens?: number }>('/api/parsing-defaults')
      .then(defaults => {
        if (defaults?.config) setParse(defaults.config);
        if (typeof defaults?.max_calls === 'number') setMaxCalls(defaults.max_calls);
        if (typeof defaults?.max_tokens === 'number') setMaxTokens(defaults.max_tokens);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    Promise.all([
      api<AIProviderProfile[]>('/api/providers'),
      api<RoleDefaults>('/api/providers/roles'),
    ])
      .then(([profiles, roles]) => {
        setProviderProfiles(profiles);
        setRoleDefaults(roles);
        setEmbedProviderId(roles.embedding_provider_id ?? null);
        setEmbedModel(roles.embedding_model ?? '');
      })
      .catch(() => {});
  }, [status?.llm_configured, status?.semantic?.provider_id, status?.semantic?.model]);

  useEffect(() => {
    refreshIndexes();
    if (!status?.index) {
      setCollection('replace');
    }
  }, [status?.index?.id]);

  useEffect(() => {
    if (!initialImportId) return;
    setIngestionMode('custom');
    chooseJob(initialImportId).finally(() => {
      onClearInitialImport();
    });
  }, [initialImportId]);

  useEffect(() => {
    if (chunkingTarget) {
      setIngestionMode('custom');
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
      setError(e instanceof Error ? e.message : tr('Operazione non completata.', 'Operation failed.'));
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
    await action(tr('Caricamento', 'Loading'), async () => {
      const next = await api<ImportJob>(`/api/imports/${id}`);
      setJob(next);
      setDocId(next.documents?.[0]?.id ?? '');
      setUnitIndex(0);
      setPlan(null);
      setDirtyParse(!['parsed', 'indexed'].includes(next.status));
      if ('source_index_id' in next && next.source_index_id) {
        setCollection('append');
      } else {
        setCollection('replace');
      }
      if (selectedPipelineId === BUILT_IN_DEFAULT_PIPELINE_ID) {
        if ('chunking_config' in next) setChunks(next.chunking_config as Config);
        if ('parsing_config' in next) setParse(next.parsing_config as Config);
      }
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
      if ('source_index_id' in next && next.source_index_id) {
        setCollection('append');
      } else {
        setCollection('replace');
      }
      if (selectedPipelineId === BUILT_IN_DEFAULT_PIPELINE_ID) {
        if ('chunking_config' in next) setChunks(next.chunking_config as Config);
        if ('parsing_config' in next) setParse(next.parsing_config as Config);
      }
      setJobs(await api<ImportJob[]>('/api/imports'));
      onClearInitialImport();
      setIngestionMode('custom');
      setStep(prev => (prev === 'all' ? 'all' : 2));
      window.requestAnimationFrame(() => {
        importSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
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
        setMessage(tr('Parsing annullato dall’utente.', 'Parsing cancelled by user.'));
        return;
      }
      assertJobCompleted(terminal, tr('Parsing non completato.', 'Parsing did not complete.'));
      const next = await api<ImportJob>(`/api/imports/${job.id}`);
      setJob(next);
      setDocId(next.documents?.[0]?.id ?? '');
      setUnitIndex(0);
      setDirtyParse(false);
      setJobs(await api<ImportJob[]>('/api/imports'));
      onClearInitialImport();
      setMessage(
        tr(
          'Parsing completato. Controlla anteprima e copertura prima di indicizzare.',
          'Parsing completed. Review preview and coverage before indexing.',
        ),
      );
    });
  }

  async function runImportIndexJob() {
    if (!job) return;
    await action('indexing', async () => {
      type IndexResult = { index_id: string; name?: string; documents: number; chunks: number };
      const requestedName =
        indexNameDraft.trim() || (collection === 'append' ? (index?.name ?? '').trim() : '');
      const terminal = await startAndPollJob<IndexResult>(
        `/api/imports/${job.id}/index`,
        {
          chunking: chunks,
          collection_mode: collection,
          max_embedding_calls: chunkCalls,
          max_embedding_tokens: chunkTokens,
          ...(requestedName ? { index_name: requestedName } : {}),
        },
        { onUpdate: setActiveBgJob },
      );
      if (terminal.status === 'cancelled') {
        setMessage(tr('Indicizzazione annullata dall’utente.', 'Indexing cancelled by user.'));
        return;
      }
      const result = assertJobCompleted(terminal, tr('Indicizzazione non completata.', 'Indexing did not complete.'));
      setJob(await api<ImportJob>(`/api/imports/${job.id}`));
      setJobs(await api<ImportJob[]>('/api/imports'));
      onClearInitialImport();
      await onChanged();
      await refreshIndexes();
      if (requestedName) setIndexNameDraft('');
      setStep(prev => (prev === 'all' ? 'all' : 4));
      setMessage(
        tr(
          `Indice attivo${result.name ? ` «${result.name}»` : ''}: ${result.documents} documenti, ${result.chunks} chunk. Puoi aprire Risultati o Flowgraph.`,
          `Active index${result.name ? ` «${result.name}»` : ''}: ${result.documents} documents, ${result.chunks} chunks. You can open Results or Flowgraph.`,
        ),
      );
    });
  }

  async function handleActivateIndex(targetId: string) {
    if (!targetId || targetId === index?.id) return;
    await action('activate-index', async () => {
      await api(`/api/indexes/${targetId}/activate`, {});
      setRenamingIndex(false);
      setConfirmDeleteIndex(false);
      setIndexDeleteError('');
      await onChanged();
      await refreshIndexes();
      setMessage(tr('Indice attivo aggiornato.', 'Active index switched.'));
    });
  }

  async function handleRenameActiveIndex() {
    if (!index) return;
    const cleaned = renameIndexValue.trim();
    await action('rename-index', async () => {
      await api.patch(`/api/indexes/${index.id}`, { name: cleaned });
      setRenamingIndex(false);
      setIndexDeleteError('');
      await onChanged();
      await refreshIndexes();
      setMessage(
        cleaned
          ? tr(`Indice rinominato in «${cleaned}».`, `Index renamed to «${cleaned}».`)
          : tr('Nome indice rimosso.', 'Index name cleared.'),
      );
    });
  }

  async function handleDeleteActiveIndex(force = false) {
    if (!index) return;
    const targetId = index.id;
    const targetLabel = index.name || `v.${targetId.slice(0, 8)}`;
    const fallback = indexVersions.find(v => v.id !== targetId);
    setBusy('delete-index');
    onBusy(true);
    setError('');
    setMessage('');
    setIndexDeleteError('');
    try {
      if (fallback) {
        await api(`/api/indexes/${fallback.id}/activate`, {});
      }
      const useForce = force || !fallback;
      await api.delete(`/api/indexes/${targetId}${useForce ? '?force=true' : ''}`);
      setConfirmDeleteIndex(false);
      setRenamingIndex(false);
      setIndexDeleteError('');
      await onChanged();
      await refreshIndexes();
      setMessage(tr(`Indice «${targetLabel}» eliminato.`, `Index «${targetLabel}» deleted.`));
    } catch (e) {
      if (fallback) {
        await api(`/api/indexes/${targetId}/activate`, {}).catch(() => {});
      }
      const msg = e instanceof Error ? e.message : tr('Impossibile eliminare l’indice.', 'Unable to delete index.');
      setIndexDeleteError(msg);
      setConfirmDeleteIndex(true);
    } finally {
      setBusy('');
      onBusy(false);
    }
  }

  async function runQuickIndexExistingImport(targetJob: ImportJob) {
    const activeParse = parse;
    const activeChunks = chunks;
    const requestedName =
      indexNameDraft.trim() || (collection === 'append' ? (index?.name ?? '').trim() : '');
    await action('Quick Index', async () => {
      if (embedDirty && quickPrepareEmbeddings) {
        await persistEmbeddingRole();
      }
      type QuickIndexResult = {
        index_id: string;
        name?: string;
        documents: number;
        chunks: number;
        embeddings_prepared?: boolean;
        embedding_warning?: string | null;
      };
      const terminal = await startAndPollJob<QuickIndexResult>(
        `/api/imports/${targetJob.id}/quick-index`,
        {
          collection_mode: collection,
          prepare_embeddings: quickPrepareEmbeddings,
          late_chunking_mode: lateChunkingMode,
          parsing: activeParse,
          chunking: activeChunks,
          ...(requestedName ? { index_name: requestedName } : {}),
        },
        { onUpdate: setActiveBgJob },
      );
      if (terminal.status === 'cancelled') {
        setMessage(tr('Indicizzazione rapida annullata.', 'Quick indexing cancelled.'));
        return;
      }
      const result = assertJobCompleted(
        terminal,
        tr('Indicizzazione rapida non completata.', 'Quick indexing failed.'),
      );
      const refreshed = await api<ImportJob>(`/api/imports/${targetJob.id}`);
      setJob(refreshed);
      setDocId(refreshed.documents?.[0]?.id ?? '');
      setDirtyParse(false);
      setJobs(await api<ImportJob[]>('/api/imports'));
      await onChanged();
      await refreshIndexes();
      if (requestedName) setIndexNameDraft('');
      const embedNote = result.embeddings_prepared
        ? tr(' + embedding pronti', ' + embeddings ready')
        : result.embedding_warning
          ? tr(
              ` (embedding saltati: ${result.embedding_warning})`,
              ` (embeddings skipped: ${result.embedding_warning})`,
            )
          : '';
      setMessage(
        tr(
          `Pronto${result.name ? ` «${result.name}»` : ''}: ${result.documents} documenti, ${result.chunks} chunk indicizzati e attivi${embedNote}.`,
          `Ready${result.name ? ` «${result.name}»` : ''}: ${result.documents} documents, ${result.chunks} chunks indexed and active${embedNote}.`,
        ),
      );
    });
  }

  async function persistEmbeddingRole(): Promise<RoleDefaults | null> {
    if (!roleDefaults) return null;
    const nextRoles: RoleDefaults = {
      ...roleDefaults,
      embedding_provider_id: embedProviderId || null,
      embedding_model: embedModel.trim() || null,
    };
    const saved = await api.put<RoleDefaults>('/api/providers/roles', nextRoles);
    setRoleDefaults(saved);
    setEmbedProviderId(saved.embedding_provider_id ?? null);
    setEmbedModel(saved.embedding_model ?? '');
    await onChanged();
    return saved;
  }

  async function saveEmbeddingRoleOnly() {
    await action(tr('Salvataggio modello embedding', 'Saving embedding model'), async () => {
      await persistEmbeddingRole();
      setMessage(
        tr(
          'Profilo e modello embedding salvati nel workspace.',
          'Embedding profile and model saved to workspace defaults.',
        ),
      );
    });
  }

  function applyPipelineById(id: string) {
    setSelectedPipelineId(id);
    if (id === BUILT_IN_DEFAULT_PIPELINE_ID) {
      setParse(parseDefaults);
      setChunks(chunkDefaults);
      setCollection('replace');
      setQuickPrepareEmbeddings(true);
      setQuickEmbeddingsTouched(false);
      setLateChunkingMode('off');
      setPipelineName('');
      setPipelineDesc('');
      setMessage(
        tr(
          'Ripristinata la pipeline predefinita (RAG Ricerca Semantica).',
          'Restored default pipeline (Semantic Search RAG).',
        ),
      );
      return;
    }
    const found = pipelines.find(p => p.id === id);
    if (!found) return;
    setParse({ ...parseDefaults, ...found.parsing });
    setChunks({ ...chunkDefaults, ...found.chunking });
    setCollection(found.collection_mode);
    setQuickPrepareEmbeddings(found.prepare_embeddings);
    setQuickEmbeddingsTouched(true);
    setLateChunkingMode(found.late_chunking_mode);
    setPipelineName(found.name);
    setPipelineDesc(found.description);
    setMessage(
      tr(
        `Pipeline "${found.name}" caricata.`,
        `Loaded pipeline "${found.name}".`,
      ),
    );
  }

  async function handleSavePipeline(asNew: boolean) {
    const trimmed = pipelineName.trim();
    if (!trimmed) {
      setError(tr('Inserisci un nome per la pipeline.', 'Please enter a pipeline name.'));
      return;
    }
    setSavingPipeline(true);
    setError('');
    try {
      const saved = await saveIngestionPipeline({
        ...(asNew || selectedPipelineId === BUILT_IN_DEFAULT_PIPELINE_ID ? {} : { id: selectedPipelineId }),
        name: trimmed,
        description: pipelineDesc.trim(),
        parsing: parse,
        chunking: chunks,
        collection_mode: collection === 'append' ? 'append' : 'replace',
        prepare_embeddings: quickPrepareEmbeddings,
        late_chunking_mode: lateChunkingMode,
      });
      setPipelines(prev => [saved, ...prev.filter(p => p.id !== saved.id)]);
      setSelectedPipelineId(saved.id);
      setPipelineName(saved.name);
      setPipelineDesc(saved.description);
      setShowSavePipelineForm(false);
      setMessage(
        tr(
          `Pipeline "${saved.name}" salvata e pronta per il riutilizzo.`,
          `Pipeline "${saved.name}" saved and ready for reuse.`,
        ),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : tr('Errore salvataggio pipeline.', 'Failed to save pipeline.'));
    } finally {
      setSavingPipeline(false);
    }
  }

  async function handleDeletePipeline(id: string) {
    if (id === BUILT_IN_DEFAULT_PIPELINE_ID) return;
    setSavingPipeline(true);
    setError('');
    try {
      await deleteIngestionPipeline(id);
      setPipelines(prev => prev.filter(p => p.id !== id));
      setConfirmDeletePipelineId(null);
      applyPipelineById(BUILT_IN_DEFAULT_PIPELINE_ID);
      setShowSavePipelineForm(false);
      setMessage(tr('Pipeline eliminata.', 'Pipeline deleted.'));
    } catch (e) {
      setError(e instanceof Error ? e.message : tr('Errore eliminazione pipeline.', 'Failed to delete pipeline.'));
    } finally {
      setSavingPipeline(false);
    }
  }

  async function handleImportedJob(next: ImportJob, sourceType: 'upload' | 'url', effectiveIndexName?: string) {
    const activeParse = parse;
    const activeChunks = chunks;
    const requestedName =
      (effectiveIndexName ?? indexNameDraft).trim() ||
      (collection === 'append' ? (index?.name ?? '').trim() : '');
    setJob(next);
    setDocId('');
    setUnitIndex(0);
    if (!autoQuickIndex && selectedPipelineId === BUILT_IN_DEFAULT_PIPELINE_ID && 'parsing_config' in next) {
      setParse(next.parsing_config as Config);
    }
    if ('parsing_budget' in next) {
      const budget = next.parsing_budget as { max_calls: number; max_tokens: number };
      setMaxCalls(budget.max_calls);
      setMaxTokens(budget.max_tokens);
    }
    setJobs(await api<ImportJob[]>('/api/imports'));
    setPlan(null);
    setDirtyParse(true);
    if (sourceType === 'url') {
      setImportUrl('');
    }
    onClearInitialImport();
    if (!autoQuickIndex) {
      setIngestionMode('custom');
      setStep(prev => (prev === 'all' ? 'all' : 2));
      setMessage(
        sourceType === 'url'
          ? tr(
              'Snapshot HTML salvato. Configura il parser e controlla il piano prima di eseguirlo.',
              'HTML snapshot saved. Configure the parser and review the plan before running.',
            )
          : tr(
              'File caricati. Configura il parser e controlla il piano prima di eseguirlo.',
              'Files uploaded. Configure the parser and review the plan before running.',
            ),
      );
      return;
    }
    if (embedDirty && quickPrepareEmbeddings) {
      await persistEmbeddingRole();
    }

    type QuickIndexResult = {
      index_id: string;
      name?: string;
      documents: number;
      chunks: number;
      embeddings_prepared?: boolean;
      embedding_warning?: string | null;
    };
    const terminal = await startAndPollJob<QuickIndexResult>(
      `/api/imports/${next.id}/quick-index`,
      {
        collection_mode: collection,
        prepare_embeddings: quickPrepareEmbeddings,
        late_chunking_mode: lateChunkingMode,
        parsing: activeParse,
        chunking: activeChunks,
        ...(requestedName ? { index_name: requestedName } : {}),
      },
      { onUpdate: setActiveBgJob },
    );
    if (terminal.status === 'cancelled') {
      setMessage(tr('Indicizzazione rapida annullata.', 'Quick indexing cancelled.'));
      return;
    }
    const result = assertJobCompleted(
      terminal,
      tr('Indicizzazione rapida non completata.', 'Quick indexing failed.'),
    );
    const refreshed = await api<ImportJob>(`/api/imports/${next.id}`);
    setJob(refreshed);
    setDocId(refreshed.documents?.[0]?.id ?? '');
    setDirtyParse(false);
    setJobs(await api<ImportJob[]>('/api/imports'));
    await onChanged();
    await refreshIndexes();
    if (requestedName) setIndexNameDraft('');
    const embedNote = result.embeddings_prepared
      ? tr(' + embedding pronti', ' + embeddings ready')
      : result.embedding_warning
        ? tr(
            ` (embedding saltati: ${result.embedding_warning})`,
            ` (embeddings skipped: ${result.embedding_warning})`,
          )
        : '';
    setMessage(
      tr(
        `Pronto${result.name ? ` «${result.name}»` : ''}: ${result.documents} documenti, ${result.chunks} chunk indicizzati e attivi${embedNote}.`,
        `Ready${result.name ? ` «${result.name}»` : ''}: ${result.documents} documents, ${result.chunks} chunks indexed and active${embedNote}.`,
      ),
    );
  }

  async function runSemanticIndexJob() {
    await action('Embedding', async () => {
      if (embedDirty) {
        await persistEmbeddingRole();
      }
      const terminal = await startAndPollJob(
        '/api/semantic-index',
        {
          late_chunking_mode: lateChunkingMode,
          ...(embedProviderId ? { provider_id: embedProviderId } : {}),
          ...(embedModel.trim() ? { model: embedModel.trim() } : {}),
        },
        { onUpdate: setActiveBgJob },
      );
      if (terminal.status === 'cancelled') {
        setMessage(tr('Preparazione indice semantico annullata.', 'Semantic index preparation cancelled.'));
        return;
      }
      assertJobCompleted(terminal, tr('Preparazione indice semantico non completata.', 'Semantic index preparation failed.'));
      await onChanged();
      setMessage(
        tr(
          'Indice semantico pronto per ricerche dense e ibride.',
          'Semantic index ready for dense and hybrid search.',
        ),
      );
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
        const numericVal = Number(value);
        if (Number.isFinite(numericVal) && numericVal >= 8) {
          next.overlap = Math.max(0, Math.min(Number(next.overlap ?? 0), numericVal - 1));
          next.parent_tokens = Math.max(Number(next.parent_tokens ?? 1536), numericVal);
          next.semantic_min_tokens = Math.max(8, Math.min(Number(next.semantic_min_tokens ?? 64), numericVal));
        }
      }
      return next;
    });

  const doc = job?.documents?.find(d => d.id === docId) ?? job?.documents?.[0];
  const unit = doc?.units[unitIndex];
  const chunkingIndex = chunkingTarget?.source ?? index;
  const filteredIndexNames = (index?.names ?? []).filter(name =>
    matchesDocumentFilter(name, docFormat, docSearch),
  );

  const selectedPipeline = pipelines.find(p => p.id === selectedPipelineId) ?? null;
  const activePipelineSummary = summarizeIngestionPipeline(
    {
      parsing: parse,
      chunking: chunks,
      collection_mode: collection,
      prepare_embeddings: quickPrepareEmbeddings,
      late_chunking_mode: lateChunkingMode,
    },
    locale,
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
            {tr('Operazione in corso', 'Operation in progress')} ({busy}): {formatJobProgress(activeBgJob, locale)}
          </span>
          <button
            type="button"
            className="secondary-button"
            onClick={() =>
              cancelJob(activeBgJob.job_id).catch(e =>
                setError(e instanceof Error ? e.message : tr('Errore annullamento', 'Cancellation error')),
              )
            }
          >
            <Square size={13} />
            {tr('Annulla operazione', 'Cancel operation')}
          </button>
        </div>
      )}

      <div className="ingestion-mode-bar panel" role="tablist" aria-label={tr('Modalità ingestione RAG', 'RAG ingestion mode')}>
        <button
          type="button"
          role="tab"
          aria-selected={ingestionMode === 'default'}
          className={`ingestion-mode-btn ${ingestionMode === 'default' ? 'active' : ''}`}
          onClick={() => {
            setIngestionMode('default');
            setAutoQuickIndex(true);
            if (selectedPipelineId === BUILT_IN_DEFAULT_PIPELINE_ID) {
              setQuickPrepareEmbeddings(true);
            }
          }}
        >
          <Zap size={15} />
          {tr('Default · RAG Ricerca Semantica', 'Default · Semantic Search RAG')}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={ingestionMode === 'custom'}
          className={`ingestion-mode-btn ${ingestionMode === 'custom' ? 'active' : ''}`}
          onClick={() => setIngestionMode('custom')}
        >
          <SlidersHorizontal size={15} />
          {tr('Personalizza impostazioni', 'Customize settings')}
        </button>
      </div>

      {ingestionMode === 'default' && index && status?.semantic && !status.semantic.ready && (
        <div className="embeddings-missing-banner" role="status">
          <div className="embeddings-missing-copy">
            <AlertTriangle size={18} />
            <div>
              <strong>
                {tr(
                  'Mancano ancora gli embeddings per questo indice',
                  'Embeddings are still missing for this index',
                )}
              </strong>
              <p>
                {tr(
                  `L'indice «${index.name || `v.${index.id.slice(0, 8)}`}» (${index.chunks} chunk) non ha ancora gli embedding pronti: la ricerca semantica (dense / hybrid) non è attiva finché non li crei.`,
                  `Index «${index.name || `v.${index.id.slice(0, 8)}`}» (${index.chunks} chunks) does not have embeddings yet: semantic search (dense / hybrid) stays inactive until you create them.`,
                )}
              </p>
              {embedDisabledReason && (
                <small style={{ color: 'var(--warning-ink)' }}>{embedDisabledReason}</small>
              )}
            </div>
          </div>
          <div className="setup-actions" style={{ margin: 0 }}>
            {embedBudgetExceeded && (
              <button type="button" className="secondary-button" onClick={onGoToSettings}>
                {tr('Apri Impostazioni → Budget', 'Open Settings → Budget')}
              </button>
            )}
            <button
              type="button"
              className="primary-button"
              disabled={disabled || Boolean(embedDisabledReason)}
              title={embedDisabledReason || undefined}
              onClick={runSemanticIndexJob}
            >
              <Zap size={15} />
              {tr('Crea embeddings ora', 'Create embeddings now')}
            </button>
          </div>
        </div>
      )}

      {ingestionMode === 'default' && (
        <section className="corpus-panel panel ingestion-default-summary">
          <div className="panel-title">
            <div>
              <Zap size={17} />
              <h2>
                {selectedPipeline
                  ? selectedPipeline.name
                  : tr('Ingestione rapida · RAG Ricerca Semantica', 'Quick Ingestion · Semantic Search RAG')}
              </h2>
              <span className="tag">
                {selectedPipeline ? tr('Pipeline salvata', 'Saved pipeline') : tr('Predefinito', 'Default')}
              </span>
            </div>
            <div className="ingestion-default-controls">
              <label className="ingestion-pipeline-select-wrap">
                <span className="sr-only">{tr('Pipeline attiva', 'Active pipeline')}</span>
                <select
                  aria-label={tr('Pipeline di ingestione salvata', 'Saved ingestion pipeline')}
                  disabled={disabled || savingPipeline}
                  value={selectedPipelineId}
                  onChange={e => applyPipelineById(e.target.value)}
                >
                  <option value={BUILT_IN_DEFAULT_PIPELINE_ID}>
                    {tr('Default · RAG Ricerca Semantica', 'Default · Semantic Search RAG')}
                  </option>
                  {pipelines.map(p => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setIngestionMode('custom');
                  setStep(2);
                }}
              >
                <SlidersHorizontal size={14} />
                {tr('Personalizza', 'Customize')}
              </button>
              <button
                type="button"
                className="secondary-button"
                disabled={disabled || savingPipeline}
                onClick={() => setShowSavePipelineForm(prev => !prev)}
              >
                <BookmarkPlus size={14} />
                {tr('Salva come pipeline', 'Save as pipeline')}
              </button>
              {selectedPipeline && (
                confirmDeletePipelineId === selectedPipeline.id ? (
                  <>
                    <button
                      type="button"
                      className="studio-remove"
                      disabled={disabled || savingPipeline}
                      onClick={() => handleDeletePipeline(selectedPipeline.id)}
                    >
                      <Trash2 size={14} />
                      {tr('Conferma', 'Confirm')}
                    </button>
                    <button
                      type="button"
                      className="text-button"
                      disabled={savingPipeline}
                      onClick={() => setConfirmDeletePipelineId(null)}
                    >
                      {tr('Annulla', 'Cancel')}
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={disabled || savingPipeline}
                    aria-label={tr('Elimina pipeline selezionata', 'Delete selected pipeline')}
                    onClick={() => setConfirmDeletePipelineId(selectedPipeline.id)}
                  >
                    <Trash2 size={14} />
                    {tr('Elimina', 'Delete')}
                  </button>
                )
              )}
            </div>
          </div>
          {selectedPipeline?.description && (
            <p className="chunk-note" style={{ margin: '0 22px 4px' }}>
              {selectedPipeline.description}
            </p>
          )}
          {showSavePipelineForm && (
            <div className="ingestion-pipeline-save-form" style={{ margin: '12px 22px 0' }}>
              <label>
                {tr('Nome pipeline', 'Pipeline name')}
                <input
                  type="text"
                  maxLength={120}
                  placeholder={tr('es. Contratti PDF + Recursive 512', 'e.g. PDF Contracts + Recursive 512')}
                  value={pipelineName}
                  disabled={savingPipeline}
                  onChange={e => setPipelineName(e.target.value)}
                />
              </label>
              <label>
                {tr('Descrizione (opzionale)', 'Description (optional)')}
                <input
                  type="text"
                  maxLength={500}
                  placeholder={tr('Note su parsing o chunking…', 'Notes on parsing or chunking…')}
                  value={pipelineDesc}
                  disabled={savingPipeline}
                  onChange={e => setPipelineDesc(e.target.value)}
                />
              </label>
              <div className="setup-actions" style={{ margin: 0 }}>
                <button
                  type="button"
                  className="primary-button"
                  disabled={savingPipeline || !pipelineName.trim()}
                  onClick={() => handleSavePipeline(true)}
                >
                  <Save size={14} />
                  {tr('Salva nuova', 'Save new')}
                </button>
                {selectedPipeline && (
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={savingPipeline || !pipelineName.trim()}
                    onClick={() => handleSavePipeline(false)}
                  >
                    {tr('Aggiorna selezionata', 'Update selected')}
                  </button>
                )}
                <button
                  type="button"
                  className="text-button"
                  disabled={savingPipeline}
                  onClick={() => setShowSavePipelineForm(false)}
                >
                  {tr('Annulla', 'Cancel')}
                </button>
              </div>
            </div>
          )}
          <div className="ingestion-default-grid">
            <div className="ingestion-default-item">
              <span className="tiny-label">{tr('Strategia RAG', 'RAG Strategy')}</span>
              <strong>{activePipelineSummary.ragStrategy}</strong>
            </div>
            <div className="ingestion-default-item">
              <span className="tiny-label">{tr('Chunking', 'Chunking')}</span>
              <strong>{activePipelineSummary.chunking}</strong>
            </div>
            <div className="ingestion-default-item">
              <span className="tiny-label">{tr('Parsing documenti', 'Document Parsing')}</span>
              <strong>{activePipelineSummary.parsing}</strong>
            </div>
            <div className="ingestion-default-item">
              <span className="tiny-label">{tr('Indicizzazione', 'Indexing')}</span>
              <strong>{activePipelineSummary.indexing}</strong>
            </div>
          </div>
        </section>
      )}

      {ingestionMode === 'custom' && (
      <section className="panel ingestion-pipeline-bar">
        <div className="ingestion-pipeline-row">
          <label className="ingestion-pipeline-select-wrap">
            <span className="tiny-label">{tr('Pipeline riutilizzabili', 'Reusable pipelines')}</span>
            <select
              aria-label={tr('Pipeline di ingestione salvata', 'Saved ingestion pipeline')}
              disabled={disabled || savingPipeline}
              value={selectedPipelineId}
              onChange={e => applyPipelineById(e.target.value)}
            >
              <option value={BUILT_IN_DEFAULT_PIPELINE_ID}>
                {tr('Default · RAG Ricerca Semantica', 'Default · Semantic Search RAG')}
              </option>
              {pipelines.map(p => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <div className="setup-actions" style={{ margin: 0 }}>
            <button
              type="button"
              className="secondary-button"
              disabled={disabled || savingPipeline}
              onClick={() => setShowSavePipelineForm(prev => !prev)}
            >
              <BookmarkPlus size={14} />
              {tr('Salva pipeline', 'Save pipeline')}
            </button>
            {selectedPipeline && (
              <button
                type="button"
                className="secondary-button"
                disabled={disabled || savingPipeline}
                aria-label={tr('Elimina pipeline selezionata', 'Delete selected pipeline')}
                onClick={() => handleDeletePipeline(selectedPipeline.id)}
              >
                <Trash2 size={14} />
                {tr('Elimina', 'Delete')}
              </button>
            )}
          </div>
        </div>
        {showSavePipelineForm && (
          <div className="ingestion-pipeline-save-form">
            <label>
              {tr('Nome pipeline', 'Pipeline name')}
              <input
                type="text"
                maxLength={120}
                placeholder={tr('es. Contratti PDF + Recursive 512', 'e.g. PDF Contracts + Recursive 512')}
                value={pipelineName}
                disabled={savingPipeline}
                onChange={e => setPipelineName(e.target.value)}
              />
            </label>
            <label>
              {tr('Descrizione (opzionale)', 'Description (optional)')}
              <input
                type="text"
                maxLength={500}
                placeholder={tr('Note su parsing o chunking…', 'Notes on parsing or chunking…')}
                value={pipelineDesc}
                disabled={savingPipeline}
                onChange={e => setPipelineDesc(e.target.value)}
              />
            </label>
            <div className="setup-actions" style={{ margin: 0 }}>
              <button
                type="button"
                className="primary-button"
                disabled={savingPipeline || !pipelineName.trim()}
                onClick={() => handleSavePipeline(true)}
              >
                <Save size={14} />
                {tr('Salva nuova', 'Save new')}
              </button>
              {selectedPipeline && (
                <button
                  type="button"
                  className="secondary-button"
                  disabled={savingPipeline || !pipelineName.trim()}
                  onClick={() => handleSavePipeline(false)}
                >
                  {tr('Aggiorna selezionata', 'Update selected')}
                </button>
              )}
              <button
                type="button"
                className="text-button"
                disabled={savingPipeline}
                onClick={() => setShowSavePipelineForm(false)}
              >
                {tr('Annulla', 'Cancel')}
              </button>
            </div>
          </div>
        )}
      </section>
      )}

      {ingestionMode === 'custom' && (
      <nav className="ingestion-stepper" aria-label={tr('Fasi preparazione corpus', 'Corpus setup steps')}>
        <div className="ingestion-stepper-list" role="tablist" aria-label={tr('Step ingestion', 'Ingestion steps')}>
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
      )}

      {showStep(4) && (
      <section className="corpus-panel panel" style={ingestionMode === 'default' ? { order: 2 } : undefined}>
        <div className="panel-title">
          <div>
            <Database size={17} />
            <h2>
              {index?.name
                ? `${index.name} · ${tr('Indice attivo & Embedding', 'Active Index & Embeddings')}`
                : tr('Indice attivo & Embedding', 'Active Index & Embeddings')}
            </h2>
            <span className="tag">
              {index?.documents ?? 0} {tr('documenti', 'documents')} · {index?.chunks ?? 0} {tr('chunk', 'chunks')}
            </span>
          </div>
          {index && (
            <span className="tiny-label">
              {chunkingLabel(index.chunk_config.strategy, locale)} · v.{index.id.slice(0, 8)}
            </span>
          )}
        </div>

        {indexVersions.length > 0 && (
          <div className="ingestion-index-switcher">
            <label>
              <span className="tiny-label">{tr('Indici / Dataset Multi-RAG nel workspace', 'Multi-RAG Indexes / Datasets in workspace')}</span>
              <select
                aria-label={tr('Indice attivo del workspace', 'Active workspace index')}
                disabled={disabled}
                value={index?.id ?? ''}
                onChange={e => void handleActivateIndex(e.target.value)}
              >
                {indexVersions.map(v => (
                  <option key={v.id} value={v.id}>
                    {v.name ? `${v.name} · ` : ''}
                    {chunkingLabel(v.config.strategy, locale)} · {v.documents} doc · {v.chunks} chunk · v.{v.id.slice(0, 8)}
                  </option>
                ))}
              </select>
            </label>
            {index && !renamingIndex && !confirmDeleteIndex && (
              <>
                <button
                  type="button"
                  className="secondary-button"
                  disabled={disabled}
                  onClick={() => {
                    setCollection('append');
                    if (ingestionMode === 'custom') setStep(1);
                    setMessage(
                      tr(
                        `Modalità «Aggiungi a ${index.name || `v.${index.id.slice(0, 8)}`}» attivata: carica i nuovi file o la cartella qui sopra.`,
                        `«Append to ${index.name || `v.${index.id.slice(0, 8)}`}» mode enabled: upload new files or a folder above.`,
                      ),
                    );
                    sourcesSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                  }}
                >
                  <FileUp size={14} />
                  {tr('Aggiungi file a questo indice', 'Add files to this index')}
                </button>
                <button
                  type="button"
                  className="secondary-button"
                  disabled={disabled}
                  onClick={() => {
                    setRenameIndexValue(index.name ?? '');
                    setRenamingIndex(true);
                    setConfirmDeleteIndex(false);
                    setIndexDeleteError('');
                  }}
                >
                  <Pencil size={14} />
                  {index.name ? tr('Rinomina indice', 'Rename index') : tr('Dai un nome', 'Name index')}
                </button>
                <button
                  type="button"
                  className="studio-remove"
                  disabled={disabled}
                  aria-label={tr('Elimina indice attivo', 'Delete active index')}
                  onClick={() => {
                    setConfirmDeleteIndex(true);
                    setRenamingIndex(false);
                    setIndexDeleteError('');
                  }}
                >
                  <Trash2 size={14} />
                  {tr('Elimina indice', 'Delete index')}
                </button>
              </>
            )}
            {index && confirmDeleteIndex && (
              <div className="ingestion-index-rename-inline" role="group" aria-label={tr('Conferma eliminazione indice', 'Confirm delete index')}>
                <small>{tr(`Eliminare «${index.name || `v.${index.id.slice(0, 8)}`}»?`, `Delete «${index.name || `v.${index.id.slice(0, 8)}`}»?`)}</small>
                <button
                  type="button"
                  className="studio-remove"
                  disabled={disabled}
                  onClick={() => void handleDeleteActiveIndex(false)}
                >
                  <Trash2 size={13} />
                  {tr('Conferma', 'Confirm')}
                </button>
                <button
                  type="button"
                  className="text-button"
                  disabled={disabled}
                  onClick={() => {
                    setConfirmDeleteIndex(false);
                    setIndexDeleteError('');
                  }}
                >
                  {tr('Annulla', 'Cancel')}
                </button>
              </div>
            )}
            {index && indexDeleteError && (
              <div className="ingestion-index-delete-error" role="alert">
                <span>{indexDeleteError}</span>
                <button
                  type="button"
                  className="studio-remove"
                  disabled={disabled}
                  onClick={() => void handleDeleteActiveIndex(true)}
                >
                  <Trash2 size={13} />
                  {tr('Elimina comunque', 'Force delete')}
                </button>
              </div>
            )}
            {index && renamingIndex && (
              <div className="ingestion-index-rename-inline">
                <input
                  type="text"
                  maxLength={120}
                  disabled={disabled}
                  placeholder={tr('es. Contratti PDF, Docs FastAPI…', 'e.g. PDF Contracts, FastAPI Docs…')}
                  value={renameIndexValue}
                  onChange={e => setRenameIndexValue(e.target.value)}
                />
                <button
                  type="button"
                  className="primary-button"
                  disabled={disabled}
                  onClick={() => void handleRenameActiveIndex()}
                >
                  <Save size={13} />
                  {tr('Salva nome', 'Save name')}
                </button>
                <button
                  type="button"
                  className="text-button"
                  disabled={disabled}
                  onClick={() => setRenamingIndex(false)}
                >
                  {tr('Annulla', 'Cancel')}
                </button>
              </div>
            )}
          </div>
        )}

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
                      : tr('Mancano ancora gli embeddings · Clicca per embeddare', 'Embeddings missing · Click to embed')}
                  </strong>
                  <small>
                    {status?.semantic?.ready
                      ? `${status.semantic.model} · ${status.semantic.dimensions ?? 'auto'} ${tr('dimensioni', 'dims')} · ${effectiveEmbedProfile?.name ?? 'Provider AI'}${status.semantic.late_chunking_mode && status.semantic.late_chunking_mode !== 'off' ? ` · Late Chunking (${status.semantic.late_chunking_mode})` : ''}`
                      : `${status?.semantic?.cached_chunks ?? 0}/${index.chunks} ${tr('chunk in cache · fino a', 'cached chunks · up to')} ${status?.semantic?.calls ?? '—'} ${tr('chiamate · stima', 'calls · est.')} ${money(status?.semantic?.cost_upper_bound_estimate_usd)} USD · ${effectiveEmbedProfile?.capabilities?.late_chunking ? tr('profilo compatibile late_chunking', 'late_chunking supported') : tr('late_chunking non dichiarato dal profilo', 'late_chunking not advertised')}`}
                  </small>
                </span>
              </div>
              {(!status?.semantic?.ready ||
                lateChunkingMode !== (status?.semantic?.late_chunking_mode ?? 'off') ||
                embedDirty) && (
                <button
                  className={status?.semantic?.ready ? 'secondary-button' : 'primary-button'}
                  type="button"
                  disabled={disabled || Boolean(embedDisabledReason)}
                  title={embedDisabledReason || undefined}
                  onClick={runSemanticIndexJob}
                >
                  <Zap size={14} />
                  {status?.semantic?.ready
                    ? tr('Aggiorna embedding', 'Update embeddings')
                    : tr('Crea embeddings ora', 'Create embeddings now')}
                </button>
              )}
            </div>
          </div>
          {embedDisabledReason && !lateCheck.warning && (
            <p role="status" className="chunk-note" style={{ color: 'var(--warning-ink)', marginTop: '8px' }}>
              {embedDisabledReason}
            </p>
          )}
          <div className="setup-grid" style={{ marginTop: '12px' }}>
            <label>
              {tr('Profilo provider embedding', 'Embedding provider profile')}
              <select
                aria-label={tr('Profilo embedding Step 4', 'Step 4 embedding profile')}
                disabled={disabled}
                value={embedProviderId ?? ''}
                onChange={e => {
                  const nextPid = e.target.value || null;
                  setEmbedProviderId(nextPid);
                  const chosen = providerProfiles.find(p => p.id === (nextPid ?? 'openrouter'));
                  const suggested = chosen?.models_cache?.find(m => m.capabilities?.embeddings)?.id ?? '';
                  if (!embedModel.trim() || nextPid !== roleDefaults?.embedding_provider_id) {
                    setEmbedModel(suggested);
                  }
                }}
              >
                <option value="">{tr('OpenRouter (predefinito)', 'OpenRouter (default)')}</option>
                {providerProfiles
                  .filter(p => p.id !== 'openrouter')
                  .map(p => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.kind})
                    </option>
                  ))}
              </select>
            </label>
            <label>
              {tr('Modello embedding', 'Embedding model')}
              <input
                aria-label={tr('Modello embedding Step 4', 'Step 4 embedding model')}
                disabled={disabled}
                list="step4-embedding-models"
                value={embedModel}
                placeholder={
                  effectiveEmbedProfile?.kind === 'openrouter'
                    ? 'qwen/qwen3-embedding-8b'
                    : tr('es. nomic-embed-text', 'e.g. nomic-embed-text')
                }
                onChange={e => setEmbedModel(e.target.value)}
              />
              <datalist id="step4-embedding-models">
                {(effectiveEmbedProfile?.models_cache ?? [])
                  .filter(m => m.capabilities?.embeddings || !m.capabilities)
                  .map(m => (
                    <option key={m.id} value={m.id} />
                  ))}
                {effectiveEmbedProfile?.kind !== 'openrouter' && (
                  <>
                    <option value="nomic-embed-text" />
                    <option value="bge-m3" />
                    <option value="mxbai-embed-large" />
                  </>
                )}
              </datalist>
            </label>
            {ingestionMode === 'custom' && (
              <label>
                Late Chunking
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
            )}
            <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: '6px' }}>
              <span className="tiny-label">{tr('DIAGNOSTICA PROFILO EMBEDDING', 'EMBEDDING PROFILE DIAGNOSTICS')}</span>
              <small>
                {effectiveEmbedProfile
                  ? `${effectiveEmbedProfile.name} (${effectiveEmbedProfile.kind}) · ${embedReady ? tr('pronto', 'ready') : tr('chiave richiesta', 'key required')} · late_chunking=${effectiveEmbedProfile.capabilities?.late_chunking ? tr('sì', 'yes') : 'no'}`
                  : tr('Profilo Provider AI predefinito', 'Default AI Provider profile')}{' '}
                · {tr('locale ML', 'local ML')}: {status?.semantic?.local_ml_available ? tr('installato', 'installed') : tr('.[local-ml] non installato', '.[local-ml] not installed')}
              </small>
              {embedDirty && (
                <div>
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={disabled}
                    onClick={saveEmbeddingRoleOnly}
                  >
                    <Check size={14} />
                    {tr('Applica modello embedding', 'Apply embedding model')}
                  </button>
                </div>
              )}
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
              {ingestionMode === 'default'
                ? tr(
                    'Nessun indice attivo nel workspace. Carica i tuoi file o importa un URL qui sopra per creare il primo indice semantico, oppure configura i provider nelle Impostazioni.',
                    'No active index in this workspace. Upload your files or import a URL above to build your first semantic index, or configure AI Providers in Settings.',
                  )
                : tr(
                    'Nessun indice attivo nel workspace. Carica le tue fonti nello Step 1 per eseguire parsing, chunking e creare il primo indice, oppure configura i provider nelle Impostazioni.',
                    'No active index in this workspace. Upload your sources in Step 1 to parse, chunk, and build your first index, or configure AI Providers in Settings.',
                  )}
            </p>
            <div className="setup-actions">
              {ingestionMode === 'custom' && (
                <button type="button" className="primary-button" onClick={() => setStep(1)}>
                  {tr('Vai allo Step 1 · Sorgenti', 'Go to Step 1 · Sources')}
                </button>
              )}
              <button type="button" className="secondary-button" onClick={onGoToSettings}>
                {tr('Apri Impostazioni', 'Open Settings')}
              </button>
            </div>
          </div>
        )}
      </section>
      )}

      {showStep(1) && (
      <section className="corpus-panel panel" ref={sourcesSectionRef} style={ingestionMode === 'default' ? { order: 1 } : undefined}>
        <div className="panel-title">
          <div>
            <FileUp size={17} />
            <h2>
              {ingestionMode === 'custom'
                ? tr('1 / Sorgenti File/URL & Corpus', '1 / File/URL Sources & Corpus')
                : tr('Sorgenti File/URL & Corpus', 'File/URL Sources & Corpus')}
            </h2>
            <span className="tag">{index?.documents ?? 0} {tr('indicizzati', 'indexed')}</span>
          </div>
        </div>
        <div style={{ padding: '16px 22px' }}>
          <p className="chunk-note" style={{ marginTop: 0 }}>
            {tr(
              'PDF, Markdown, Office (DOCX, XLSX, CSV, PPTX), HTML e immagini PNG/JPEG/WebP allegate · 20 MiB per file · fino a 100 file (anche caricando un’intera cartella). Il caricamento conserva gli originali e non chiama modelli.',
              'PDF, Markdown, Office (DOCX, XLSX, CSV, PPTX), HTML, and attached PNG/JPEG/WebP images · 20 MiB/file · up to 100 files (single files or an entire folder). Uploads preserve originals without LLM calls.',
            )}
          </p>
          <div className="setup-actions" style={{ marginTop: '10px', flexWrap: 'wrap', gap: '12px' }}>
            <label style={{ flex: '1 1 240px' }}>
              {tr('Destinazione caricamento', 'Upload target')}
              <select
                aria-label={tr('Destinazione caricamento', 'Upload target')}
                disabled={disabled}
                value={index ? collection : 'replace'}
                onChange={e => setCollection(e.target.value)}
              >
                <option value="replace">
                  {tr('Crea nuovo indice / dataset', 'Create new index / dataset')}
                </option>
                <option value="append" disabled={!index}>
                  {index
                    ? tr(
                        `Aggiungi a indice attivo${index.name ? ` («${index.name}»)` : ` (v.${index.id.slice(0, 8)})`}`,
                        `Append to active index${index.name ? ` («${index.name}»)` : ` (v.${index.id.slice(0, 8)})`}`,
                      )
                    : tr('Aggiungi a indice attivo (nessun indice presente)', 'Append to active index (no index yet)')}
                </option>
              </select>
            </label>
            <label style={{ flex: '1 1 240px' }}>
              {tr('Nome indice / dataset (opzionale)', 'Index / dataset name (optional)')}
              <input
                type="text"
                maxLength={120}
                disabled={disabled}
                placeholder={
                  collection === 'append' && index?.name
                    ? index.name
                    : tr('es. Contratti PDF, Docs FastAPI…', 'e.g. PDF Contracts, FastAPI Docs…')
                }
                value={indexNameDraft}
                onChange={e => setIndexNameDraft(e.target.value)}
              />
            </label>
          </div>
          <div className="setup-actions" style={{ marginTop: '10px', flexWrap: 'wrap', gap: '12px' }}>
            <label className="studio-checkbox">
              <input
                type="checkbox"
                aria-label={tr('Indicizzazione automatica rapida', 'Fast auto-indexing')}
                disabled={disabled}
                checked={autoQuickIndex}
                onChange={e => setAutoQuickIndex(e.target.checked)}
              />
              {tr(
                'Usa impostazioni predefinite e indicizza subito al caricamento',
                'Auto-index with workspace defaults on upload',
              )}
            </label>
            {autoQuickIndex && (
              <label className="studio-checkbox">
                <input
                  type="checkbox"
                  aria-label={tr('Prepara anche embedding al caricamento', 'Also prepare embeddings on upload')}
                  disabled={disabled}
                  checked={quickPrepareEmbeddings}
                  onChange={e => {
                    setQuickEmbeddingsTouched(true);
                    setQuickPrepareEmbeddings(e.target.checked);
                  }}
                />
                {tr(
                  'Prepara anche gli embedding',
                  'Also prepare embeddings',
                )}
                {effectiveEmbedProfile && effectiveEmbedProfile.kind !== 'openrouter'
                  ? tr(' (locale · $0)', ' (local · $0)')
                  : tr(' (provider remoto)', ' (remote provider)')}
              </label>
            )}
          </div>
          <div className="setup-actions" style={{ marginTop: '12px' }}>
            <label className="secondary-button setup-upload">
              <FileUp size={15} />
              {tr('Carica documenti', 'Upload documents')}
              <input
                aria-label={tr('Carica documenti', 'Upload documents')}
                type="file"
                accept=".pdf,.md,.docx,.xlsx,.csv,.pptx,.html,.htm,.png,.jpg,.jpeg,.webp"
                multiple
                disabled={disabled}
                onChange={e => {
                  const files = Array.from(e.target.files ?? []);
                  if (!files.length) return;
                  const form = new FormData();
                  files.forEach(f => form.append('files', f));
                  action(autoQuickIndex ? 'Quick Index' : 'Upload', async () => {
                    const next = await api<ImportJob>('/api/documents/upload', form);
                    await handleImportedJob(next, 'upload');
                  });
                  e.target.value = '';
                }}
              />
            </label>
            <label className="secondary-button setup-upload">
              <FolderUp size={15} />
              {tr('Carica cartella', 'Upload folder')}
              <input
                ref={el => {
                  folderInputRef.current = el;
                  if (el) el.setAttribute('webkitdirectory', '');
                }}
                aria-label={tr('Carica cartella documenti', 'Upload document folder')}
                type="file"
                multiple
                disabled={disabled}
                onChange={e => {
                  const files = Array.from(e.target.files ?? []);
                  e.target.value = '';
                  if (!files.length) return;
                  const { entries, skippedCount, folderName } = prepareFolderUpload(files);
                  if (!entries.length) {
                    setError(
                      tr(
                        'Nessun file supportato trovato nella cartella selezionata.',
                        'No supported document files found in the selected folder.',
                      ),
                    );
                    return;
                  }
                  if (entries.length > 100) {
                    setError(
                      tr(
                        `La cartella contiene ${entries.length} file supportati (massimo 100 per caricamento).`,
                        `Folder contains ${entries.length} supported files (max 100 per upload).`,
                      ),
                    );
                    return;
                  }
                  const trimmedFolder = folderName.slice(0, 120);
                  const effectiveName =
                    collection === 'append'
                      ? indexNameDraft.trim()
                      : indexNameDraft.trim() || trimmedFolder;
                  if (collection !== 'append' && !indexNameDraft.trim() && trimmedFolder) {
                    setIndexNameDraft(trimmedFolder);
                  }
                  const form = new FormData();
                  entries.forEach(entry => form.append('files', entry.file, entry.relativePath));
                  action(autoQuickIndex ? 'Quick Index' : 'Upload', async () => {
                    const next = await api<ImportJob>('/api/documents/upload', form);
                    await handleImportedJob(next, 'upload', effectiveName);
                    if (skippedCount > 0) {
                      setMessage(prev =>
                        `${prev} ${tr(
                          `(${skippedCount} file non supportati ignorati dalla cartella.)`,
                          `(${skippedCount} unsupported files skipped from folder.)`,
                        )}`.trim(),
                      );
                    }
                  });
                }}
              />
            </label>
            <label>
              {tr('Importazioni', 'Imports')}
              <select
                aria-label={tr('Importazioni documenti', 'Document imports')}
                value={job?.id ?? ''}
                disabled={disabled}
                onChange={e => {
                  chooseJob(e.target.value);
                  if (e.target.value && ingestionMode === 'custom') {
                    setStep(prev => (prev === 'all' ? 'all' : 2));
                  }
                }}
              >
                <option value="">{tr('Scegli un caricamento', 'Choose an upload')}</option>
                {jobs.map(j => {
                  const summaryNames =
                    j.files.length > 2
                      ? `${j.files[0].name} +${j.files.length - 1} ${tr('file', 'files')}`
                      : j.files.map(f => f.name).join(', ');
                  return (
                    <option key={j.id} value={j.id}>
                      {summaryNames} · {j.status}
                    </option>
                  );
                })}
              </select>
            </label>
            {job && (
              <button
                type="button"
                className="primary-button"
                disabled={disabled}
                onClick={() => void runQuickIndexExistingImport(job)}
              >
                <Zap size={14} />
                {collection === 'append' && index
                  ? tr('Aggiungi all’indice attivo', 'Append to active index')
                  : tr('Indicizza selezione', 'Index selected')}
              </button>
            )}
          </div>
          <div className="setup-actions" style={{ marginTop: '10px' }}>
            <label style={{ flex: '1 1 260px' }}>
              {tr('Importa da URL pubblico (snapshot HTML anti-SSRF)', 'Import from public URL (SSRF-safe HTML snapshot)')}
              <input
                aria-label={tr('URL pagina da importare', 'Page URL to import')}
                type="url"
                placeholder="https://docs.example.com/guide.html"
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
                action(autoQuickIndex ? 'Quick Index URL' : 'Import URL', async () => {
                  const next = await api<ImportJob>('/api/imports/from-url', { url: targetUrl });
                  await handleImportedJob(next, 'url');
                });
              }}
            >
              <Globe size={15} />
              {tr('Importa da URL', 'Import from URL')}
            </button>
          </div>
          {index ? (
            <details className="setup-details" style={{ marginTop: '16px' }}>
              <summary>
                {tr(
                  `Documenti indicizzati (${index.documents}) · Cerca e ispeziona`,
                  `Indexed documents (${index.documents}) · Search & inspect`,
                )}
              </summary>
              <div className="compact-filter-bar" style={{ marginTop: '14px' }}>
                <label className="searchable-picker-search">
                  <Search size={15} />
                  <input
                    aria-label={tr('Cerca nel corpus', 'Search corpus')}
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
                      aria-label={tr(`Modifica parsing ${name}`, `Edit parsing ${name}`)}
                      onClick={() => editParsing(name)}
                    >
                      {tr('Modifica parsing · OCR, tabelle e immagini', 'Edit parsing · OCR, tables & images')}
                    </button>
                  </div>
                ))}
              </div>
            </details>
          ) : ingestionMode === 'custom' ? (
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
          ) : null}
          {ingestionMode === 'custom' && step !== 'all' && (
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
          <summary>{tr('Predefiniti di parsing del workspace', 'Workspace parsing defaults')}</summary>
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
                  action(tr('Caricamento predefiniti', 'Loading defaults'), async () => {
                    const saved = await api<ParsingDefaults>('/api/parsing-defaults');
                    setParse(saved.config);
                    setMaxCalls(saved.max_calls);
                    setMaxTokens(saved.max_tokens);
                    setPlan(null);
                    setDirtyParse(true);
                    setMessage(
                      tr(
                        'Predefiniti salvati applicati a questa importazione. Calcola il piano ed esegui il parsing per usarli.',
                        'Saved defaults applied to this import. Compute plan and run parsing to use them.',
                      ),
                    );
                  })
                }
              >
                {tr('Usa predefiniti salvati per questa importazione', 'Apply saved defaults to this import')}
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
                {tr('Chiudi importazione', 'Close import')}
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
              <summary>{tr('Opzioni avanzate budget parsing', 'Advanced parsing budget options')}</summary>
              <div className="setup-grid">
                <label>
                  {tr('Massimo chiamate parsing', 'Max parsing calls')}
                  <input
                    aria-label={tr('Massimo chiamate parsing', 'Max parsing calls')}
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
                  {tr('Budget token stimati parsing', 'Estimated parsing token budget')}
                  <input
                    aria-label={tr('Budget token stimati parsing', 'Estimated parsing token budget')}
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
                  action(tr('Piano', 'Plan'), async () =>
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
                  {tr('Fino a', 'Up to')} {plan.max_api_calls} {tr('chiamate', 'calls')} ·{' '}
                  {plan.estimated_tokens.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US')} {tr('token stimati', 'estimated tokens')} ·{' '}
                  {plan.within_budget ? tr('entro il cap', 'within cap') : tr('cap superato', 'cap exceeded')}
                </strong>
                {plan.files.map(f => (
                  <p key={f.name}>
                    {f.name}: {f.pages} {tr('pagine', 'pages')} · {f.tables} {tr('tabelle', 'tables')} · {f.images} {tr('figure', 'figures')}
                    {f.warnings.length ? ` · ${f.warnings.join('; ')}` : ''}
                  </p>
                ))}
                <small>
                  {tr(
                    'Il riuso della cache può ridurre le chiamate. Consumi e costi effettivi sono registrati; motori PDF e modelli possono avere tariffe diverse.',
                    'Cache hits may reduce actual calls. Reported usage and costs depend on selected PDF engines and models.',
                  )}
                </small>
              </div>
            )}
            {job.error && <p className="setup-error">{job.error}</p>}
            {doc && (
              <div className="setup-preview">
                <div className="setup-grid">
                  <label>
                    {tr('Documento in anteprima', 'Preview document')}
                    <select
                      aria-label={tr('Documento in anteprima', 'Preview document')}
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
                    {tr('Elemento estratto', 'Extracted element')}
                    <select
                      aria-label={tr('Elemento estratto', 'Extracted element')}
                      value={unitIndex}
                      onChange={e => setUnitIndex(Number(e.target.value))}
                    >
                      {doc.units.map((u, i) => (
                        <option key={i} value={i}>
                          {i + 1} · {tr('pag.', 'p.')} {u.page ?? '—'} · {u.section ?? tr('Testo', 'Text')} ·{' '}
                          {u.metadata?.evidence_type ?? tr('estratto', 'snippet')}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                {unit?.metadata.image_artifact && (
                  <img
                    src={`/api/assets/${unit.metadata.image_artifact}`}
                    alt={tr('Regione originale della pagina', 'Original page region')}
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
                  <summary>{tr('Copertura e provenienza del parsing', 'Parsing coverage & provenance')}</summary>
                  <pre>
                    {JSON.stringify(
                      {
                        ...doc.parse_report,
                        ...(locale === 'it'
                          ? {
                              elemento: unit?.metadata,
                              chiamate: job.pipeline,
                              storico_parsing: job.parsing_runs,
                            }
                          : {
                              element: unit?.metadata,
                              calls: job.pipeline,
                              parsing_history: job.parsing_runs,
                            }),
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
                {job.pipeline.requests_attempted} {tr('richieste API', 'API calls')} · {tr('costo riportato', 'reported cost')}:{' '}
                {job.pipeline.cost_reported_usd == null
                  ? tr('non disponibile', 'unavailable')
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
            <span className="eyebrow">{tr('03 / CREA L’INDICE DALL\'IMPORTAZIONE', '03 / BUILD INDEX FROM IMPORT')}</span>
            <div className="setup-grid">
              {selectField(
                chunks,
                setChunk,
                'strategy',
                tr('Chunking dei documenti caricati', 'Uploaded document chunking'),
                getStrategies(locale),
              )}
              {numberField(
                chunks,
                setChunk,
                'max_tokens',
                tr('Token massimi chunk caricati', 'Max chunk tokens'),
                8,
                8192,
              )}
              {!['semantic', 'sentence_window'].includes(String(chunks.strategy)) &&
                numberField(
                  chunks,
                  setChunk,
                  'overlap',
                  tr('Overlap chunk caricati', 'Chunk overlap'),
                  0,
                  Math.max(0, Number(chunks.max_tokens) - 1),
                )}
              <label>
                {tr('Destinazione documenti', 'Document target')}
                <select
                  aria-label={tr('Destinazione documenti', 'Document target')}
                  disabled={disabled}
                  value={collection}
                  onChange={e => setCollection(e.target.value)}
                >
                  <option value="replace">
                    {tr('Nuova raccolta · conserva gli indici precedenti', 'New collection · keep previous indexes')}
                  </option>
                  <option value="append">
                    {tr('Aggiungi all’indice attivo · sostituisci file omonimi', 'Append to active index · replace matching filenames')}
                  </option>
                </select>
              </label>
            </div>
            <details
              className="advanced-drawer"
              open={chunks.strategy !== 'tokens' || String(chunks.contextual_mode ?? 'none') !== 'none'}
            >
              <summary>{tr('Opzioni avanzate chunking importazione', 'Advanced import chunking options')}</summary>
              <div className="setup-grid">
                {['parent_child', 'sentence_window'].includes(String(chunks.strategy)) &&
                  numberField(
                    chunks,
                    setChunk,
                    'parent_tokens',
                    chunks.strategy === 'parent_child'
                      ? tr('Token massimi parent caricati', 'Max parent tokens')
                      : tr('Token massimi finestra caricati', 'Max window tokens'),
                    64,
                    16384,
                  )}
                {chunks.strategy === 'sentence_window' &&
                  numberField(
                    chunks,
                    setChunk,
                    'window_sentences',
                    tr('Frasi vicine dei documenti caricati', 'Neighbor sentences'),
                    0,
                    5,
                  )}
                {chunks.strategy === 'characters' &&
                  numberField(
                    chunks,
                    setChunk,
                    'character_size',
                    tr('Caratteri per chunk caricati', 'Characters per chunk'),
                    32,
                    16000,
                  )}
                {chunks.strategy === 'semantic' && (
                  <>
                    {numberField(
                      chunks,
                      setChunk,
                      'semantic_threshold',
                      tr('Soglia semantica documenti caricati', 'Semantic threshold'),
                      0,
                      2,
                      0.01,
                    )}
                    {numberField(
                      chunks,
                      setChunk,
                      'semantic_min_tokens',
                      tr('Token minimi semantici caricati', 'Min semantic tokens'),
                      8,
                      Number(chunks.max_tokens),
                    )}
                    {numberField(
                      chunks,
                      setChunk,
                      'semantic_buffer',
                      tr('Gruppi vicini per embedding caricati', 'Embedding neighbor buffer'),
                      0,
                      2,
                    )}
                    <label>
                      {tr('Massimo chiamate chunking semantico', 'Max semantic chunking calls')}
                      <input
                        aria-label={tr('Massimo chiamate chunking semantico', 'Max semantic chunking calls')}
                        disabled={disabled}
                        type="number"
                        min={1}
                        max={100}
                        value={chunkCalls}
                        onChange={e => setChunkCalls(Number(e.target.value))}
                      />
                    </label>
                    <label>
                      {tr('Budget token chunking semantico', 'Semantic chunking token budget')}
                      <input
                        aria-label={tr('Budget token chunking semantico', 'Semantic chunking token budget')}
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
                  tr('Contextual Chunking importazione', 'Import Contextual Chunking'),
                  {
                    none: tr('Nessuno (solo testo originale)', 'None (original text only)'),
                    structural: tr('Strutturale (deterministico · $0.00)', 'Structural (deterministic · $0.00)'),
                    llm: tr('LLM (contesto situazionale · cache)', 'LLM (situational context · cache)'),
                  },
                )}
                {chunks.contextual_mode === 'llm' &&
                  numberField(
                    chunks,
                    setChunk,
                    'contextual_max_calls',
                    tr('Budget chiamate contesto LLM importazione', 'Import LLM context call budget'),
                    1,
                    5000,
                  )}
              </div>
              {chunks.contextual_mode === 'structural' && (
                <div className="setup-grid" style={{ marginTop: '10px' }}>
                  <label style={{ gridColumn: '1 / -1' }}>
                    {tr('Template contesto strutturale importazione', 'Import structural context template')}
                    <input
                      aria-label={tr('Template contesto strutturale importazione', 'Import structural context template')}
                      disabled={disabled}
                      maxLength={500}
                      placeholder={tr('[Documento: {document} | Sezione: {section} | {location}]', '[Document: {document} | Section: {section} | {location}]')}
                      value={String(chunks.contextual_template ?? '')}
                      onChange={e => setChunk('contextual_template', e.target.value)}
                    />
                  </label>
                </div>
              )}
              {chunks.contextual_mode === 'llm' && (
                <div className="setup-grid" style={{ marginTop: '10px' }}>
                  <label style={{ gridColumn: '1 / -1' }}>
                    {tr('Prompt contesto LLM importazione', 'Import LLM context prompt')}
                    <textarea
                      aria-label={tr('Prompt contesto LLM importazione', 'Import LLM context prompt')}
                      disabled={disabled}
                      maxLength={2000}
                      rows={2}
                      placeholder={tr('Fornisci un breve contesto situazionale (1-2 frasi) per collocare questo chunk.', 'Provide a short situational context (1-2 sentences) to situate this chunk.')}
                      value={String(chunks.contextual_prompt ?? '')}
                      onChange={e => setChunk('contextual_prompt', e.target.value)}
                    />
                  </label>
                  <ProviderOverrideField
                    capability="chat"
                    label={tr('Profilo AI contesto LLM importazione', 'Import LLM context AI profile')}
                    providerId={(chunks.contextual_provider_id as string | null | undefined) ?? null}
                    modelValue={(chunks.contextual_model as string | null | undefined) ?? null}
                    onProviderChange={next => setChunk('contextual_provider_id', next)}
                    onModelChange={next => setChunk('contextual_model', next)}
                    disabled={disabled}
                  />
                  <label>
                    {tr('Modello contesto LLM importazione', 'Import LLM context model')}
                    <input
                      aria-label={tr('Modello contesto LLM importazione', 'Import LLM context model')}
                      disabled={disabled}
                      maxLength={150}
                      placeholder={tr('Usa modello del profilo / ruolo', 'Use profile / role model')}
                      value={String(chunks.contextual_model ?? '')}
                      onChange={e => setChunk('contextual_model', e.target.value)}
                    />
                  </label>
                </div>
              )}
            </details>
            {dirtyParse && (
              <p className="setup-error">
                {tr(
                  'Le impostazioni del parser sono cambiate: esegui nuovamente il parsing prima di indicizzare.',
                  'Parser settings changed: re-run parsing before indexing.',
                )}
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
              {busy === 'indexing' ? (
                <LoaderCircle size={15} className="spin" />
              ) : (
                <Database size={15} />
              )}
              {chunks.strategy === 'semantic'
                ? tr(
                    'Crea e attiva indice (chunking semantico · AI)',
                    'Build & activate index (semantic chunking · AI)',
                  )
                : tr(
                    'Crea e attiva indice (chunking locale · 0 API)',
                    'Build & activate index (local chunking · 0 API)',
                  )}
            </button>
            <small className="chunk-note" style={{ display: 'block', marginTop: '6px' }}>
              {tr(
                'Spezza i documenti in chunk ricercabili (BM25 pronto subito, nessuna chiamata API). Gli embedding vettoriali si preparano poi nello Step 4.',
                'Splits parsed documents into searchable chunks (BM25 ready immediately, zero API calls). Vector embeddings can be built in Step 4.',
              )}
            </small>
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
            onConfigChange={cfg => {
              onChunkDraftChange(cfg);
              setChunks(cfg as unknown as Config);
            }}
            index={chunkingIndex}
            locked={disabled}
            configured={Boolean(status?.semantic?.embedding_configured ?? status?.llm_configured)}
            onBusy={onBusy}
            onChange={onChanged}
          />
        </section>
      )}
    </div>
  );
}
