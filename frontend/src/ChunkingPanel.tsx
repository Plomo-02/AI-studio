import { useEffect, useRef, useState } from 'react';
import { Check, ChevronRight, Clock3, Layers3, LoaderCircle, Scissors, Sparkles, Square } from 'lucide-react';
import './chunking.css';
import { api as request } from './api';
import { ChunkPreview, type PreviewChunk, type PreviewParent } from './ChunkPreview';
import { formatContextualModeLabel, summarizeContextualPreview } from './chunkPreviewHelpers';
import { assertJobCompleted, cancelJob, formatJobProgress, startAndPollJob, type AsyncJob } from './jobs';
import { ProviderOverrideField } from './ProviderOverrideField';
import {
  resolveEffectiveProvider,
  type AIProviderProfile,
  type RoleDefaults,
} from './providerCapabilities';
import { SearchablePicker, type PickerItem } from './SearchablePicker';
import { useUIPreferences } from './uiPreferences';

const STRATEGY_CATEGORIES: Record<string, { category: string; categoryLabelIt: string; categoryLabelEn: string; keywords: string[] }> = {
  tokens: { category: 'base', categoryLabelIt: 'Base', categoryLabelEn: 'Base', keywords: ['token', 'finestra', 'window', 'overlap'] },
  characters: { category: 'base', categoryLabelIt: 'Base', categoryLabelEn: 'Base', keywords: ['caratteri', 'character'] },
  sentences: { category: 'base', categoryLabelIt: 'Base', categoryLabelEn: 'Base', keywords: ['frasi', 'sentence'] },
  paragraphs: { category: 'base', categoryLabelIt: 'Base', categoryLabelEn: 'Base', keywords: ['paragrafi', 'paragraph'] },
  recursive: { category: 'structural', categoryLabelIt: 'Strutturali', categoryLabelEn: 'Structural', keywords: ['ricorsivo', 'recursive', 'titoli'] },
  structure: { category: 'structural', categoryLabelIt: 'Strutturali', categoryLabelEn: 'Structural', keywords: ['structure', 'sezioni', 'sections', 'tabelle'] },
  code: { category: 'structural', categoryLabelIt: 'Strutturali', categoryLabelEn: 'Structural', keywords: ['code', 'codice', 'funzioni'] },
  semantic: { category: 'semantic', categoryLabelIt: 'Semantiche', categoryLabelEn: 'Semantic', keywords: ['semantic', 'embedding', 'coseno'] },
  parent_child: { category: 'contextual', categoryLabelIt: 'Contestuali', categoryLabelEn: 'Contextual', keywords: ['parent', 'child', 'contesto', 'context'] },
  sentence_window: { category: 'contextual', categoryLabelIt: 'Contestuali', categoryLabelEn: 'Contextual', keywords: ['window', 'contesto', 'context', 'frasi'] },
};

export type ChunkConfig = {
  strategy: string; max_tokens: number; overlap: number; tokenizer_revision: string;
  character_size: number; parent_tokens: number; window_sentences: number;
  semantic_threshold: number; semantic_min_tokens: number; semantic_buffer: number;
  contextual_mode?: 'none' | 'structural' | 'llm';
  contextual_template?: string | null;
  contextual_prompt?: string | null;
  contextual_provider_id?: string | null;
  contextual_model?: string | null;
  contextual_max_calls?: number;
};
function normalizeChunkConfig(raw: ChunkConfig): ChunkConfig {
  return {
    ...raw,
    contextual_mode: raw.contextual_mode ?? 'none',
    contextual_template: raw.contextual_template?.trim() || null,
    contextual_prompt: raw.contextual_prompt?.trim() || null,
    contextual_provider_id: raw.contextual_provider_id?.trim() || null,
    contextual_model: raw.contextual_model?.trim() || null,
    contextual_max_calls: raw.contextual_max_calls ?? 50,
  };
}
type Index = { id: string; names: string[]; chunk_config: ChunkConfig };
type Strategy = { id: string; label: string; description: string; paid: boolean };
type ContextualPlan = { mode: string; calls: number; units: number; cached_units: number; uncached_units: number; max_calls: number; within_budget: boolean; provider_id?: string; provider_kind?: string; model?: string; cost_upper_bound_estimate_usd?: number | null };
type Plan = { model?: string; calls: number; units: number; cached_units: number; within_budget: boolean; cost_upper_bound_estimate_usd: number; contextual?: ContextualPlan };
type Version = { id: string; created_at: string; documents: number; chunks: number; config: ChunkConfig };
type Preview = { config: ChunkConfig; source_index_id: string; document_name: string; chunks_count: number; total_tokens: number; calls: number; cost_reported_usd: number | null; duration_ms: number;
  semantic_evidence: { boundaries: { offset: number; distance: number; split: boolean; forced_by_budget: boolean }[] }[];
  parents: PreviewParent[]; chunks: PreviewChunk[] };
const usd = (value: number | null | undefined, locale = 'en') =>
  value == null ? (locale === 'it' ? 'non riportato' : 'not reported') : `$${value.toFixed(6)}`;
const label = (key: string, locale = 'en') =>
  ({
    tokens: 'Token',
    characters: locale === 'it' ? 'Caratteri' : 'Characters',
    sentences: locale === 'it' ? 'Frasi' : 'Sentences',
    paragraphs: locale === 'it' ? 'Paragrafi' : 'Paragraphs',
    recursive: locale === 'it' ? 'Ricorsivo' : 'Recursive',
    structure: 'Structure-aware',
    code: 'Code-aware',
    semantic: locale === 'it' ? 'Semantico' : 'Semantic',
    parent_child: 'Parent–child',
    sentence_window: 'Sentence window',
  }[key] ?? key);
export function chunkingLabel(key: string, locale: 'it' | 'en' = 'en'): string {
  return label(key, locale);
}

export function ChunkingPanel({ index, locked, configured, onBusy, onChange, initialConfig, onConfigChange, activateResult = true, onApplied }: { activateResult?: boolean; onApplied?: (result: { index_id: string; chunks: number; documents: number }) => Promise<void>; initialConfig?: ChunkConfig; onConfigChange?: (config: ChunkConfig) => void; index: Index; locked: boolean; configured: boolean; onBusy: (value: boolean) => void; onChange: () => Promise<void> }) {
  const { locale, tr } = useUIPreferences();
  const [config, setConfig] = useState(() => normalizeChunkConfig(initialConfig ?? index.chunk_config));
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [versions, setVersions] = useState<Version[]>([]);
  const [documentName, setDocumentName] = useState(index.names[0] ?? '');
  const [plans, setPlans] = useState<{ corpus: Plan; preview: Plan } | null>(null);
  const [previewResult, setPreviewResult] = useState<{ requestKey: string; value: Preview } | null>(null);
  const [embedDiag, setEmbedDiag] = useState<{ profileName: string; lateChunking: boolean; localMl: boolean } | null>(null);
  const [selected, setSelected] = useState(0);
  const [maxCalls, setMaxCalls] = useState(50);
  const [maxTokens, setMaxTokens] = useState(500000);
  const [action, setAction] = useState('');
  const [activeJob, setActiveJob] = useState<AsyncJob | null>(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [planRevision, setPlanRevision] = useState(0);
  const [versionQuery, setVersionQuery] = useState('');
  const activeIndex = useRef(index.id);
  const mounted = useRef(true);
  const normalizedConfig = normalizeChunkConfig(config);
  const body = JSON.stringify({ activate: activateResult, config: normalizedConfig, document_name: documentName, source_index_id: index.id, max_calls: maxCalls, max_tokens: maxTokens });
  const currentBody = useRef(body); currentBody.current = body;
  const preview = previewResult?.requestKey === body ? previewResult.value : null;
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => { onConfigChange?.(normalizedConfig); }, [body, onConfigChange]);
  const semantic = config.strategy === 'semantic';
  const contextualMode = config.contextual_mode ?? 'none';
  useEffect(() => {
    request<Strategy[]>(`/api/chunking/catalog?locale=${locale}`).then(setStrategies).catch(e => setError(e.message));
  }, [locale]);
  useEffect(() => {
    Promise.all([
      request<AIProviderProfile[]>('/api/providers').catch(() => null),
      request<RoleDefaults>('/api/providers/roles').catch(() => null),
      request<{ semantic?: { provider_id?: string | null; late_chunking_supported?: boolean; local_ml_available?: boolean } }>('/api/status').catch(() => null),
    ]).then(([profiles, roles, stData]) => {
      if (!mounted.current || !profiles) return;
      const eff = resolveEffectiveProvider(stData?.semantic?.provider_id, roles?.embedding_provider_id, profiles);
      setEmbedDiag({
        profileName: eff?.name ?? 'Provider AI',
        lateChunking: Boolean(eff?.capabilities?.late_chunking || stData?.semantic?.late_chunking_supported),
        localMl: Boolean(stData?.semantic?.local_ml_available),
      });
    });
  }, []);
  useEffect(() => {
    request<{ versions: Version[] }>('/api/indexes').then(v => setVersions(v.versions)).catch(e => setError(e.message));
    if (activeIndex.current !== index.id) { activeIndex.current = index.id; setConfig(normalizeChunkConfig(index.chunk_config)); }
    setDocumentName(previous => index.names.includes(previous) ? previous : index.names[0] ?? '');
  }, [index.id]);
  useEffect(() => {
    let cancelled = false;
    setPlans(null); setPreviewResult(null); setSelected(0); setError('');
    const timer = window.setTimeout(() => {
      request<{ corpus: Plan; preview: Plan }>('/api/chunking/plan', JSON.parse(body)).then(p => { if (!cancelled) setPlans(p); }).catch(e => { if (!cancelled) setError(e.message); });
    }, 350);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [body, planRevision]);
  function change(key: keyof ChunkConfig, value: number) {
    setConfig(previous => {
      const next = { ...previous, [key]: value };
      if (key === 'max_tokens') {
        if (Number.isFinite(value) && value >= 8) {
          next.overlap = Math.max(0, Math.min(next.overlap, value - 1));
          next.semantic_min_tokens = Math.max(8, Math.min(next.semantic_min_tokens, value));
          next.parent_tokens = Math.max(next.parent_tokens, value);
        }
      }
      return next;
    });
  }
  async function execute(kind: 'preview' | 'apply') {
    if (locked || action) return;
    const requestedBody = body;
    setAction(kind); onBusy(true); setError(''); setMessage('');
    if (kind === 'preview') setPreviewResult(null);
    try {
      if (kind === 'preview') {
        const value = await request<Preview>('/api/chunking/preview', JSON.parse(requestedBody));
        const expected = JSON.parse(requestedBody);
        if (value.source_index_id !== expected.source_index_id || value.document_name !== expected.document_name || Object.entries(expected.config).some(([key, entry]) => value.config[key as keyof ChunkConfig] !== entry)) throw new Error(tr('L’anteprima ricevuta non corrisponde al documento o ai parametri selezionati. Aggiorna lo stato e genera una nuova anteprima.', 'The received preview does not match the selected document or parameters. Refresh status and generate a new preview.'));
        if (mounted.current && currentBody.current === requestedBody) { setPreviewResult({ requestKey: requestedBody, value }); setSelected(0); }
      }
      else {
        type ApplyResult = { index_id: string; documents: number; chunks: number; calls: number; cost_reported_usd: number | null };
        const terminal = await startAndPollJob<ApplyResult>(
          '/api/chunking/apply',
          JSON.parse(requestedBody),
          {
            onUpdate: job => {
              if (mounted.current) setActiveJob(job);
            },
          },
        );
        if (terminal.status === 'cancelled') {
          if (mounted.current) setMessage(tr('Creazione versione chunking annullata.', 'Chunking version creation cancelled.'));
          return;
        }
        const result = assertJobCompleted(terminal, tr('Creazione versione non completata.', 'Version creation did not complete.'));
        if (onApplied) await onApplied(result); else await onChange();
        if (mounted.current) {
          setMessage(
            tr(
              `${activateResult ? 'Indice attivo' : 'Versione per questo nodo'} ${result.index_id.slice(0, 8)}: ${result.documents} documenti, ${result.chunks} chunk. ${activateResult ? 'Le prossime ricerche usano questa versione.' : 'Questo nodo usa la nuova versione; gli altri mantengono la loro configurazione.'} ${result.calls} chiamate per il chunking, costo riportato ${usd(result.cost_reported_usd, locale)}. Gli embedding di ricerca si preparano separatamente.`,
              `${activateResult ? 'Active index' : 'Node version'} ${result.index_id.slice(0, 8)}: ${result.documents} documents, ${result.chunks} chunks. ${result.calls} chunking calls, reported cost ${usd(result.cost_reported_usd, locale)}. Search embeddings are prepared separately.`,
            ),
          );
        }
      }
    } catch (e) { setError(e instanceof Error ? e.message : tr('Operazione non completata', 'Operation failed')); }
    finally { setAction(''); setActiveJob(null); onBusy(false); }
  }
  async function refreshState() {
    setAction('refresh'); setError('');
    try { await onChange(); setPlanRevision(previous => previous + 1); }
    catch { setError(tr('Server locale ancora non raggiungibile. Verifica che il backend sia avviato e riprova.', 'Local server still unreachable. Verify the backend is running and try again.')); }
    finally { setAction(''); }
  }
  async function activate(id: string) {
    if (locked || id === index.id) return;
    setAction('activate'); onBusy(true); setError('');
    try { await request(`/api/indexes/${id}/activate`, {}); await onChange(); }
    catch (e) { setError(e instanceof Error ? e.message : tr('Cambio versione non completato', 'Failed to switch version')); }
    finally { setAction(''); onBusy(false); }
  }
  const disabled = locked || !!action;
  const strategyItems: PickerItem[] = strategies.map(s => {
    const meta = STRATEGY_CATEGORIES[s.id] ?? {
      category: 'base',
      categoryLabelIt: 'Base',
      categoryLabelEn: 'Base',
      keywords: [],
    };
    return {
      id: s.id,
      label: s.label,
      description: s.description,
      category: meta.category,
      categoryLabel: locale === 'it' ? meta.categoryLabelIt : meta.categoryLabelEn,
      badge: s.paid ? 'Embedding' : tr('Locale', 'Local'),
      badgeTone: s.paid ? 'purple' : 'green',
      keywords: [s.id, ...meta.keywords],
    };
  });
  const filteredVersions = versions.filter(v => {
    const q = versionQuery.trim().toLocaleLowerCase(locale);
    if (!q) return true;
    return `${label(v.config.strategy, locale)} ${v.config.strategy} ${v.id} ${v.chunks}`
      .toLocaleLowerCase(locale)
      .includes(q);
  });
  const versionOptions = filteredVersions.some(v => v.id === index.id)
    ? filteredVersions
    : [...versions.filter(v => v.id === index.id), ...filteredVersions];

  return <div className="chunking-workspace">
    <section className="panel chunk-version"><div><Layers3 size={20}/><div><strong>{activateResult ? tr('Indice attivo', 'Active index') : tr('Indice di questo nodo', 'Node index')}</strong><p>{label(index.chunk_config.strategy, locale)} · {index.id.slice(0, 12)} · {tr('ogni versione conserva chunk e riferimenti originali', 'each version keeps original chunks & spans')}</p></div></div>{activateResult && <div className="compact-filter-bar">{versions.length > 2 && <input aria-label={tr('Cerca versione indice', 'Search index version')} placeholder={tr('Filtra versioni…', 'Filter versions…')} value={versionQuery} onChange={e => setVersionQuery(e.target.value)} />}<label>{tr('Versioni salvate', 'Saved versions')}<select aria-label={tr('Versione indice', 'Index version')} disabled={disabled} value={index.id} onChange={e => activate(e.target.value)}>{versionOptions.map(v => <option key={v.id} value={v.id}>{label(v.config.strategy, locale)} · {v.chunks} {tr('chunk', 'chunks')} · {v.id.slice(0, 8)}</option>)}</select></label></div>}</section>
    <section className="panel chunk-config"><div className="chunk-section-title"><div><span className="eyebrow">{tr('01 / STRATEGIA', '01 / STRATEGY')}</span><h2>{tr('Come dividiamo le fonti?', 'How should we split sources?')}</h2><p>{tr('Tutte le strategie mantengono gli intervalli originali. Cerca per nome o tipologia e apri le opzioni avanzate solo quando servono.', 'All strategies preserve canonical offsets. Search by name or category and open advanced options only when needed.')}</p></div><Scissors size={22}/></div>
      <SearchablePicker
        items={strategyItems}
        selectedIds={[config.strategy]}
        disabled={disabled}
        ariaLabel={tr('Strategia di chunking', 'Chunking strategy')}
        searchLabel={tr('Cerca strategia di chunking', 'Search chunking strategy')}
        searchPlaceholder={tr('Cerca strategia (es. recursive, parent, semantic, token)…', 'Search strategy (e.g. recursive, parent, semantic, token)…')}
        categoryOrder={['base', 'structural', 'contextual', 'semantic']}
        onSelect={id => setConfig(previous => ({ ...previous, strategy: id }))}
      />
      <div className="chunk-fields"><label>{config.strategy === 'parent_child' ? tr('Token massimi child', 'Max child tokens') : tr('Token massimi chunk', 'Max chunk tokens')}<input aria-label={tr('Token massimi chunk', 'Max chunk tokens')} disabled={disabled} type="number" min="8" max="8192" value={config.max_tokens} onChange={e => change('max_tokens', Number(e.target.value))}/></label>
        {!['semantic', 'sentence_window'].includes(config.strategy) && <label>{tr('Overlap (token)', 'Overlap (tokens)')}<input aria-label={tr('Overlap chunk', 'Chunk overlap')} disabled={disabled} type="number" min="0" max={config.max_tokens - 1} value={config.overlap} onChange={e => change('overlap', Number(e.target.value))}/></label>}
      </div>
      <details className="advanced-drawer" open={config.strategy !== 'tokens' || contextualMode !== 'none'}>
        <summary>{tr('Opzioni avanzate', 'Advanced options')} ({label(config.strategy, locale)}{contextualMode !== 'none' ? ` · ${tr('contesto', 'context')} ${contextualMode}` : ''})</summary>
        <div className="chunk-fields" style={{ marginTop: 0 }}>
          {config.strategy === 'characters' && <label>{tr('Caratteri per finestra', 'Characters per window')}<input aria-label={tr('Caratteri per finestra', 'Characters per window')} disabled={disabled} type="number" min="32" max="16000" value={config.character_size} onChange={e => change('character_size', Number(e.target.value))}/></label>}
          {['parent_child', 'sentence_window'].includes(config.strategy) && <label>{config.strategy === 'parent_child' ? tr('Token massimi parent', 'Max parent tokens') : tr('Token massimi finestra', 'Max window tokens')}<input aria-label={tr('Token massimi contesto esteso', 'Max extended context tokens')} disabled={disabled} type="number" min="64" max="16384" value={config.parent_tokens} onChange={e => change('parent_tokens', Number(e.target.value))}/></label>}
          {config.strategy === 'sentence_window' && <label>{tr('Frasi vicine per lato', 'Neighbor sentences per side')}<input aria-label={tr('Frasi vicine per lato', 'Neighbor sentences per side')} disabled={disabled} type="number" min="0" max="5" value={config.window_sentences} onChange={e => change('window_sentences', Number(e.target.value))}/></label>}
          {semantic && <><label>{tr('Soglia distanza coseno', 'Cosine distance threshold')}<input aria-label={tr('Soglia semantica', 'Semantic threshold')} disabled={disabled} type="number" min="0" max="2" step="0.05" value={config.semantic_threshold} onChange={e => change('semantic_threshold', Number(e.target.value))}/></label><label>{tr('Token minimi gruppo di frasi', 'Min sentence group tokens')}<input aria-label={tr('Token minimi semantici', 'Min semantic tokens')} disabled={disabled} type="number" min="8" max={config.max_tokens} value={config.semantic_min_tokens} onChange={e => change('semantic_min_tokens', Number(e.target.value))}/></label><label>{tr('Gruppi vicini per embedding', 'Neighbor groups for embedding')}<input aria-label={tr('Buffer semantico', 'Semantic buffer')} disabled={disabled} type="number" min="0" max="2" value={config.semantic_buffer} onChange={e => change('semantic_buffer', Number(e.target.value))}/></label></>}
          <label>
            {tr('Contextual Chunking (componibile)', 'Contextual Chunking (composable)')}
            <select
              aria-label={tr('Modalità Contextual Chunking', 'Contextual Chunking mode')}
              disabled={disabled}
              value={contextualMode}
              onChange={e => setConfig(previous => ({ ...previous, contextual_mode: e.target.value as 'none' | 'structural' | 'llm' }))}
            >
              <option value="none">{tr('Nessuno (solo testo originale)', 'None (original text only)')}</option>
              <option value="structural">{tr('Strutturale (deterministico · costo $0.00)', 'Structural (deterministic · $0.00 cost)')}</option>
              <option value="llm">{tr('LLM (contesto situazionale · cache su disco)', 'LLM (situational context · disk cache)')}</option>
            </select>
          </label>
          {contextualMode === 'llm' && (
            <label>
              {tr('Budget chiamate contesto LLM', 'LLM context call budget')}
              <input
                aria-label={tr('Budget chiamate contesto LLM', 'LLM context call budget')}
                disabled={disabled}
                type="number"
                min="1"
                max="5000"
                value={config.contextual_max_calls ?? 50}
                onChange={e => setConfig(previous => ({ ...previous, contextual_max_calls: Number(e.target.value) }))}
              />
            </label>
          )}
        </div>
        {contextualMode === 'structural' && (
          <div className="chunk-fields" style={{ marginTop: '10px' }}>
            <label style={{ flex: '1 1 100%' }}>
              {tr('Template prefisso strutturale (opzionale)', 'Structural prefix template (optional)')}
              <input
                aria-label={tr('Template contesto strutturale', 'Structural context template')}
                disabled={disabled}
                maxLength={500}
                style={{ maxWidth: 'none' }}
                placeholder={tr('[Documento: {document} | Sezione: {section} | {location}]', '[Document: {document} | Section: {section} | {location}]')}
                value={config.contextual_template ?? ''}
                onChange={e => setConfig(previous => ({ ...previous, contextual_template: e.target.value }))}
              />
              <small>{tr("Segnaposto supportati: {document}, {filename}, {title}, {section}, {page}, {sheet}, {slide}, {location}, {format}. Lascia vuoto per il formato predefinito.", 'Supported placeholders: {document}, {filename}, {title}, {section}, {page}, {sheet}, {slide}, {location}, {format}. Leave blank for default format.')}</small>
            </label>
          </div>
        )}
        {contextualMode === 'llm' && (
          <div className="chunk-fields" style={{ marginTop: '10px' }}>
            <label style={{ flex: '1 1 100%' }}>
              {tr('Prompt contesto LLM (opzionale)', 'LLM context prompt (optional)')}
              <textarea
                aria-label={tr('Prompt contesto LLM', 'LLM context prompt')}
                disabled={disabled}
                maxLength={2000}
                rows={2}
                placeholder={tr(
                  'Fornisci un breve contesto situazionale (1-2 frasi) per collocare questo chunk nel documento.',
                  'Provide brief situational context (1-2 sentences) placing this chunk within the document.',
                )}
                value={config.contextual_prompt ?? ''}
                onChange={e => setConfig(previous => ({ ...previous, contextual_prompt: e.target.value }))}
              />
            </label>
            <ProviderOverrideField
              capability="chat"
              label={tr('Profilo AI contesto LLM', 'LLM context AI profile')}
              providerId={config.contextual_provider_id}
              modelValue={config.contextual_model}
              onProviderChange={next => setConfig(previous => ({ ...previous, contextual_provider_id: next }))}
              onModelChange={next => setConfig(previous => ({ ...previous, contextual_model: next }))}
              disabled={disabled}
            />
            <label>
              {tr('Modello contesto LLM (opzionale)', 'LLM context model (optional)')}
              <input
                aria-label={tr('Modello contesto LLM', 'LLM context model')}
                disabled={disabled}
                maxLength={150}
                placeholder={tr('Usa modello del profilo / ruolo', 'Use profile / role default model')}
                value={config.contextual_model ?? ''}
                onChange={e => setConfig(previous => ({ ...previous, contextual_model: e.target.value }))}
              />
            </label>
          </div>
        )}
      </details>
      <p className="chunk-note">{config.strategy === 'tokens' ? tr('Overlap esatto a token. Gli altri metodi preferiscono sovrapporre unità intere entro il valore richiesto; per unità troppo lunghe usano un fallback a token.', 'Exact token overlap. Other strategies overlap full units when possible, falling back to tokens for oversized units.') : config.strategy === 'semantic' ? tr('Distanza = 1 − coseno. Una soglia più bassa crea più confini. Il minimo raggruppa frasi brevi prima degli embedding; il limite massimo può forzare un taglio. Nessun overlap aggiunto.', 'Distance = 1 − cosine. Lower threshold produces more boundaries. No overlap is added.') : config.strategy === 'parent_child' ? tr('La ricerca usa i child. Il modello legge i parent deduplicati; se il budget residuo non basta, legge il child. Sezioni Markdown e unità estratte dei PDF delimitano i parent; un parent breve può contenere un solo child.', 'Search matches children; context loads deduplicated parent spans when budget permits.') : config.strategy === 'sentence_window' ? tr('La ricerca usa singole frasi; il modello legge anche le vicine. Frasi molto lunghe vengono spezzate a token. Nessun overlap aggiunto ai passaggi indicizzati.', 'Search indexes individual sentences; context expands to surrounding sentences.') : tr('Dimensioni massime, conteggiate con E5. Unità lunghe vengono divise per rispettare il limite; l’overlap preferisce unità intere. I titoli sono conservati nei metadati.', 'Max chunk sizes use E5 token counts. Headings are preserved in chunk metadata.')}</p>
    </section>
    <section className="panel chunk-actions"><div className="chunk-section-title"><div><span className="eyebrow">{tr('02 / ISPEZIONA E APPLICA', '02 / INSPECT & APPLY')}</span><h2>{tr('Prima guarda i confini.', 'Inspect chunk boundaries first.')}</h2><p>{tr(`Genera anteprima mostra i chunk del solo documento selezionato. ${activateResult ? 'Crea e attiva versione' : 'Crea versione per questo nodo'} ricalcola i chunk di tutti i ${index.names.length} documenti e ${activateResult ? 'li usa nelle prossime ricerche' : 'collega la nuova versione soltanto al nodo indice selezionato'}. Le versioni precedenti restano disponibili.`, `Generate preview inspects the selected document only. ${activateResult ? 'Create & activate version' : 'Create version for node'} re-chunks all ${index.names.length} documents. Previous versions remain available.`)}</p></div></div>
      <div className="chunk-fields"><label className="chunk-document">{tr('Documento per anteprima', 'Preview document')}<select aria-label={tr('Documento anteprima', 'Preview document')} disabled={disabled} value={documentName} onChange={e => setDocumentName(e.target.value)}>{index.names.map(name => <option key={name} value={name}>{name.replace(/^documents\//, '')}</option>)}</select></label>{semantic && <><label>{tr('Massimo chiamate', 'Max calls')}<input aria-label={tr('Budget chiamate chunking', 'Chunking call budget')} disabled={disabled} type="number" min="1" max="100" value={maxCalls} onChange={e => setMaxCalls(Number(e.target.value))}/></label><label>{tr('Massimo token stimati', 'Max estimated tokens')}<input aria-label={tr('Budget token chunking', 'Chunking token budget')} disabled={disabled} type="number" min="1" max="2000000" value={maxTokens} onChange={e => setMaxTokens(Number(e.target.value))}/></label></>}</div>
      {semantic && <div className="chunk-cost"><Sparkles size={18}/><div><strong>{tr(`Embedding ${plans?.corpus.model ?? 'configurati'} via Provider AI`, `Embeddings (${plans?.corpus.model ?? 'configured'}) via AI Provider`)}</strong><p>{plans ? `${tr('Anteprima: fino a', 'Preview: up to')} ${plans.preview.calls} ${tr('chiamate · stima', 'calls · est.')} ${usd(plans.preview.cost_upper_bound_estimate_usd, locale)}. ${tr('Intero corpus: fino a', 'Full corpus: up to')} ${plans.corpus.calls} ${tr('chiamate · stima', 'calls · est.')} ${usd(plans.corpus.cost_upper_bound_estimate_usd, locale)} · ${plans.corpus.cached_units}/${plans.corpus.units} ${tr('unità in cache', 'units cached')}.` : tr('Calcolo del piano, senza chiamate a pagamento…', 'Computing plan without API calls…')}</p><small>{tr('Stima conservativa su byte UTF-8 e tariffa salvata. I costi effettivi sono registrati dal provider (o $0.00 in locale). Gli embedding per la ricerca si preparano separatamente.', 'Conservative UTF-8 byte estimate. Actual costs are reported by the provider ($0.00 local).')}</small></div></div>}
      {contextualMode !== 'none' && <div className="chunk-cost"><Sparkles size={18}/><div><strong>Contextual Chunking: {formatContextualModeLabel(contextualMode, locale)}</strong><p>{contextualMode === 'structural' ? tr('Prefisso deterministico a costo $0.00 dai metadati di documento, sezioni, fogli o slide. Testo originale e SourceRange restano invariati.', 'Deterministic $0.00 prefix from document, section, sheet or slide metadata. Canonical text and SourceRange stay unchanged.') : plans?.corpus.contextual ? `${tr('Anteprima', 'Preview')}: ${plans.preview.contextual?.calls ?? 0} ${tr('chiamate', 'calls')} (${plans.preview.contextual?.cached_units ?? 0}/${plans.preview.contextual?.units ?? 0} ${tr('in cache', 'cached')}). Corpus: ${plans.corpus.contextual.calls} / ${plans.corpus.contextual.units} chunk (${plans.corpus.contextual.cached_units} ${tr('in cache', 'cached')}) · ${tr('limite', 'limit')} ${plans.corpus.contextual.max_calls} · ${plans.corpus.contextual.model ?? 'default'}${plans.corpus.contextual.provider_kind && plans.corpus.contextual.provider_kind !== 'openrouter' ? ' · $0.00 (local)' : ''}.` : tr('Calcolo del piano cache per Contextual Chunking LLM…', 'Computing LLM Contextual Chunking cache plan…')}</p></div></div>}
      {error && <div className="chunk-error" role="alert"><p>{error}</p><button className="secondary-button" disabled={disabled} onClick={refreshState}>{tr('Aggiorna stato', 'Refresh status')}</button></div>}{message && <p role="status" className="chunk-success"><Check size={16}/>{message}</p>}
      {activeJob?.status === 'running' && (
        <div className="job-progress-bar" role="status">
          <span><LoaderCircle className="spin" size={14}/> {tr('Chunking in corso:', 'Chunking in progress:')} {formatJobProgress(activeJob, locale)}</span>
          <button type="button" className="secondary-button" onClick={() => cancelJob(activeJob.job_id).catch(e => setError(e instanceof Error ? e.message : tr('Errore annullamento', 'Cancellation error')))}><Square size={13}/>{tr('Annulla', 'Cancel')}</button>
        </div>
      )}
      {plans && (!plans.corpus.within_budget || !plans.preview.within_budget) && <p className="chunk-error">{tr('Il piano supera il budget scelto: riduci buffer/unità oppure modifica esplicitamente il limite di chiamate o token.', 'Plan exceeds budget: reduce units or adjust call/token caps.')}</p>}
      <div className="chunk-action-row"><button className="secondary-button" disabled={disabled || !plans?.preview.within_budget || !documentName || (semantic && !configured)} onClick={() => execute('preview')}>{action === 'preview' ? <LoaderCircle className="spin" size={15}/> : <Scissors size={15}/>} {action === 'preview' ? tr('Calcolo anteprima…', 'Generating preview…') : semantic ? tr('Anteprima · usa Provider AI', 'Preview · use AI Provider') : tr('Genera anteprima', 'Generate preview')}</button><button className="primary-button" disabled={disabled || !plans?.corpus.within_budget || (semantic && !configured)} onClick={() => execute('apply')}>{action === 'apply' ? <LoaderCircle className="spin" size={15}/> : <ChevronRight size={15}/>} {action === 'apply' ? tr('Creazione versione…', 'Creating version…') : semantic ? tr('Crea versione · usa Provider AI', 'Create version · use AI Provider') : activateResult ? tr('Crea e attiva versione', 'Create & activate version') : tr('Crea versione per questo nodo', 'Create version for node')}</button></div>
    </section>
    {preview && <section className="panel chunk-preview"><div className="panel-title"><div><Scissors size={17}/><h2>{tr('Anteprima dei chunk', 'Chunk preview')}</h2><span className="tag">{preview.chunks_count} chunk · {preview.total_tokens.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US')} token</span></div><span className="chunk-preview-time"><Clock3 size={13}/>{(preview.duration_ms / 1000).toFixed(2)} s</span></div><p className="chunk-preview-summary" data-preview-strategy={preview.config.strategy}><strong>{label(preview.config.strategy, locale)}</strong> · {preview.config.max_tokens} {tr('token massimi', 'max tokens')}{preview.config.strategy === 'parent_child' ? ` child / ${preview.config.parent_tokens} ${tr('token massimi parent', 'max parent tokens')}` : ''}{preview.config.contextual_mode && preview.config.contextual_mode !== 'none' ? ` · ${tr('Contesto', 'Context')}: ${formatContextualModeLabel(preview.config.contextual_mode, locale)} (${summarizeContextualPreview(preview.chunks).enrichedCount}/${preview.chunks_count} ${tr('arricchiti', 'enriched')})` : ''} · {tr('Documento', 'Document')}: {preview.document_name} · {preview.calls} {tr('chiamate', 'calls')} · {tr('costo riportato', 'reported cost')} {usd(preview.cost_reported_usd, locale)}. {tr('Questa anteprima non cambia l’indice attivo.', 'This preview does not change the active index.')}</p>
      {preview.config.strategy === 'parent_child' && <p className="chunk-preview-explanation">{tr(`${preview.chunks_count} child per la ricerca, raggruppati in ${preview.parents.length} parent per il contesto. ${preview.parents.filter(p => p.child_ids.length === 1).length} parent contengono un solo child: una sezione breve può coincidere con un chunk Structure-aware. Seleziona i child per confrontare il testo indicizzato con il parent.`, `${preview.chunks_count} child chunks for search grouped into ${preview.parents.length} parents for context. Select children to inspect parent spans.`)}</p>}
      {embedDiag && <p className="chunk-note" aria-label={tr('Diagnostica Late Chunking', 'Late Chunking diagnostics')}>{tr('Compatibilità embedding / Late Chunking', 'Embedding / Late Chunking compatibility')} ({embedDiag.profileName}): {embedDiag.lateChunking ? tr('HTTP late_chunking=true supportato', 'HTTP late_chunking=true supported') : tr('HTTP late_chunking non dichiarato dal profilo', 'HTTP late_chunking not declared by profile')} · {tr('runner locale (.[local-ml])', 'local runner (.[local-ml])')}: {embedDiag.localMl ? tr('disponibile', 'available') : tr('non installato', 'not installed')}.</p>}
      <ChunkPreview chunks={preview.chunks} parents={preview.parents ?? []} selected={selected} onSelect={setSelected}/>
      {semantic && <details className="semantic-boundaries"><summary>{tr('Distanze semantiche e confini calcolati', 'Semantic distances and split boundaries')}</summary><div><table><thead><tr><th>Offset</th><th>{tr('Distanza coseno', 'Cosine distance')}</th><th>{tr('Taglio', 'Split')}</th><th>{tr('Motivo', 'Reason')}</th></tr></thead><tbody>{preview.semantic_evidence.flatMap(e => e.boundaries).map((b, i) => <tr key={i}><td>{b.offset}</td><td>{b.distance.toFixed(4)}</td><td>{b.split ? tr('Sì', 'Yes') : 'No'}</td><td>{b.forced_by_budget ? tr('Token massimi', 'Max tokens') : b.split ? tr('Soglia semantica', 'Semantic threshold') : tr('Continuità', 'Continuity')}</td></tr>)}</tbody></table></div></details>}
    </section>}
  </div>;
}
