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

const STRATEGY_CATEGORIES: Record<string, { category: string; categoryLabel: string; keywords: string[] }> = {
  tokens: { category: 'base', categoryLabel: 'Base', keywords: ['token', 'finestra', 'overlap'] },
  characters: { category: 'base', categoryLabel: 'Base', keywords: ['caratteri', 'character'] },
  sentences: { category: 'base', categoryLabel: 'Base', keywords: ['frasi', 'sentence'] },
  paragraphs: { category: 'base', categoryLabel: 'Base', keywords: ['paragrafi', 'paragraph'] },
  recursive: { category: 'structural', categoryLabel: 'Strutturali', keywords: ['ricorsivo', 'titoli'] },
  structure: { category: 'structural', categoryLabel: 'Strutturali', keywords: ['structure', 'sezioni', 'tabelle'] },
  code: { category: 'structural', categoryLabel: 'Strutturali', keywords: ['code', 'codice', 'funzioni'] },
  semantic: { category: 'semantic', categoryLabel: 'Semantiche', keywords: ['semantic', 'embedding', 'coseno'] },
  parent_child: { category: 'contextual', categoryLabel: 'Contestuali', keywords: ['parent', 'child', 'contesto'] },
  sentence_window: { category: 'contextual', categoryLabel: 'Contestuali', keywords: ['window', 'contesto', 'frasi'] },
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
const usd = (value: number | null | undefined) => value == null ? 'non riportato' : `$${value.toFixed(6)}`;
const label = (key: string) => ({ tokens: 'Token', characters: 'Caratteri', sentences: 'Frasi', paragraphs: 'Paragrafi', recursive: 'Ricorsivo', structure: 'Structure-aware', code: 'Code-aware', semantic: 'Semantico', parent_child: 'Parent–child', sentence_window: 'Sentence window' }[key] ?? key);
export { label as chunkingLabel };

export function ChunkingPanel({ index, locked, configured, onBusy, onChange, initialConfig, onConfigChange, activateResult = true, onApplied }: { activateResult?: boolean; onApplied?: (result: { index_id: string; chunks: number; documents: number }) => Promise<void>; initialConfig?: ChunkConfig; onConfigChange?: (config: ChunkConfig) => void; index: Index; locked: boolean; configured: boolean; onBusy: (value: boolean) => void; onChange: () => Promise<void> }) {
  const { tr } = useUIPreferences();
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
    request<Strategy[]>('/api/chunking/catalog').then(setStrategies).catch(e => setError(e.message));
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
      if (key === 'max_tokens') { next.overlap = Math.min(next.overlap, Math.max(0, value - 1)); next.semantic_min_tokens = Math.min(next.semantic_min_tokens, value); next.parent_tokens = Math.max(next.parent_tokens, value); }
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
        if (value.source_index_id !== expected.source_index_id || value.document_name !== expected.document_name || Object.entries(expected.config).some(([key, entry]) => value.config[key as keyof ChunkConfig] !== entry)) throw new Error('L’anteprima ricevuta non corrisponde al documento o ai parametri selezionati. Aggiorna lo stato e genera una nuova anteprima.');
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
          if (mounted.current) setMessage('Creazione versione chunking annullata.');
          return;
        }
        const result = assertJobCompleted(terminal, 'Creazione versione non completata.');
        if (onApplied) await onApplied(result); else await onChange();
        if (mounted.current) setMessage(`${activateResult ? 'Indice attivo' : 'Versione per questo nodo'} ${result.index_id.slice(0, 8)}: ${result.documents} documenti, ${result.chunks} chunk. ${activateResult ? 'Le prossime ricerche usano questa versione.' : 'Questo nodo usa la nuova versione; gli altri mantengono la loro configurazione.'} ${result.calls} chiamate per il chunking, costo riportato ${usd(result.cost_reported_usd)}. Gli embedding di ricerca si preparano separatamente.`);
      }
    } catch (e) { setError(e instanceof Error ? e.message : 'Operazione non completata'); }
    finally { setAction(''); setActiveJob(null); onBusy(false); }
  }
  async function refreshState() {
    setAction('refresh'); setError('');
    try { await onChange(); setPlanRevision(previous => previous + 1); }
    catch { setError('Server locale ancora non raggiungibile. Verifica che il backend sia avviato e riprova.'); }
    finally { setAction(''); }
  }
  async function activate(id: string) {
    if (locked || id === index.id) return;
    setAction('activate'); onBusy(true); setError('');
    try { await request(`/api/indexes/${id}/activate`, {}); await onChange(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Cambio versione non completato'); }
    finally { setAction(''); onBusy(false); }
  }
  const disabled = locked || !!action;
  const strategyItems: PickerItem[] = strategies.map(s => {
    const meta = STRATEGY_CATEGORIES[s.id] ?? {
      category: 'base',
      categoryLabel: 'Base',
      keywords: [],
    };
    return {
      id: s.id,
      label: s.label,
      description: s.description,
      category: meta.category,
      categoryLabel: meta.categoryLabel,
      badge: s.paid ? 'Embedding' : 'Locale',
      badgeTone: s.paid ? 'purple' : 'green',
      keywords: [s.id, ...meta.keywords],
    };
  });
  const filteredVersions = versions.filter(v => {
    const q = versionQuery.trim().toLocaleLowerCase('it');
    if (!q) return true;
    return `${label(v.config.strategy)} ${v.config.strategy} ${v.id} ${v.chunks}`
      .toLocaleLowerCase('it')
      .includes(q);
  });
  const versionOptions = filteredVersions.some(v => v.id === index.id)
    ? filteredVersions
    : [...versions.filter(v => v.id === index.id), ...filteredVersions];

  return <div className="chunking-workspace">
    <section className="panel chunk-version"><div><Layers3 size={20}/><div><strong>{activateResult ? tr('Indice attivo', 'Active index') : tr('Indice di questo nodo', 'Node index')}</strong><p>{label(index.chunk_config.strategy)} · {index.id.slice(0, 12)} · {tr('ogni versione conserva chunk e riferimenti originali', 'each version keeps original chunks & spans')}</p></div></div>{activateResult && <div className="compact-filter-bar">{versions.length > 2 && <input aria-label="Cerca versione indice" placeholder={tr('Filtra versioni…', 'Filter versions…')} value={versionQuery} onChange={e => setVersionQuery(e.target.value)} />}<label>{tr('Versioni salvate', 'Saved versions')}<select aria-label="Versione indice" disabled={disabled} value={index.id} onChange={e => activate(e.target.value)}>{versionOptions.map(v => <option key={v.id} value={v.id}>{label(v.config.strategy)} · {v.chunks} chunk · {v.id.slice(0, 8)}</option>)}</select></label></div>}</section>
    <section className="panel chunk-config"><div className="chunk-section-title"><div><span className="eyebrow">{tr('01 / STRATEGIA', '01 / STRATEGY')}</span><h2>{tr('Come dividiamo le fonti?', 'How should we split sources?')}</h2><p>{tr('Tutte le strategie mantengono gli intervalli originali. Cerca per nome o tipologia e apri le opzioni avanzate solo quando servono.', 'All strategies preserve canonical offsets. Search by name or category and open advanced options only when needed.')}</p></div><Scissors size={22}/></div>
      <SearchablePicker
        items={strategyItems}
        selectedIds={[config.strategy]}
        disabled={disabled}
        ariaLabel="Strategia di chunking"
        searchLabel={tr('Cerca strategia di chunking', 'Search chunking strategy')}
        searchPlaceholder={tr('Cerca strategia (es. recursive, parent, semantic, token)…', 'Search strategy (e.g. recursive, parent, semantic, token)…')}
        categoryOrder={['base', 'structural', 'contextual', 'semantic']}
        onSelect={id => setConfig(previous => ({ ...previous, strategy: id }))}
      />
      <div className="chunk-fields"><label>{config.strategy === 'parent_child' ? tr('Token massimi child', 'Max child tokens') : tr('Token massimi chunk', 'Max chunk tokens')}<input aria-label="Token massimi chunk" disabled={disabled} type="number" min="8" max="8192" value={config.max_tokens} onChange={e => change('max_tokens', Number(e.target.value))}/></label>
        {!['semantic', 'sentence_window'].includes(config.strategy) && <label>{tr('Overlap (token)', 'Overlap (tokens)')}<input aria-label="Overlap chunk" disabled={disabled} type="number" min="0" max={config.max_tokens - 1} value={config.overlap} onChange={e => change('overlap', Number(e.target.value))}/></label>}
      </div>
      <details className="advanced-drawer" open={config.strategy !== 'tokens' || contextualMode !== 'none'}>
        <summary>{tr('Opzioni avanzate', 'Advanced options')} ({label(config.strategy)}{contextualMode !== 'none' ? ` · ${tr('contesto', 'context')} ${contextualMode}` : ''})</summary>
        <div className="chunk-fields" style={{ marginTop: 0 }}>
          {config.strategy === 'characters' && <label>Caratteri per finestra<input aria-label="Caratteri per finestra" disabled={disabled} type="number" min="32" max="16000" value={config.character_size} onChange={e => change('character_size', Number(e.target.value))}/></label>}
          {['parent_child', 'sentence_window'].includes(config.strategy) && <label>{config.strategy === 'parent_child' ? 'Token massimi parent' : 'Token massimi finestra'}<input aria-label="Token massimi contesto esteso" disabled={disabled} type="number" min="64" max="16384" value={config.parent_tokens} onChange={e => change('parent_tokens', Number(e.target.value))}/></label>}
          {config.strategy === 'sentence_window' && <label>Frasi vicine per lato<input aria-label="Frasi vicine per lato" disabled={disabled} type="number" min="0" max="5" value={config.window_sentences} onChange={e => change('window_sentences', Number(e.target.value))}/></label>}
          {semantic && <><label>Soglia distanza coseno<input aria-label="Soglia semantica" disabled={disabled} type="number" min="0" max="2" step="0.05" value={config.semantic_threshold} onChange={e => change('semantic_threshold', Number(e.target.value))}/></label><label>Token minimi gruppo di frasi<input aria-label="Token minimi semantici" disabled={disabled} type="number" min="8" max={config.max_tokens} value={config.semantic_min_tokens} onChange={e => change('semantic_min_tokens', Number(e.target.value))}/></label><label>Gruppi vicini per embedding<input aria-label="Buffer semantico" disabled={disabled} type="number" min="0" max="2" value={config.semantic_buffer} onChange={e => change('semantic_buffer', Number(e.target.value))}/></label></>}
          <label>
            Contextual Chunking (componibile)
            <select
              aria-label="Modalità Contextual Chunking"
              disabled={disabled}
              value={contextualMode}
              onChange={e => setConfig(previous => ({ ...previous, contextual_mode: e.target.value as 'none' | 'structural' | 'llm' }))}
            >
              <option value="none">Nessuno (solo testo originale)</option>
              <option value="structural">Strutturale (deterministico · costo $0.00)</option>
              <option value="llm">LLM (contesto situazionale · cache su disco)</option>
            </select>
          </label>
          {contextualMode === 'llm' && (
            <label>
              Budget chiamate contesto LLM
              <input
                aria-label="Budget chiamate contesto LLM"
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
              Template prefisso strutturale (opzionale)
              <input
                aria-label="Template contesto strutturale"
                disabled={disabled}
                maxLength={500}
                style={{ maxWidth: 'none' }}
                placeholder="[Documento: {document} | Sezione: {section} | {location}]"
                value={config.contextual_template ?? ''}
                onChange={e => setConfig(previous => ({ ...previous, contextual_template: e.target.value }))}
              />
              <small>Segnaposto supportati: {'{document}'}, {'{filename}'}, {'{title}'}, {'{section}'}, {'{page}'}, {'{sheet}'}, {'{slide}'}, {'{location}'}, {'{format}'}. Lascia vuoto per il formato predefinito.</small>
            </label>
          </div>
        )}
        {contextualMode === 'llm' && (
          <div className="chunk-fields" style={{ marginTop: '10px' }}>
            <label style={{ flex: '1 1 100%' }}>
              Prompt contesto LLM (opzionale)
              <textarea
                aria-label="Prompt contesto LLM"
                disabled={disabled}
                maxLength={2000}
                rows={2}
                placeholder="Fornisci un breve contesto situazionale (1-2 frasi) per collocare questo chunk nel documento."
                value={config.contextual_prompt ?? ''}
                onChange={e => setConfig(previous => ({ ...previous, contextual_prompt: e.target.value }))}
              />
            </label>
            <ProviderOverrideField
              capability="chat"
              label="Profilo AI contesto LLM"
              providerId={config.contextual_provider_id}
              modelValue={config.contextual_model}
              onProviderChange={next => setConfig(previous => ({ ...previous, contextual_provider_id: next }))}
              onModelChange={next => setConfig(previous => ({ ...previous, contextual_model: next }))}
              disabled={disabled}
            />
            <label>
              Modello contesto LLM (opzionale)
              <input
                aria-label="Modello contesto LLM"
                disabled={disabled}
                maxLength={150}
                placeholder="Usa modello del profilo / ruolo"
                value={config.contextual_model ?? ''}
                onChange={e => setConfig(previous => ({ ...previous, contextual_model: e.target.value }))}
              />
            </label>
          </div>
        )}
      </details>
      <p className="chunk-note">{config.strategy === 'tokens' ? 'Overlap esatto a token. Gli altri metodi preferiscono sovrapporre unità intere entro il valore richiesto; per unità troppo lunghe usano un fallback a token.' : config.strategy === 'semantic' ? 'Distanza = 1 − coseno. Una soglia più bassa crea più confini. Il minimo raggruppa frasi brevi prima degli embedding; il limite massimo può forzare un taglio. Nessun overlap aggiunto.' : config.strategy === 'parent_child' ? 'La ricerca usa i child. Il modello legge i parent deduplicati; se il budget residuo non basta, legge il child. Sezioni Markdown e unità estratte dei PDF delimitano i parent; un parent breve può contenere un solo child.' : config.strategy === 'sentence_window' ? 'La ricerca usa singole frasi; il modello legge anche le vicine. Frasi molto lunghe vengono spezzate a token. Nessun overlap aggiunto ai passaggi indicizzati.' : 'Dimensioni massime, conteggiate con E5. Unità lunghe vengono divise per rispettare il limite; l’overlap preferisce unità intere. I titoli sono conservati nei metadati.'}</p>
    </section>
    <section className="panel chunk-actions"><div className="chunk-section-title"><div><span className="eyebrow">{tr('02 / ISPEZIONA E APPLICA', '02 / INSPECT & APPLY')}</span><h2>{tr('Prima guarda i confini.', 'Inspect chunk boundaries first.')}</h2><p>{tr(`Genera anteprima mostra i chunk del solo documento selezionato. ${activateResult ? 'Crea e attiva versione' : 'Crea versione per questo nodo'} ricalcola i chunk di tutti i ${index.names.length} documenti e ${activateResult ? 'li usa nelle prossime ricerche' : 'collega la nuova versione soltanto al nodo indice selezionato'}. Le versioni precedenti restano disponibili.`, `Generate preview inspects the selected document only. ${activateResult ? 'Create & activate version' : 'Create version for node'} re-chunks all ${index.names.length} documents. Previous versions remain available.`)}</p></div></div>
      <div className="chunk-fields"><label className="chunk-document">{tr('Documento per anteprima', 'Preview document')}<select aria-label="Documento anteprima" disabled={disabled} value={documentName} onChange={e => setDocumentName(e.target.value)}>{index.names.map(name => <option key={name} value={name}>{name.replace(/^documents\//, '')}</option>)}</select></label>{semantic && <><label>{tr('Massimo chiamate', 'Max calls')}<input aria-label="Budget chiamate chunking" disabled={disabled} type="number" min="1" max="100" value={maxCalls} onChange={e => setMaxCalls(Number(e.target.value))}/></label><label>{tr('Massimo token stimati', 'Max estimated tokens')}<input aria-label="Budget token chunking" disabled={disabled} type="number" min="1" max="2000000" value={maxTokens} onChange={e => setMaxTokens(Number(e.target.value))}/></label></>}</div>
      {semantic && <div className="chunk-cost"><Sparkles size={18}/><div><strong>{tr(`Embedding ${plans?.corpus.model ?? 'configurati'} via Provider AI`, `Embeddings (${plans?.corpus.model ?? 'configured'}) via AI Provider`)}</strong><p>{plans ? `${tr('Anteprima: fino a', 'Preview: up to')} ${plans.preview.calls} ${tr('chiamate · stima', 'calls · est.')} ${usd(plans.preview.cost_upper_bound_estimate_usd)}. ${tr('Intero corpus: fino a', 'Full corpus: up to')} ${plans.corpus.calls} ${tr('chiamate · stima', 'calls · est.')} ${usd(plans.corpus.cost_upper_bound_estimate_usd)} · ${plans.corpus.cached_units}/${plans.corpus.units} ${tr('unità in cache', 'units cached')}.` : tr('Calcolo del piano, senza chiamate a pagamento…', 'Computing plan without API calls…')}</p><small>{tr('Stima conservativa su byte UTF-8 e tariffa salvata. I costi effettivi sono registrati dal provider (o $0.00 in locale). Gli embedding per la ricerca si preparano separatamente.', 'Conservative UTF-8 byte estimate. Actual costs are reported by the provider ($0.00 local).')}</small></div></div>}
      {contextualMode !== 'none' && <div className="chunk-cost"><Sparkles size={18}/><div><strong>Contextual Chunking: {formatContextualModeLabel(contextualMode)}</strong><p>{contextualMode === 'structural' ? tr('Prefisso deterministico a costo $0.00 dai metadati di documento, sezioni, fogli o slide. Testo originale e SourceRange restano invariati.', 'Deterministic $0.00 prefix from document, section, sheet or slide metadata. Canonical text and SourceRange stay unchanged.') : plans?.corpus.contextual ? `${tr('Anteprima', 'Preview')}: ${plans.preview.contextual?.calls ?? 0} ${tr('chiamate', 'calls')} (${plans.preview.contextual?.cached_units ?? 0}/${plans.preview.contextual?.units ?? 0} ${tr('in cache', 'cached')}). Corpus: ${plans.corpus.contextual.calls} / ${plans.corpus.contextual.units} chunk (${plans.corpus.contextual.cached_units} ${tr('in cache', 'cached')}) · ${tr('limite', 'limit')} ${plans.corpus.contextual.max_calls} · ${plans.corpus.contextual.model ?? 'default'}${plans.corpus.contextual.provider_kind && plans.corpus.contextual.provider_kind !== 'openrouter' ? ' · $0.00 (local)' : ''}.` : tr('Calcolo del piano cache per Contextual Chunking LLM…', 'Computing LLM Contextual Chunking cache plan…')}</p></div></div>}
      {error && <div className="chunk-error" role="alert"><p>{error}</p><button className="secondary-button" disabled={disabled} onClick={refreshState}>{tr('Aggiorna stato', 'Refresh status')}</button></div>}{message && <p role="status" className="chunk-success"><Check size={16}/>{message}</p>}
      {activeJob?.status === 'running' && (
        <div className="job-progress-bar" role="status">
          <span><LoaderCircle className="spin" size={14}/> {tr('Chunking in corso:', 'Chunking in progress:')} {formatJobProgress(activeJob)}</span>
          <button type="button" className="secondary-button" onClick={() => cancelJob(activeJob.job_id).catch(e => setError(e instanceof Error ? e.message : tr('Errore annullamento', 'Cancellation error')))}><Square size={13}/>{tr('Annulla', 'Cancel')}</button>
        </div>
      )}
      {plans && (!plans.corpus.within_budget || !plans.preview.within_budget) && <p className="chunk-error">{tr('Il piano supera il budget scelto: riduci buffer/unità oppure modifica esplicitamente il limite di chiamate o token.', 'Plan exceeds budget: reduce units or adjust call/token caps.')}</p>}
      <div className="chunk-action-row"><button className="secondary-button" disabled={disabled || !plans?.preview.within_budget || !documentName || (semantic && !configured)} onClick={() => execute('preview')}>{action === 'preview' ? <LoaderCircle className="spin" size={15}/> : <Scissors size={15}/>} {action === 'preview' ? tr('Calcolo anteprima…', 'Generating preview…') : semantic ? tr('Anteprima · usa Provider AI', 'Preview · use AI Provider') : tr('Genera anteprima', 'Generate preview')}</button><button className="primary-button" disabled={disabled || !plans?.corpus.within_budget || (semantic && !configured)} onClick={() => execute('apply')}>{action === 'apply' ? <LoaderCircle className="spin" size={15}/> : <ChevronRight size={15}/>} {action === 'apply' ? tr('Creazione versione…', 'Creating version…') : semantic ? tr('Crea versione · usa Provider AI', 'Create version · use AI Provider') : activateResult ? tr('Crea e attiva versione', 'Create & activate version') : tr('Crea versione per questo nodo', 'Create version for node')}</button></div>
    </section>
    {preview && <section className="panel chunk-preview"><div className="panel-title"><div><Scissors size={17}/><h2>Anteprima dei chunk</h2><span className="tag">{preview.chunks_count} chunk · {preview.total_tokens.toLocaleString('it-IT')} token</span></div><span className="chunk-preview-time"><Clock3 size={13}/>{(preview.duration_ms / 1000).toFixed(2)} s</span></div><p className="chunk-preview-summary" data-preview-strategy={preview.config.strategy}><strong>{label(preview.config.strategy)}</strong> · {preview.config.max_tokens} token massimi{preview.config.strategy === 'parent_child' ? ` child / ${preview.config.parent_tokens} token massimi parent` : ''}{preview.config.contextual_mode && preview.config.contextual_mode !== 'none' ? ` · Contesto: ${formatContextualModeLabel(preview.config.contextual_mode)} (${summarizeContextualPreview(preview.chunks).enrichedCount}/${preview.chunks_count} arricchiti)` : ''} · Documento: {preview.document_name} · {preview.calls} chiamate · costo riportato {usd(preview.cost_reported_usd)}. Questa anteprima non cambia l’indice attivo.</p>
      {preview.config.strategy === 'parent_child' && <p className="chunk-preview-explanation">{preview.chunks_count} child per la ricerca, raggruppati in {preview.parents.length} parent per il contesto. {preview.parents.filter(p => p.child_ids.length === 1).length} parent contengono un solo child: una sezione breve può coincidere con un chunk Structure-aware. Seleziona i child per confrontare il testo indicizzato con il parent.</p>}
      {embedDiag && <p className="chunk-note" aria-label="Diagnostica Late Chunking">Compatibilità embedding / Late Chunking ({embedDiag.profileName}): {embedDiag.lateChunking ? 'HTTP late_chunking=true supportato' : 'HTTP late_chunking non dichiarato dal profilo'} · runner locale (.[local-ml]): {embedDiag.localMl ? 'disponibile' : 'non installato'}.</p>}
      <ChunkPreview chunks={preview.chunks} parents={preview.parents ?? []} selected={selected} onSelect={setSelected}/>
      {semantic && <details className="semantic-boundaries"><summary>Distanze semantiche e confini calcolati</summary><div><table><thead><tr><th>Offset</th><th>Distanza coseno</th><th>Taglio</th><th>Motivo</th></tr></thead><tbody>{preview.semantic_evidence.flatMap(e => e.boundaries).map((b, i) => <tr key={i}><td>{b.offset}</td><td>{b.distance.toFixed(4)}</td><td>{b.split ? 'Sì' : 'No'}</td><td>{b.forced_by_budget ? 'Token massimi' : b.split ? 'Soglia semantica' : 'Continuità'}</td></tr>)}</tbody></table></div></details>}
    </section>}
  </div>;
}
