import { userStorage } from './userStorage';
import { useEffect, useState } from 'react';
import { ArrowDownToLine, ArrowRight, BookOpen, Check, GitBranch, LoaderCircle, Network, Play, Search, Settings2, Square, X } from 'lucide-react';
import { RewriteFields } from './MemoryFields';
import { RewriteResult } from './RewriteResult';
import type { Conversation } from './memoryTypes';
import { GraphAgentFields } from './GraphAgentFields';
import { GraphAgentResult } from './GraphAgentResult';
import { KnowledgeCanvas } from './KnowledgeCanvas';
import { CommaList } from './KnowledgeInputs';
import { KnowledgeFields } from './KnowledgeFields';
import { arranged, type Graph } from './graphTypes';
import { api } from './api';
import { assertJobCompleted, cancelJob, formatJobProgress, pollJob, startAndPollJob, withBackgroundQuery, type AsyncJob } from './jobs';
import { knowledgeMethodLabel, type KnowledgeCatalog, type KnowledgeConfig, type KnowledgeEdge, type KnowledgeEvidence, type KnowledgeJob, type KnowledgeNode, type KnowledgePlan, type KnowledgeSummary, type KnowledgeVectorPlan, type KnowledgeVersion, type KnowledgeView } from './knowledgeTypes';
import type { Run, Status } from './types';
import { useUIPreferences } from './uiPreferences';
import './knowledge.css';

const fmtGraphCost = (value: number | null | undefined, locale: 'it' | 'en' = 'en') =>
  value == null ? (locale === 'it' ? 'non riportato' : 'not reported') : `$${value.toFixed(6)}`;
const jobKey = 'ragstudio.knowledge-job.v1';

export function GraphRagPanel({ status, locked, lastRun, conversation, indexVersions = [], onSwitchIndex, onBusy, onRun, onOpenResult, onOpenSource, onUseGraph }: {
  conversation: Conversation | null; status: Status; locked: boolean; lastRun: Run | null; indexVersions?: { id: string; name?: string; documents: number; chunks: number }[]; onSwitchIndex?: (id: string) => Promise<void>; onBusy: (busy: boolean) => void; onRun: (run: Run) => Promise<void>;
  onOpenResult: () => void; onOpenSource: (path: string) => void; onUseGraph: () => void;
}) {
  const { locale, tr } = useUIPreferences();
  const cost = (value: number | null | undefined) => fmtGraphCost(value, locale);
  const index = status.index!;
  const previousRun = lastRun?.index_id === index.id && lastRun.retrieval?.mode === 'graph' ? lastRun : null;
  const previousParams = previousRun?.graph?.nodes.find(n => n.type === 'graph_retrieve')?.parameters ?? {};
  const [catalog, setCatalog] = useState<KnowledgeCatalog | null>(null);
  const [config, setConfig] = useState<KnowledgeConfig>({});
  const [rewriteEnabled, setRewriteEnabled] = useState(previousRun?.graph?.nodes.some(n => n.type === 'rewrite') ?? true);
  const [rewriteConfig, setRewriteConfig] = useState<KnowledgeConfig>(previousRun?.graph?.nodes.find(n => n.type === 'rewrite')?.parameters ?? {});
  const [agentEnabled, setAgentEnabled] = useState(previousRun?.graph?.nodes.some(n => n.type === 'graph_agent') ?? false);
  const [agentConfig, setAgentConfig] = useState<KnowledgeConfig>({});
  const [query, setQuery] = useState<KnowledgeConfig>({});
  const [versions, setVersions] = useState<KnowledgeVersion[]>([]);
  const [graphId, setGraphId] = useState(previousRun?.retrieval?.knowledge_graph_id ?? '');
  const [activeId, setActiveId] = useState<string | null>(null);
  const [view, setView] = useState<KnowledgeView | null>(null);
  const [limit, setLimit] = useState(100);
  const [selection, setSelection] = useState<KnowledgeNode | KnowledgeEdge | null>(null);
  const [nodeLabels, setNodeLabels] = useState<Record<string, string>>({});
  const [nodeSearch, setNodeSearch] = useState('');
  const [nodeChoices, setNodeChoices] = useState<{ id: string; label: string }[]>([]);
  const [plan, setPlan] = useState<KnowledgePlan | null>(null);
  const [planError, setPlanError] = useState('');
  const [planRevision, setPlanRevision] = useState(0);
  const [plannedBody, setPlannedBody] = useState('');
  const [job, setJob] = useState<KnowledgeJob | null>(null);
  const [maxCalls, setMaxCalls] = useState(50);
  const [maxTokens, setMaxTokens] = useState(200000);
  const [maxSeconds, setMaxSeconds] = useState(300);
  const [vectorPlan, setVectorPlan] = useState<KnowledgeVectorPlan | null>(null);
  const [vectorJob, setVectorJob] = useState<AsyncJob | null>(null);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [aliasesText, setAliasesText] = useState('{}');
  const [aliasesError, setAliasesError] = useState('');
  const [question, setQuestion] = useState(previousRun?.question ?? '');
  const [generate, setGenerate] = useState(false);
  const [contextTokens, setContextTokens] = useState(2400);
  const [run, setRun] = useState<Run | null>(previousRun);
  const disabled = locked || working;
  const body = JSON.stringify({ index_id: index.id, config, max_api_calls: maxCalls, max_estimated_tokens: maxTokens, max_seconds: maxSeconds });
  const activePlan = plannedBody === body ? plan : null;
  const llm = String(config.method ?? '').startsWith('llm');
  const paid = llm || config.summary_mode === 'llm';
  const buildBlockedReason = working ? tr('Operazione in corso…', 'Working…') : locked ? tr('Un’altra operazione è in corso. Attendi il completamento.', 'Another operation is running. Wait for completion.') : aliasesError || planError || (!catalog ? tr('Caricamento delle opzioni del grafo non completato. Ricalcola il piano.', 'Graph options failed to load. Recompute plan.') : !activePlan ? tr('Calcolo del piano di costruzione…', 'Computing build plan…') : !activePlan.within_budget ? tr('Il piano supera il budget: aumenta i limiti o riduci i documenti/chunk.', 'Plan exceeds budget: increase caps or reduce documents/chunks.') : paid && !status.llm_configured ? tr('Questo metodo richiede un Provider AI. Configuralo nelle impostazioni oppure scegli un metodo locale con sintesi estrattive.', 'This method requires an AI Provider. Configure it in Settings or choose a local method.') : '');
  const change = (key: string, value: unknown) => setConfig(c => ({ ...c, [key]: value }));
  const changeQuery = (key: string, value: unknown) => { if (key === 'knowledge_graph_id') setGraphId(String(value || activeId || '')); setQuery(c => ({ ...c, [key]: value })); };
  async function retryPlan() {
    setError(''); setPlanError('');
    try {
      if (!catalog) {
        const next = await api<KnowledgeCatalog>(`/api/knowledge/catalog?locale=${locale}`);
        setCatalog(next); setConfig({ ...next.build_defaults, document_names: [] });
        setQuery(next.query_defaults); setAgentConfig(next.agent_defaults);
      }
      await refresh(); setPlanRevision(previous => previous + 1);
    } catch (e) { setPlanError((e as Error).message); }
  }
  async function refresh(preferred?: string) {
    const result = await api<{ active_id: string | null; versions: KnowledgeVersion[] }>(`/api/knowledge?index_id=${index.id}`);
    setVersions(result.versions); setActiveId(result.active_id); setGraphId(previous => preferred ?? (result.versions.some(v => v.id === previous) ? previous : result.active_id ?? ''));
  }
  async function reloadView(id = graphId) {
    if (!id) return;
    const result = await api<KnowledgeView>(`/api/knowledge/${id}?limit=${limit}`);
    setView(result); setNodeLabels(Object.fromEntries(result.nodes.map(n => [n.id, n.label])));
  }
  useEffect(() => {
    let cancelled = false;
    api<KnowledgeCatalog>(`/api/knowledge/catalog?locale=${locale}`).then(c => {
      if (cancelled) return;
      setCatalog(c);
      setConfig(prev => prev ?? { ...c.build_defaults, document_names: [] });
      setQuery(prev => Object.keys(prev).length ? prev : { ...c.query_defaults, ...previousParams });
      setAgentConfig(prev => Object.keys(prev).length ? prev : { ...c.agent_defaults, ...previousRun?.graph?.nodes.find(n => n.type === 'graph_agent')?.parameters });
    }).catch(e => { if (!cancelled) setError(e.message); });
    return () => { cancelled = true; };
  }, [locale]);
  useEffect(() => {
    refresh().catch(e => setError(e.message));
    const lastJob = userStorage.getItem(jobKey);
    if (lastJob) api<KnowledgeJob>(`/api/knowledge/jobs/${lastJob}`).then(j => { if (j.request?.index_id === index.id) setJob(j); }).catch(() => {});
  }, [index.id]);
  useEffect(() => {
    if (!catalog || aliasesError) return;
    let cancelled = false;
    setPlanError('');
    const timer = window.setTimeout(() => api<KnowledgePlan>('/api/knowledge/plan', JSON.parse(body)).then(p => { if (!cancelled) { setPlan(p); setPlannedBody(body); setPlanError(''); } }).catch(e => { if (!cancelled) { setPlanError(e.message); setPlan(null); } }), 450);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [body, catalog, aliasesError, planRevision, locale]);
  const focus = run?.retrieval?.graph?.visited_node_ids.join(',') ?? '';
  useEffect(() => { setView(null); setSelection(null); setRun(r => r?.retrieval?.knowledge_graph_id === graphId ? r : null); setVectorPlan(null); setQuery(q => ({ ...q, ...(graphId === previousRun?.retrieval?.knowledge_graph_id ? previousParams : { path_source: null, path_target: null, community_level: 0 }), knowledge_graph_id: graphId })); }, [graphId]);
  useEffect(() => {
    if (!graphId) return;
    let cancelled = false;
    api<KnowledgeView>(`/api/knowledge/${graphId}?limit=${limit}&focus=${focus}`).then(v => { if (!cancelled) { setView(v); setNodeLabels(Object.fromEntries(v.nodes.map(n => [n.id, n.label]))); } }).catch(e => { if (!cancelled) setError(e.message); });
    return () => { cancelled = true; };
  }, [graphId, limit, focus]);
  useEffect(() => {
    if (!job || !['running', 'pending'].includes(job.status)) return;
    const timer = window.setInterval(() => api<KnowledgeJob>(`/api/knowledge/jobs/${job.job_id}`).then(next => {
      setJob(next);
      if (next.status === 'completed' && next.knowledge_graph_id) refresh(next.knowledge_graph_id).catch(e => setError(e.message));
    }).catch(() => {}), 1000);
    return () => window.clearInterval(timer);
  }, [job?.job_id, job?.status]);
  useEffect(() => {
    if (!graphId) return;
    let cancelled = false;
    const timer = window.setTimeout(() => api<typeof nodeChoices>(`/api/knowledge/${graphId}/find?text=${encodeURIComponent(nodeSearch)}`).then(items => { if (!cancelled) setNodeChoices(items); }).catch(() => {}), 250);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [nodeSearch, graphId]);

  async function work(fn: () => Promise<void>) {
    setWorking(true); onBusy(true); setError(''); setMessage('');
    try { await fn(); } catch (e) { setError((e as Error).message); }
    finally { setWorking(false); onBusy(false); }
  }
  async function executeBuild(jobId?: string) {
    if (disabled || (!jobId && buildBlockedReason)) return;
    await work(async () => {
      const pending = jobId ? await api<KnowledgeJob>(`/api/knowledge/jobs/${jobId}`) : await api<KnowledgeJob>('/api/knowledge/jobs', JSON.parse(body));
      setJob(pending); userStorage.setItem(jobKey, pending.job_id);
      try {
        type BuildResult = { graph: KnowledgeSummary | null; job: KnowledgeJob };
        const started = await api.post<AsyncJob<BuildResult>>(withBackgroundQuery(`/api/knowledge/jobs/${pending.job_id}/run`), {});
        const terminal = await pollJob(started, {
          intervalMs: 700,
          onUpdate: () => {
            api<KnowledgeJob>(`/api/knowledge/jobs/${pending.job_id}`).then(setJob).catch(() => {});
          },
        });
        const latest = await api<KnowledgeJob>(`/api/knowledge/jobs/${pending.job_id}`);
        setJob(latest);
        if (terminal.status === 'cancelled') {
          setMessage(tr('Costruzione del grafo annullata.', 'Graph build cancelled.'));
          return;
        }
        const result = assertJobCompleted(terminal, tr('Costruzione del grafo non completata.', 'Graph build did not complete.'));
        setJob(result.job);
        if (result.graph) { await refresh(result.graph.id); setMessage(tr('Grafo creato e attivato. Le versioni precedenti restano disponibili.', 'Graph created and activated. Previous versions remain available.')); }
      } finally {
        setJob(await api<KnowledgeJob>(`/api/knowledge/jobs/${pending.job_id}`));
        setPlanRevision(v => v + 1);
      }
    });
  }
  async function selectNode(id: string) {
    try { const result = await api<{ node: KnowledgeNode; labels: Record<string, string> }>(`/api/knowledge/${graphId}/nodes/${id}`); setSelection(result.node); setNodeLabels(result.labels); } catch (e) { setError((e as Error).message); }
  }
  const vectorBody = { max_api_calls: maxCalls, max_estimated_tokens: maxTokens, max_seconds: maxSeconds };
  async function inspectVectors() { await work(async () => setVectorPlan(await api<KnowledgeVectorPlan>(`/api/knowledge/${graphId}/vectors/plan`, vectorBody))); }
  async function prepareVectors() {
    await work(async () => {
      type VectorResult = { dimensions: number; ledger: { requests_attempted: number; cost_reported_usd: number | null } };
      try {
        const terminal = await startAndPollJob<VectorResult>(
          `/api/knowledge/${graphId}/vectors`,
          vectorBody,
          { onUpdate: setVectorJob },
        );
        if (terminal.status === 'cancelled') {
          setMessage(tr('Preparazione embedding del grafo annullata.', 'Graph embeddings preparation cancelled.'));
          return;
        }
        const result = assertJobCompleted(terminal, tr('Preparazione vettori non completata.', 'Vector preparation did not complete.'));
        await reloadView();
        setVectorPlan(await api<KnowledgeVectorPlan>(`/api/knowledge/${graphId}/vectors/plan`, vectorBody));
        setMessage(tr(`Embedding del grafo pronti · ${result.dimensions} dimensioni · ${result.ledger.requests_attempted} chiamate · ${cost(result.ledger.cost_reported_usd)} USD riportati.`, `Graph embeddings ready · ${result.dimensions} dimensions · ${result.ledger.requests_attempted} calls · ${cost(result.ledger.cost_reported_usd)} USD reported.`));
      } finally {
        setVectorJob(null);
      }
    });
  }
  async function queryGraph(): Promise<Graph> {
    const graph = await api<Graph>(`/api/graphs/template/${agentEnabled ? 'agent_graphrag' : 'graphrag'}?rewrite=${Boolean(rewriteEnabled && conversation)}`);
    return arranged({ ...graph, nodes: graph.nodes.map(n => ({ ...n, parameters: n.type === 'graph_retrieve' ? { ...query, knowledge_graph_id: graphId } : n.type === 'rewrite' ? rewriteConfig : n.type === 'graph_agent' ? agentConfig : n.type === 'context' ? { context_tokens: contextTokens } : n.parameters })) });
  }
  async function execute(event: React.FormEvent) {
    event.preventDefault(); if (disabled) return;
    await work(async () => { const graph = await queryGraph(); const result = await api<Run>('/api/query', { question, index_id: index.id, graph, generate, max_api_calls: 12, max_estimated_tokens: 100000, conversation_id: conversation?.id ?? null, conversation_revision: conversation?.revision ?? null }); setRun(result); await onRun(result); if (!['completed', 'retrieval_only'].includes(result.status)) setError(result.error ?? tr('Pipeline non completata.', 'Pipeline incomplete.')); });
  }
  async function useCanvas() {
    try {
      const graph = await queryGraph();
      const draftName = `GraphRAG · ${graphId.slice(0, 8)}`;
      const now = Date.now();
      userStorage.setItem(
        'ragstudio.query-graph.v1',
        JSON.stringify({ name: draftName, graph, generate, question, exampleId: '', maxCalls: 12, maxTokens: 100000, updated_at: now }),
      );
      await api
        .put('/api/graphs/draft', {
          name: draftName,
          graph,
          selected_version_id: null,
          generate,
          max_calls: 12,
          max_tokens: 100000,
          question,
          example_id: '',
          updated_at: now,
        })
        .catch(() => {});
      onUseGraph();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const n = (key: string, label: string, min: number, max: number, step = 1, optional = false) => <label>{label}<input type="number" aria-label={label} min={min} max={max} step={step} disabled={disabled} value={config[key] == null ? '' : Number(config[key])} placeholder={optional ? tr('Tutti', 'All') : ''} onChange={e => change(key, e.target.value === '' && optional ? null : Number(e.target.value))}/></label>;
  const choice = (key: string, label: string, values: [string, string][]) => <label>{label}<select aria-label={label} disabled={disabled} value={String(config[key] ?? '')} onChange={e => change(key, e.target.value)}>{values.map(([value, text]) => <option value={value} key={value}>{text}</option>)}</select></label>;
  const text = (key: string, label: string, placeholder = '', csv = false) => csv ? <CommaList label={label} value={config[key]} onChange={v => change(key, v)} disabled={disabled} placeholder={placeholder}/> : <label>{label}<input aria-label={label} disabled={disabled} value={String(config[key] ?? '')} placeholder={placeholder} onChange={e => change(key, e.target.value || null)}/></label>;
  const bool = (key: string, label: string) => <label className="studio-checkbox"><input type="checkbox" aria-label={label} disabled={disabled} checked={config[key] === true} onChange={e => change(key, e.target.checked)}/>{label}</label>;
  const sources = (evidence: KnowledgeEvidence[]) => <div className="knowledge-evidence">{evidence.map((e, i) => <div key={`${e.chunk_id}-${i}`}><blockquote>{e.quote}</blockquote><button className="text-button" onClick={() => onOpenSource(`/api/knowledge/${graphId}/source/${e.chunk_id}?start=${e.source.start}&end=${e.source.end}`)}><BookOpen size={13}/>{tr('Fonte originale', 'Source')} · {e.source.start}–{e.source.end}<ArrowRight size={12}/></button></div>)}</div>;
  const trace = run?.retrieval?.graph ?? null;
  const selectedNode = selection && 'label' in selection ? selection : null;
  const selectedEdge = selection && 'target' in selection ? selection : null;
  const label = (id: string) => nodeLabels[id] ?? id.slice(0, 10);

  return <div className="knowledge-studio">
    {(error || message) && <div role={error ? 'alert' : 'status'} className={`studio-alert ${error ? 'error' : ''}`}><span>{error || message}</span><button aria-label={tr('Chiudi messaggio GraphRAG', 'Dismiss GraphRAG notice')} onClick={() => { setError(''); setMessage(''); }}><X size={15}/></button></div>}
    <section className="panel knowledge-builder"><div className="knowledge-heading"><div><span className="eyebrow">{tr('01 / COSTRUISCI', '01 / BUILD')}</span><h2>{tr('Dal documento alle relazioni.', 'From documents to relationships.')}</h2><p>{tr(`Un grafo versionato sull’indice «${index.name || `v.${index.id.slice(0, 8)}`}». Entità, relazioni e comunità conservano le fonti.`, `Versioned graph on index «${index.name || `v.${index.id.slice(0, 8)}`}». Entities, edges, and communities keep source provenance.`)}</p>{indexVersions.length > 1 && onSwitchIndex && <select aria-label={tr('Cambia indice attivo per GraphRAG', 'Switch active index for GraphRAG')} disabled={disabled} value={index.id} onChange={e => void onSwitchIndex(e.target.value)}>{indexVersions.map(v => <option key={v.id} value={v.id}>{v.name ? `${v.name} · ` : ''}{v.documents} {tr('doc', 'docs')} · {v.id.slice(0, 8)}</option>)}</select>}</div><Network size={27}/></div>
      <div className="knowledge-methods">{catalog?.methods.map(method => <button key={method.id} className={config.method === method.id ? 'selected' : ''} disabled={disabled} onClick={() => change('method', method.id)}><strong>{method.label}</strong><small>{method.description}</small><span>{method.paid ? tr('Estrazione con Provider AI', 'Extraction via AI Provider') : tr('Calcolo locale · nessuna chiamata AI', 'Local computation · zero AI calls')}</span></button>)}</div>
      <div className="knowledge-build-grid"><div className="knowledge-field-group"><strong>{tr('Documenti e campionamento', 'Documents and sampling')}</strong><label>{tr('Documenti del grafo', 'Graph documents')}<select aria-label={tr('Documenti del grafo', 'Graph documents')} multiple disabled={disabled} value={(config.document_names ?? []) as string[]} onChange={e => change('document_names', Array.from(e.target.selectedOptions).map(o => o.value))}>{index.names.map(name => <option value={name} key={name}>{name.replace(/^documents\//, '')}</option>)}</select></label><button className="text-button" disabled={disabled} onClick={() => change('document_names', [])}>{tr('Usa l’intero corpus', 'Use full corpus')}</button><small>{((config.document_names ?? []) as string[]).length || index.documents} {tr('documenti selezionati. Lista vuota: intero corpus.', 'documents selected. Empty = full corpus.')}</small>{n('max_chunks', tr('Limite chunk da elaborare', 'Max chunks to process'), 1, 2000, 1, true)}{choice('sampling', tr('Se si limita il corpus', 'When corpus is capped'), [['first', tr('Primi chunk in ordine', 'First chunks in order')], ['uniform', tr('Campione uniforme', 'Uniform sample')]])}{bool('include_structure', tr('Includi documento → sezioni → chunk', 'Include document → sections → chunks'))}</div>
        <div className="knowledge-field-group"><strong>{llm ? tr('Estrazione di entità e relazioni', 'Entity & relation extraction') : tr('Entità e co-occorrenze', 'Entities & co-occurrences')}</strong>
          {!llm && config.method !== 'structure' && <>{choice('term_mode', tr('Riconoscimento dei termini', 'Term recognition'), [['technical', tr('Identificatori tecnici', 'Technical identifiers')], ['capitalized', tr('Nomi con iniziale maiuscola', 'Capitalized names')], ['keywords', tr('Parole chiave per frequenza', 'Frequent keywords')], ['custom', tr('Dizionario esplicito', 'Explicit dictionary')]])}{text('custom_terms', tr('Dizionario termini', 'Term dictionary'), tr('termine1, termine2, …', 'term1, term2, …'), true)}{text('stopwords', tr('Termini da escludere', 'Stopwords'), tr('Termini separati da virgole', 'Comma-separated terms'), true)}{choice('cooccurrence_window', tr('Finestra di co-occorrenza', 'Co-occurrence window'), [['sentence', tr('Stessa frase', 'Same sentence')], ['chunk', tr('Stesso chunk', 'Same chunk')]])}{n('min_mentions', tr('Menzioni minime nel corpus', 'Min mentions in corpus'), 1, 100)}<small>{tr('Un arco CO_OCCURS registra la presenza nello stesso testo. Non implica una relazione causale o un fatto estratto.', 'A CO_OCCURS edge records co-presence only; it does not imply causality or a mined fact.')}</small></>}
          {llm && <>{text('model', tr('Modello estrazione GraphRAG', 'GraphRAG extraction model'), status.model)}{config.method === 'llm_schema' && <>{text('entity_types', tr('Schema tipi entità', 'Entity types schema'), 'API, CLASS, FUNCTION', true)}{text('relation_types', tr('Schema tipi relazioni', 'Relation types schema'), 'USES, RETURNS, PART_OF', true)}</>}{n('min_confidence', tr('Confidenza minima estrazione', 'Min extraction confidence'), 0, 1, .05)}{n('gleaning_passes', tr('Passate aggiuntive di estrazione', 'Extra extraction passes'), 0, 2)}{n('extraction_output_tokens', tr('Token massimi per estrazione', 'Max extraction tokens'), 512, 4096, 128)}{bool('directed_relations', tr('Relazioni orientate', 'Directed relations'))}{bool('require_relation_mentions', tr('Richiedi entrambi i nomi nella citazione', 'Require both entity names in quote'))}{bool('include_cooccurrence', tr('Aggiungi anche co-occorrenze', 'Also add co-occurrences'))}<small>{tr('Accetto solo citazioni letterali presenti nel chunk. La confidenza del modello non è una verifica fattuale.', 'Only verbatim chunk quotes are accepted. Model confidence is not factual verification.')}</small></>}
          {config.method === 'structure' && <p>{tr('Costruisce la gerarchia documento, sezione e chunk dai metadati già presenti. Non estrae automaticamente entità semantiche.', 'Builds document → section → chunk hierarchy from existing metadata without extracting semantic entities.')}</p>}
        </div>
        <div className="knowledge-field-group"><strong>{tr('Comunità e sintesi', 'Communities & summaries')}</strong>{choice('community_method', tr('Algoritmo comunità', 'Community algorithm'), [['louvain', tr('Louvain · gerarchico', 'Louvain · hierarchical')], ['components', tr('Componenti connesse', 'Connected components')], ['label_propagation', 'Label propagation']])}{config.community_method === 'louvain' && <>{n('community_resolution', tr('Risoluzione Louvain', 'Louvain resolution'), .1, 4, .1)}{n('community_levels', tr('Livelli di comunità', 'Community levels'), 1, 4)}</>}{n('random_seed', tr('Seed riproducibile', 'Reproducible seed'), 0, 2147483647)}{choice('summary_mode', tr('Sintesi delle comunità', 'Community summaries'), [['extractive', tr('Estrattiva · frasi originali', 'Extractive · source sentences')], ['llm', tr('Sintesi LLM · Provider AI', 'LLM summary · AI Provider')], ['none', tr('Solo etichette', 'Labels only')]])}{config.summary_mode === 'llm' && <>{n('max_summary_calls', tr('Massimo sintesi LLM', 'Max LLM summaries'), 1, 100)}{n('summary_output_tokens', tr('Token massimi per sintesi', 'Max summary tokens'), 128, 1536, 128)}<small>{tr('I gruppi oltre il limite mantengono una sintesi estrattiva.', 'Groups beyond the cap fall back to extractive summaries.')}</small></>}{n('community_source_chunks', tr('Chunk fonte per sintesi', 'Source chunks per summary'), 1, 10)}</div>
      </div>
      <details className="knowledge-advanced"><summary><Settings2 size={14}/>{tr('Normalizzazione, schema e limiti del grafo', 'Normalization, schema & graph limits')}</summary><div className="knowledge-build-grid"><div className="knowledge-field-group">{bool('merge_case', tr('Unisci nomi ignorando maiuscole', 'Case-insensitive merge'))}{bool('merge_by_type', tr('Mantieni distinti i tipi di entità', 'Keep entity types distinct'))}<label>{tr('Alias → nome canonico (JSON)', 'Alias → canonical name (JSON)')}<textarea aria-label="Alias GraphRAG" disabled={disabled} value={aliasesText} onChange={e => { setAliasesText(e.target.value); try { const aliases = JSON.parse(e.target.value); if (!aliases || Array.isArray(aliases) || typeof aliases !== 'object' || Object.values(aliases).some(v => typeof v !== 'string')) throw new Error(); change('aliases', aliases); setAliasesError(''); } catch { setAliasesError(tr('Gli alias devono essere un oggetto JSON con nomi testuali.', 'Aliases must be a JSON object mapping strings to canonical names.')); } }}/></label>{aliasesError && <small role="alert">{aliasesError}</small>}</div><div className="knowledge-field-group">{n('max_entities_per_chunk', tr('Massimo entità per chunk', 'Max entities per chunk'), 2, 40)}{n('max_relations_per_chunk', tr('Massimo relazioni per chunk', 'Max relations per chunk'), 1, 80)}{n('max_nodes', tr('Limite nodi del grafo', 'Graph node limit'), 10, 10000, 10)}{n('max_edges', tr('Limite archi del grafo', 'Graph edge limit'), 10, 50000, 10)}{n('evidence_limit', tr('Citazioni salvate per nodo o arco', 'Citations stored per node/edge'), 1, 10)}</div><div className="knowledge-field-group">{text('cache_revision', tr('Versione cache estrazione', 'Extraction cache version'), 'v1')}<label>{tr('Istruzioni aggiuntive per estrattore', 'Additional extractor instructions')}<textarea aria-label={tr('Istruzioni estrattore', 'Extractor instructions')} maxLength={2000} disabled={disabled} value={String(config.instructions ?? '')} onChange={e => change('instructions', e.target.value)}/></label><small>{tr('I limiti di nodi e archi interrompono il lavoro prima di pubblicare una versione incompleta. La cache conserva le estrazioni valide già ottenute.', 'Node/edge caps abort before publishing partial graphs. Cache preserves valid completed extractions.')}</small></div></div></details>
      <div className="knowledge-budget"><label>{tr('Massimo chiamate API', 'Max API calls')}<input aria-label={tr('Budget chiamate costruzione', 'Build call budget')} type="number" min={1} max={500} disabled={disabled} value={maxCalls} onChange={e => setMaxCalls(Number(e.target.value))}/></label><label>{tr('Budget token stimati', 'Estimated token budget')}<input aria-label={tr('Budget token costruzione', 'Build token budget')} type="number" min={1000} max={5000000} step={1000} disabled={disabled} value={maxTokens} onChange={e => setMaxTokens(Number(e.target.value))}/></label><label>{tr('Tempo massimo (secondi)', 'Max time (seconds)')}<input aria-label={tr('Tempo massimo costruzione', 'Build max time')} type="number" min={30} max={900} disabled={disabled} value={maxSeconds} onChange={e => setMaxSeconds(Number(e.target.value))}/></label><button className="primary-button" disabled={!!buildBlockedReason} aria-describedby="knowledge-build-status" title={buildBlockedReason || tr('Crea il grafo con il piano mostrato', 'Build graph using this plan')} onClick={() => executeBuild()}>{working ? <LoaderCircle className="spin" size={15}/> : <Network size={15}/>}{tr('Crea grafo', 'Build graph')}</button></div>
      <p id="knowledge-build-status" role="status" className="knowledge-build-status">{buildBlockedReason || tr('Pronto: puoi creare il grafo con le impostazioni e il budget mostrati.', 'Ready: you can build the graph with the shown settings and budget.')}</p>{(!catalog || !!planError) && <button type="button" className="secondary-button" disabled={disabled} onClick={retryPlan}>{tr('Ricalcola piano', 'Recompute plan')}</button>}
      <div className={`knowledge-plan ${activePlan && !activePlan.within_budget ? 'over-budget' : ''}`} role="status">{aliasesError || planError || (activePlan ? `${activePlan.selected_chunks}/${activePlan.available_chunks} ${tr('chunk', 'chunks')} · ${activePlan.documents} ${tr('documenti', 'documents')} · ${activePlan.cached_extractions} ${tr('estrazioni in cache · fino a', 'cached extractions · up to')} ${activePlan.max_api_calls_estimate} ${tr('chiamate', 'calls')} · ${activePlan.token_upper_bound_estimate.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US')} ${tr('token stimati', 'est. tokens')}${activePlan.within_budget ? '' : tr(' · Aumenta il budget o riduci il perimetro', ' · Increase budget or reduce scope')}` : tr('Calcolo del piano…', 'Computing plan…'))}<small>{activePlan?.note} {tr('Modificare le impostazioni non avvia chiamate AI.', 'Editing settings makes zero AI calls.')}</small></div>
      {job && <div className="knowledge-progress" role="status"><strong>{job.status} · {job.phase}</strong><progress value={job.processed_chunks} max={job.plan?.selected_chunks || 1}/><span>{job.processed_chunks}/{job.plan?.selected_chunks} {tr('chunk', 'chunks')} · {job.ledger?.requests_attempted ?? 0} {tr('richieste · costo riportato', 'requests · reported cost')} {cost(job.ledger?.cost_reported_usd)} USD · {job.rejected_rows ?? 0} {tr('righe scartate', 'rows rejected')}</span>{job.error && <p>{job.error}</p>}{job.status === 'running' && <button type="button" className="secondary-button" onClick={() => cancelJob(job.job_id).then(() => setMessage(tr('Interruzione richiesta. La chiamata corrente viene completata e contabilizzata.', 'Stop requested. Current request completes and is logged.'))).catch(e => setError(e.message))}><Square size={13}/>{tr('Interrompi dopo la chiamata corrente', 'Stop after current call')}</button>}{job.status === 'pending' && <button className="secondary-button" disabled={disabled} onClick={() => executeBuild(job.job_id)}>{tr('Avvia preparazione in attesa', 'Start pending build')}</button>}</div>}
    </section>

    <section className="panel knowledge-explorer"><div className="knowledge-heading"><div><span className="eyebrow">{tr('02 / ESPLORA', '02 / EXPLORE')}</span><h2>{tr('Una mappa con le sue fonti.', 'A knowledge map grounded in sources.')}</h2></div><div className="knowledge-version-actions"><select aria-label={tr('Versione GraphRAG', 'GraphRAG version')} disabled={disabled} value={graphId} onChange={e => setGraphId(e.target.value)}><option value="">{tr('Seleziona un grafo…', 'Select a graph…')}</option>{versions.map(v => <option key={v.id} value={v.id}>{knowledgeMethodLabel(v.method, locale)} · {v.nodes} {tr('nodi', 'nodes')} · {v.id.slice(0, 8)}{v.id === activeId ? tr(' · attivo', ' · active') : ''}</option>)}</select>{view && <><button className="secondary-button" disabled={disabled || graphId === activeId} onClick={() => work(async () => { await api(`/api/knowledge/${graphId}/activate`, {}); setActiveId(graphId); })}>{graphId === activeId ? <Check size={14}/> : <Play size={14}/>}{tr('Attiva', 'Activate')}</button><button className="secondary-button" disabled={disabled} onClick={() => { setConfig(view.summary.config); setAliasesText(JSON.stringify(view.summary.config.aliases ?? {}, null, 2)); setAliasesError(''); }}>{tr('Riprendi impostazioni', 'Load settings')}</button><a className="studio-icon-button" aria-label={tr('Esporta grafo di conoscenza', 'Export knowledge graph')} title={tr('Esporta JSON completo', 'Export full JSON')} href={`/api/knowledge/${graphId}/export`}><ArrowDownToLine size={17}/></a></>}</div></div>
      {!view ? <div className="knowledge-empty"><Network size={34}/><h3>{graphId ? tr('Caricamento del grafo…', 'Loading graph…') : tr('Costruisci il primo grafo', 'Build your first graph')}</h3><p>{tr('Puoi iniziare da un solo documento con struttura o co-occorrenze, senza chiamate AI.', 'Start from a single document using structure or co-occurrences with zero AI calls.')}</p></div> : <>
        <div className="knowledge-stats"><span><b>{view.summary.nodes}</b> {tr('nodi', 'nodes')}</span><span><b>{view.summary.edges}</b> {tr('archi', 'edges')}</span><span><b>{view.summary.entity_nodes}</b> {tr('entità', 'entities')}</span><span><b>{view.summary.communities}</b> {tr('comunità', 'communities')}</span><span><b>{view.summary.chunks}</b> {tr('chunk fonte', 'source chunks')}</span><span className="tag">{knowledgeMethodLabel(view.summary.method, locale)} · {graphId.slice(0, 8)}</span></div>
        <div className="knowledge-display-settings"><label><Search size={14}/><input aria-label={tr('Cerca nodo nel grafo', 'Search graph node')} value={nodeSearch} placeholder={tr('Cerca anche fuori dalla vista…', 'Search nodes beyond current view…')} onChange={e => setNodeSearch(e.target.value)}/></label><select aria-label={tr('Apri nodo del grafo', 'Open graph node')} value="" onChange={e => { if (e.target.value) selectNode(e.target.value); }}><option value="">{tr('Apri un’entità o un nodo…', 'Open entity or node…')}</option>{nodeChoices.map(n => <option value={n.id} key={n.id}>{n.label}</option>)}</select><label>{tr('Nodi in vista', 'Visible nodes')}<select aria-label={tr('Limite nodi visualizzati', 'Visible node limit')} value={limit} onChange={e => setLimit(Number(e.target.value))}><option value={50}>50</option><option value={100}>100</option><option value={200}>200</option></select></label></div>
        <div className="knowledge-view-grid"><KnowledgeCanvas view={view} trace={trace} selected={selection?.id ?? null} onNode={n => { setSelection(n); }} onEdge={setSelection}/><aside className="knowledge-inspector"><span className="eyebrow">{tr('ISPEZIONA UNA FONTE', 'INSPECT SOURCE')}</span>{selectedNode ? <><h3>{selectedNode.label}</h3><span className="tag">{selectedNode.entity_type || selectedNode.kind}</span><p>{selectedNode.description || tr(`${selectedNode.mentions} menzioni in ${selectedNode.chunk_ids.length} chunk.`, `${selectedNode.mentions} mentions in ${selectedNode.chunk_ids.length} chunks.`)}</p>{selectedNode.aliases.length > 0 && <p>{tr('Alias:', 'Aliases:')} {selectedNode.aliases.join(', ')}</p>}<div className="knowledge-path-buttons"><button className="secondary-button" onClick={() => setQuery(q => ({ ...q, search_mode: 'paths', path_source: selectedNode.id }))}>{tr('Origine percorso', 'Path start')}</button><button className="secondary-button" onClick={() => setQuery(q => ({ ...q, search_mode: 'paths', path_target: selectedNode.id }))}>{tr('Destinazione', 'Path end')}</button></div>{sources(selectedNode.evidence)}</> : selectedEdge ? <><h3>{selectedEdge.kind}</h3><p>{label(selectedEdge.source)} {selectedEdge.directed ? '→' : '↔'} {label(selectedEdge.target)}</p><p>{tr('Peso', 'Weight')} {selectedEdge.weight.toFixed(2)} · {tr('confidenza', 'confidence')} {selectedEdge.confidence.toFixed(2)}</p><small>{tr('La confidenza non è una probabilità calibrata.', 'Confidence is not a calibrated probability.')}</small>{sources(selectedEdge.evidence)}</> : <><Network size={28}/><h3>{tr('Seleziona un nodo o un arco', 'Select a node or edge')}</h3><p>{tr('Leggi le citazioni letterali che sostengono il collegamento e apri il documento originale.', 'Read verbatim citations backing the link and open the source document.')}</p><small>{tr('Colori: comunità al livello 0.', 'Colors: level-0 communities.')}<br/>{tr('Verde: nodi di ingresso.', 'Green: seed nodes.')}<br/>{tr('Arancione: archi attraversati.', 'Orange: traversed edges.')}</small></>}</aside></div>
        {view.display_truncated && <p className="knowledge-view-note">{tr(`Vista limitata ai ${view.nodes.length} nodi più collegati e a ${view.edges.length} archi. Ricerca e traversata usano l’intero grafo; l’esportazione include tutti i dati.`, `View capped at top ${view.nodes.length} connected nodes and ${view.edges.length} edges. Search uses the full graph.`)}</p>}
        <details className="knowledge-advanced"><summary>{tr('Comunità, gerarchia e sintesi', 'Communities, hierarchy & summaries')} ({view.communities.length})</summary><div className="knowledge-community-grid">{view.communities.map(c => <article key={c.id}><span className="tag">{tr('Livello', 'Level')} {c.level} · {c.node_ids.length} {tr('nodi', 'nodes')} · {c.summary_kind === 'llm' ? tr('Sintesi LLM', 'LLM summary') : c.summary_kind === 'none' ? tr('Etichette', 'Labels') : tr('Sintesi estrattiva', 'Extractive summary')}</span><h3>{c.label}</h3><p>{c.summary || tr('Nessuna sintesi richiesta.', 'No summary requested.')}</p>{c.parent_id && <small>{tr('Gruppo superiore', 'Parent group')} {c.parent_id.slice(0, 8)}</small>}<small>{c.chunk_ids.length} {tr('chunk fonte · sintesi usata per orientare la ricerca', 'source chunks · summary used for routing')}</small></article>)}</div></details>
        <div className="knowledge-vectors"><div><strong>{view.summary.vector_ready ? tr('Embedding del grafo pronti', 'Graph embeddings ready') : tr('Ricerca semantica di entità e comunità', 'Semantic search for entities & communities')}</strong><p>{tr('Indice separato dagli embedding dei chunk. Le modalità lessicali funzionano subito.', 'Separate from chunk embeddings. Lexical modes work immediately.')}</p>{vectorPlan && <small>{vectorPlan.items} {tr('testi', 'items')} · {vectorPlan.cached_texts} {tr('in cache · fino a', 'cached · up to')} {vectorPlan.calls} {tr('chiamate · stima massima', 'calls · max est.')} {cost(vectorPlan.cost_upper_bound_estimate_usd)} USD</small>}{vectorJob?.status === 'running' && <small>{tr('Embedding in corso:', 'Embedding in progress:')} {formatJobProgress(vectorJob, locale)}</small>}</div><button type="button" className="secondary-button" disabled={disabled} onClick={inspectVectors}>{tr('Calcola piano embedding', 'Compute embedding plan')}</button>{vectorJob?.status === 'running' ? <button type="button" className="secondary-button" onClick={() => cancelJob(vectorJob.job_id).catch(e => setError(e.message))}><Square size={13}/>{tr('Annulla embedding', 'Cancel embeddings')}</button> : vectorPlan && !view.summary.vector_ready && <button type="button" className="primary-button" disabled={disabled || !vectorPlan.within_budget || !(status.semantic?.embedding_configured ?? status.llm_configured)} onClick={prepareVectors}>{tr('Prepara embedding grafo', 'Prepare graph embeddings')}</button>}</div>
      </>}
    </section>
    {view && <form className="panel knowledge-search" onSubmit={execute}><div className="knowledge-heading"><div><span className="eyebrow">{tr('03 / CERCA E ATTRAVERSA', '03 / SEARCH & TRAVERSE')}</span><h2>{tr('Segui le relazioni.', 'Follow relationships.')}</h2><p>{tr('Le risposte ricevono i chunk originali recuperati dal grafo, con le citazioni già usate dal RAG.', 'Answers receive original source chunks retrieved via the graph with grounded citations.')}</p></div><button type="button" className="secondary-button" disabled={disabled} onClick={useCanvas}><GitBranch size={15}/>{tr('Usa nel canvas', 'Open in canvas')}</button></div><div className="rewrite-toggle"><label className="studio-checkbox"><input type="checkbox" aria-label={tr('Rewrite conversazionale GraphRAG', 'GraphRAG conversational rewrite')} disabled={disabled} checked={rewriteEnabled} onChange={e => setRewriteEnabled(e.target.checked)}/>{tr('Rewrite con memoria della chat', 'Rewrite with chat memory')}</label><small>{conversation ? conversation.title : tr('Seleziona o crea una chat per attivarlo', 'Select or create a chat to enable')}</small></div>{rewriteEnabled && conversation && <details className="knowledge-advanced"><summary>{tr('Impostazioni Rewrite', 'Rewrite settings')}</summary><RewriteFields value={rewriteConfig} onChange={(key, value) => setRewriteConfig(c => ({ ...c, [key]: value }))} disabled={disabled} model={status.model}/></details>}<div className="agent-toggle"><label className="studio-checkbox"><input type="checkbox" aria-label={tr('Agent Graph automatico', 'Automatic Agent Graph')} disabled={disabled} checked={agentEnabled} onChange={e => setAgentEnabled(e.target.checked)}/>{tr('Agent Graph · scegli la ricerca per ogni domanda', 'Agent Graph · choose search mode per query')}</label><small>{tr('1 decisione Provider AI aggiuntiva. La configurazione manuale resta disponibile.', '1 extra AI Provider call. Manual config remains available.')}</small></div>{agentEnabled && <GraphAgentFields value={agentConfig} onChange={(key, value) => setAgentConfig(c => ({ ...c, [key]: value }))} disabled={disabled} model={status.model}/>}<details className="agent-manual" open={!agentEnabled}><summary>{agentEnabled ? tr('Configurazione manuale, filtri e fallback', 'Manual settings, filters & fallback') : tr('Impostazioni di ricerca', 'Search settings')}</summary><KnowledgeFields key={graphId} value={query} onChange={changeQuery} indexId={index.id} documentNames={index.names} disabled={disabled}/></details><label className="knowledge-question">{tr('Domanda GraphRAG', 'GraphRAG question')}<textarea aria-label={tr('Domanda GraphRAG', 'GraphRAG question')} placeholder={tr('Fai una domanda sulle entità e relazioni del tuo corpus…', 'Ask a question about entities and relationships in your corpus…')} disabled={disabled} value={question} maxLength={4000} onChange={e => setQuestion(e.target.value)}/></label><div className="knowledge-budget"><label className="studio-checkbox"><input type="checkbox" aria-label={tr('Genera risposta GraphRAG', 'Generate GraphRAG answer')} disabled={disabled} checked={generate} onChange={e => setGenerate(e.target.checked)}/>{tr('Genera risposta con Provider AI', 'Generate answer via AI Provider')}</label><label>{tr('Budget contesto GraphRAG', 'GraphRAG context budget')}<input type="number" aria-label={tr('Budget contesto GraphRAG', 'GraphRAG context budget')} min={128} max={8000} step={1} value={contextTokens} disabled={disabled} onChange={e => setContextTokens(Number(e.target.value))}/></label><button type="submit" className="primary-button" disabled={disabled || !question.trim() || (generate && !status.llm_configured)}>{working ? <LoaderCircle size={15} className="spin"/> : <Play size={15}/>}{tr('Esegui GraphRAG', 'Run GraphRAG')}</button></div><p className="knowledge-view-note">{tr('Fino a 12 chiamate e 100.000 token stimati per query. Per multi-query, HyDE, MMR, reranking e budget personalizzati usa il canvas.', 'Up to 12 calls and 100,000 est. tokens per query. Use Flowgraph Studio for multi-query, HyDE, MMR, or reranking.')}</p>
      {run && <RewriteResult value={run.rewrite}/>}
      {run && <GraphAgentResult decision={run.agent_decision}/>}
      {run && <div className="knowledge-query-result"><div><strong>{run.status} · {run.retrieved.length} {tr('chunk', 'chunks')} · {trace?.visited_node_ids.length ?? 0} {tr('nodi visitati', 'nodes visited')} · {trace?.visited_edge_ids.length ?? 0} {tr('archi attraversati', 'edges traversed')}</strong><button type="button" className="text-button" onClick={onOpenResult}>{tr('Apri risposta, chunk e metriche', 'Open answer, chunks & metrics')}<ArrowRight size={14}/></button></div><p>{run.answer?.text ?? run.error ?? tr('Recupero completato. I nodi e gli archi in vista sono evidenziati nella mappa.', 'Retrieval completed. Visited nodes and edges are highlighted in the graph.')}</p><small>{run.pipeline?.requests_attempted ?? 0} {tr('chiamate API', 'API calls')} · {cost(run.pipeline?.cost_reported_usd)} {tr('USD riportati', 'USD reported')}{trace?.truncated ? tr(' · Raggiunto un limite di esplorazione', ' · Traversal cap reached') : ''}</small>{trace?.pagerank && <small>PageRank: {trace.pagerank.iterations} {tr('iterazioni', 'iterations')} · {trace.pagerank.converged ? tr('convergenza raggiunta', 'converged') : tr('limite iterazioni', 'iteration cap reached')}</small>}{!!trace?.paths.length && <ol>{trace.paths.map((path, i) => <li key={i}>{path.map(label).join(' → ')}</li>)}</ol>}{trace?.seeds.length ? <p>{tr('Nodi di ingresso:', 'Seed nodes:')} {trace.seeds.map(s => s.label).join(', ')}</p> : null}</div>}
    </form>}
  </div>;
}
