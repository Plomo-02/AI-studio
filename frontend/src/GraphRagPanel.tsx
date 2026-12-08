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

const cost = (value: number | null | undefined) => value == null ? 'non riportato' : `$${value.toFixed(6)}`;
const jobKey = 'ragstudio.knowledge-job.v1';

export function GraphRagPanel({ status, locked, lastRun, conversation, onBusy, onRun, onOpenResult, onOpenSource, onUseGraph }: {
  conversation: Conversation | null; status: Status; locked: boolean; lastRun: Run | null; onBusy: (busy: boolean) => void; onRun: (run: Run) => Promise<void>;
  onOpenResult: () => void; onOpenSource: (path: string) => void; onUseGraph: () => void;
}) {
  const { tr } = useUIPreferences();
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
  const [question, setQuestion] = useState(previousRun?.question ?? 'How do BackgroundTasks and add_task work?');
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
        const next = await api<KnowledgeCatalog>('/api/knowledge/catalog');
        setCatalog(next); setConfig({ ...next.build_defaults, document_names: [index.names.find(n => n.includes('background-tasks')) ?? index.names[0]] });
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
    api<KnowledgeCatalog>('/api/knowledge/catalog').then(c => {
      setCatalog(c); setConfig({ ...c.build_defaults, document_names: [index.names.find(n => n.includes('background-tasks')) ?? index.names[0]] });
      setQuery({ ...c.query_defaults, ...previousParams }); setAgentConfig({ ...c.agent_defaults, ...previousRun?.graph?.nodes.find(n => n.type === 'graph_agent')?.parameters });
    }).catch(e => setError(e.message));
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
  }, [body, catalog, aliasesError, planRevision]);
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
          setMessage('Costruzione del grafo annullata.');
          return;
        }
        const result = assertJobCompleted(terminal, 'Costruzione del grafo non completata.');
        setJob(result.job);
        if (result.graph) { await refresh(result.graph.id); setMessage('Grafo creato e attivato. Le versioni precedenti restano disponibili.'); }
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
          setMessage('Preparazione embedding del grafo annullata.');
          return;
        }
        const result = assertJobCompleted(terminal, 'Preparazione vettori non completata.');
        await reloadView();
        setVectorPlan(await api<KnowledgeVectorPlan>(`/api/knowledge/${graphId}/vectors/plan`, vectorBody));
        setMessage(`Embedding del grafo pronti · ${result.dimensions} dimensioni · ${result.ledger.requests_attempted} chiamate · ${cost(result.ledger.cost_reported_usd)} USD riportati.`);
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
    await work(async () => { const graph = await queryGraph(); const result = await api<Run>('/api/query', { question, index_id: index.id, graph, generate, max_api_calls: 12, max_estimated_tokens: 100000, conversation_id: conversation?.id ?? null, conversation_revision: conversation?.revision ?? null }); setRun(result); await onRun(result); if (!['completed', 'retrieval_only'].includes(result.status)) setError(result.error ?? 'Pipeline non completata.'); });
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
  const n = (key: string, label: string, min: number, max: number, step = 1, optional = false) => <label>{label}<input type="number" aria-label={label} min={min} max={max} step={step} disabled={disabled} value={config[key] == null ? '' : Number(config[key])} placeholder={optional ? 'Tutti' : ''} onChange={e => change(key, e.target.value === '' && optional ? null : Number(e.target.value))}/></label>;
  const choice = (key: string, label: string, values: [string, string][]) => <label>{label}<select aria-label={label} disabled={disabled} value={String(config[key] ?? '')} onChange={e => change(key, e.target.value)}>{values.map(([value, text]) => <option value={value} key={value}>{text}</option>)}</select></label>;
  const text = (key: string, label: string, placeholder = '', csv = false) => csv ? <CommaList label={label} value={config[key]} onChange={v => change(key, v)} disabled={disabled} placeholder={placeholder}/> : <label>{label}<input aria-label={label} disabled={disabled} value={String(config[key] ?? '')} placeholder={placeholder} onChange={e => change(key, e.target.value || null)}/></label>;
  const bool = (key: string, label: string) => <label className="studio-checkbox"><input type="checkbox" aria-label={label} disabled={disabled} checked={config[key] === true} onChange={e => change(key, e.target.checked)}/>{label}</label>;
  const sources = (evidence: KnowledgeEvidence[]) => <div className="knowledge-evidence">{evidence.map((e, i) => <div key={`${e.chunk_id}-${i}`}><blockquote>{e.quote}</blockquote><button className="text-button" onClick={() => onOpenSource(`/api/knowledge/${graphId}/source/${e.chunk_id}?start=${e.source.start}&end=${e.source.end}`)}><BookOpen size={13}/>Fonte originale · {e.source.start}–{e.source.end}<ArrowRight size={12}/></button></div>)}</div>;
  const trace = run?.retrieval?.graph ?? null;
  const selectedNode = selection && 'label' in selection ? selection : null;
  const selectedEdge = selection && 'target' in selection ? selection : null;
  const label = (id: string) => nodeLabels[id] ?? id.slice(0, 10);

  return <div className="knowledge-studio">
    {(error || message) && <div role={error ? 'alert' : 'status'} className={`studio-alert ${error ? 'error' : ''}`}><span>{error || message}</span><button aria-label="Chiudi messaggio GraphRAG" onClick={() => { setError(''); setMessage(''); }}><X size={15}/></button></div>}
    <section className="panel knowledge-builder"><div className="knowledge-heading"><div><span className="eyebrow">{tr('01 / COSTRUISCI', '01 / BUILD')}</span><h2>{tr('Dal documento alle relazioni.', 'From documents to relationships.')}</h2><p>{tr(`Un grafo versionato sull’indice ${index.id.slice(0, 8)}. Entità, relazioni e comunità conservano le fonti.`, `Versioned graph on index ${index.id.slice(0, 8)}. Entities, edges, and communities keep source provenance.`)}</p></div><Network size={27}/></div>
      <div className="knowledge-methods">{catalog?.methods.map(method => <button key={method.id} className={config.method === method.id ? 'selected' : ''} disabled={disabled} onClick={() => change('method', method.id)}><strong>{method.label}</strong><small>{method.description}</small><span>{method.paid ? tr('Estrazione con Provider AI', 'Extraction via AI Provider') : tr('Calcolo locale · nessuna chiamata AI', 'Local computation · zero AI calls')}</span></button>)}</div>
      <div className="knowledge-build-grid"><div className="knowledge-field-group"><strong>Documenti e campionamento</strong><label>Documenti del grafo<select aria-label="Documenti del grafo" multiple disabled={disabled} value={(config.document_names ?? []) as string[]} onChange={e => change('document_names', Array.from(e.target.selectedOptions).map(o => o.value))}>{index.names.map(name => <option value={name} key={name}>{name.replace(/^documents\//, '')}</option>)}</select></label><button className="text-button" disabled={disabled} onClick={() => change('document_names', [])}>Usa l’intero corpus</button><small>{((config.document_names ?? []) as string[]).length || index.documents} documenti selezionati. Lista vuota: intero corpus.</small>{n('max_chunks', 'Limite chunk da elaborare', 1, 2000, 1, true)}{choice('sampling', 'Se si limita il corpus', [['first', 'Primi chunk in ordine'], ['uniform', 'Campione uniforme']])}{bool('include_structure', 'Includi documento → sezioni → chunk')}</div>
        <div className="knowledge-field-group"><strong>{llm ? 'Estrazione di entità e relazioni' : 'Entità e co-occorrenze'}</strong>
          {!llm && config.method !== 'structure' && <>{choice('term_mode', 'Riconoscimento dei termini', [['technical', 'Identificatori tecnici'], ['capitalized', 'Nomi con iniziale maiuscola'], ['keywords', 'Parole chiave per frequenza'], ['custom', 'Dizionario esplicito']])}{text('custom_terms', 'Dizionario termini', 'termine1, termine2, …', true)}{text('stopwords', 'Termini da escludere', 'Termini separati da virgole', true)}{choice('cooccurrence_window', 'Finestra di co-occorrenza', [['sentence', 'Stessa frase'], ['chunk', 'Stesso chunk']])}{n('min_mentions', 'Menzioni minime nel corpus', 1, 100)}<small>Un arco CO_OCCURS registra la presenza nello stesso testo. Non implica una relazione causale o un fatto estratto.</small></>}
          {llm && <>{text('model', 'Modello estrazione GraphRAG', status.model)}{config.method === 'llm_schema' && <>{text('entity_types', 'Schema tipi entità', 'API, CLASS, FUNCTION', true)}{text('relation_types', 'Schema tipi relazioni', 'USES, RETURNS, PART_OF', true)}</>}{n('min_confidence', 'Confidenza minima estrazione', 0, 1, .05)}{n('gleaning_passes', 'Passate aggiuntive di estrazione', 0, 2)}{n('extraction_output_tokens', 'Token massimi per estrazione', 512, 4096, 128)}{bool('directed_relations', 'Relazioni orientate')}{bool('require_relation_mentions', 'Richiedi entrambi i nomi nella citazione')}{bool('include_cooccurrence', 'Aggiungi anche co-occorrenze')}<small>Accetto solo citazioni letterali presenti nel chunk. La confidenza del modello non è una verifica fattuale.</small></>}
          {config.method === 'structure' && <p>Costruisce la gerarchia documento, sezione e chunk dai metadati già presenti. Non estrae automaticamente entità semantiche.</p>}
        </div>
        <div className="knowledge-field-group"><strong>Comunità e sintesi</strong>{choice('community_method', 'Algoritmo comunità', [['louvain', 'Louvain · gerarchico'], ['components', 'Componenti connesse'], ['label_propagation', 'Label propagation']])}{config.community_method === 'louvain' && <>{n('community_resolution', 'Risoluzione Louvain', .1, 4, .1)}{n('community_levels', 'Livelli di comunità', 1, 4)}</>}{n('random_seed', 'Seed riproducibile', 0, 2147483647)}{choice('summary_mode', 'Sintesi delle comunità', [['extractive', 'Estrattiva · frasi originali'], ['llm', 'Sintesi LLM · Provider AI'], ['none', 'Solo etichette']])}{config.summary_mode === 'llm' && <>{n('max_summary_calls', 'Massimo sintesi LLM', 1, 100)}{n('summary_output_tokens', 'Token massimi per sintesi', 128, 1536, 128)}<small>I gruppi oltre il limite mantengono una sintesi estrattiva.</small></>}{n('community_source_chunks', 'Chunk fonte per sintesi', 1, 10)}</div>
      </div>
      <details className="knowledge-advanced"><summary><Settings2 size={14}/>Normalizzazione, schema e limiti del grafo</summary><div className="knowledge-build-grid"><div className="knowledge-field-group">{bool('merge_case', 'Unisci nomi ignorando maiuscole')}{bool('merge_by_type', 'Mantieni distinti i tipi di entità')}<label>Alias → nome canonico (JSON)<textarea aria-label="Alias GraphRAG" disabled={disabled} value={aliasesText} onChange={e => { setAliasesText(e.target.value); try { const aliases = JSON.parse(e.target.value); if (!aliases || Array.isArray(aliases) || typeof aliases !== 'object' || Object.values(aliases).some(v => typeof v !== 'string')) throw new Error(); change('aliases', aliases); setAliasesError(''); } catch { setAliasesError('Gli alias devono essere un oggetto JSON con nomi testuali.'); } }}/></label>{aliasesError && <small role="alert">{aliasesError}</small>}</div><div className="knowledge-field-group">{n('max_entities_per_chunk', 'Massimo entità per chunk', 2, 40)}{n('max_relations_per_chunk', 'Massimo relazioni per chunk', 1, 80)}{n('max_nodes', 'Limite nodi del grafo', 10, 10000, 10)}{n('max_edges', 'Limite archi del grafo', 10, 50000, 10)}{n('evidence_limit', 'Citazioni salvate per nodo o arco', 1, 10)}</div><div className="knowledge-field-group">{text('cache_revision', 'Versione cache estrazione', 'v1')}<label>Istruzioni aggiuntive per estrattore<textarea aria-label="Istruzioni estrattore" maxLength={2000} disabled={disabled} value={String(config.instructions ?? '')} onChange={e => change('instructions', e.target.value)}/></label><small>I limiti di nodi e archi interrompono il lavoro prima di pubblicare una versione incompleta. La cache conserva le estrazioni valide già ottenute.</small></div></div></details>
      <div className="knowledge-budget"><label>Massimo chiamate API<input aria-label="Budget chiamate costruzione" type="number" min={1} max={500} disabled={disabled} value={maxCalls} onChange={e => setMaxCalls(Number(e.target.value))}/></label><label>Budget token stimati<input aria-label="Budget token costruzione" type="number" min={1000} max={5000000} step={1000} disabled={disabled} value={maxTokens} onChange={e => setMaxTokens(Number(e.target.value))}/></label><label>Tempo massimo (secondi)<input aria-label="Tempo massimo costruzione" type="number" min={30} max={900} disabled={disabled} value={maxSeconds} onChange={e => setMaxSeconds(Number(e.target.value))}/></label><button className="primary-button" disabled={!!buildBlockedReason} aria-describedby="knowledge-build-status" title={buildBlockedReason || 'Crea il grafo con il piano mostrato'} onClick={() => executeBuild()}>{working ? <LoaderCircle className="spin" size={15}/> : <Network size={15}/>}Crea grafo</button></div>
      <p id="knowledge-build-status" role="status" className="knowledge-build-status">{buildBlockedReason || 'Pronto: puoi creare il grafo con le impostazioni e il budget mostrati.'}</p>{(!catalog || !!planError) && <button type="button" className="secondary-button" disabled={disabled} onClick={retryPlan}>Ricalcola piano</button>}
      <div className={`knowledge-plan ${activePlan && !activePlan.within_budget ? 'over-budget' : ''}`} role="status">{aliasesError || planError || (activePlan ? `${activePlan.selected_chunks}/${activePlan.available_chunks} chunk · ${activePlan.documents} documenti · ${activePlan.cached_extractions} estrazioni in cache · fino a ${activePlan.max_api_calls_estimate} chiamate · ${activePlan.token_upper_bound_estimate.toLocaleString('it-IT')} token stimati${activePlan.within_budget ? '' : ' · Aumenta il budget o riduci il perimetro'}` : 'Calcolo del piano…')}<small>{activePlan?.note} Modificare le impostazioni non avvia chiamate AI.</small></div>
      {job && <div className="knowledge-progress" role="status"><strong>{job.status} · {job.phase}</strong><progress value={job.processed_chunks} max={job.plan?.selected_chunks || 1}/><span>{job.processed_chunks}/{job.plan?.selected_chunks} chunk · {job.ledger?.requests_attempted ?? 0} richieste · costo riportato {cost(job.ledger?.cost_reported_usd)} USD · {job.rejected_rows ?? 0} righe scartate</span>{job.error && <p>{job.error}</p>}{job.status === 'running' && <button type="button" className="secondary-button" onClick={() => cancelJob(job.job_id).then(() => setMessage('Interruzione richiesta. La chiamata corrente viene completata e contabilizzata.')).catch(e => setError(e.message))}><Square size={13}/>Interrompi dopo la chiamata corrente</button>}{job.status === 'pending' && <button className="secondary-button" disabled={disabled} onClick={() => executeBuild(job.job_id)}>Avvia preparazione in attesa</button>}</div>}
    </section>

    <section className="panel knowledge-explorer"><div className="knowledge-heading"><div><span className="eyebrow">{tr('02 / ESPLORA', '02 / EXPLORE')}</span><h2>{tr('Una mappa con le sue fonti.', 'A knowledge map grounded in sources.')}</h2></div><div className="knowledge-version-actions"><select aria-label="Versione GraphRAG" disabled={disabled} value={graphId} onChange={e => setGraphId(e.target.value)}><option value="">{tr('Seleziona un grafo…', 'Select a graph…')}</option>{versions.map(v => <option key={v.id} value={v.id}>{knowledgeMethodLabel(v.method)} · {v.nodes} {tr('nodi', 'nodes')} · {v.id.slice(0, 8)}{v.id === activeId ? tr(' · attivo', ' · active') : ''}</option>)}</select>{view && <><button className="secondary-button" disabled={disabled || graphId === activeId} onClick={() => work(async () => { await api(`/api/knowledge/${graphId}/activate`, {}); setActiveId(graphId); })}>{graphId === activeId ? <Check size={14}/> : <Play size={14}/>}{tr('Attiva', 'Activate')}</button><button className="secondary-button" disabled={disabled} onClick={() => { setConfig(view.summary.config); setAliasesText(JSON.stringify(view.summary.config.aliases ?? {}, null, 2)); setAliasesError(''); }}>{tr('Riprendi impostazioni', 'Load settings')}</button><a className="studio-icon-button" aria-label="Esporta grafo di conoscenza" title={tr('Esporta JSON completo', 'Export full JSON')} href={`/api/knowledge/${graphId}/export`}><ArrowDownToLine size={17}/></a></>}</div></div>
      {!view ? <div className="knowledge-empty"><Network size={34}/><h3>{graphId ? 'Caricamento del grafo…' : 'Costruisci il primo grafo'}</h3><p>Puoi iniziare da un solo documento con struttura o co-occorrenze, senza chiamate AI.</p></div> : <>
        <div className="knowledge-stats"><span><b>{view.summary.nodes}</b> nodi</span><span><b>{view.summary.edges}</b> archi</span><span><b>{view.summary.entity_nodes}</b> entità</span><span><b>{view.summary.communities}</b> comunità</span><span><b>{view.summary.chunks}</b> chunk fonte</span><span className="tag">{knowledgeMethodLabel(view.summary.method)} · {graphId.slice(0, 8)}</span></div>
        <div className="knowledge-display-settings"><label><Search size={14}/><input aria-label="Cerca nodo nel grafo" value={nodeSearch} placeholder="Cerca anche fuori dalla vista…" onChange={e => setNodeSearch(e.target.value)}/></label><select aria-label="Apri nodo del grafo" value="" onChange={e => { if (e.target.value) selectNode(e.target.value); }}><option value="">Apri un’entità o un nodo…</option>{nodeChoices.map(n => <option value={n.id} key={n.id}>{n.label}</option>)}</select><label>Nodi in vista<select aria-label="Limite nodi visualizzati" value={limit} onChange={e => setLimit(Number(e.target.value))}><option value={50}>50</option><option value={100}>100</option><option value={200}>200</option></select></label></div>
        <div className="knowledge-view-grid"><KnowledgeCanvas view={view} trace={trace} selected={selection?.id ?? null} onNode={n => { setSelection(n); }} onEdge={setSelection}/><aside className="knowledge-inspector"><span className="eyebrow">ISPEZIONA UNA FONTE</span>{selectedNode ? <><h3>{selectedNode.label}</h3><span className="tag">{selectedNode.entity_type || selectedNode.kind}</span><p>{selectedNode.description || `${selectedNode.mentions} menzioni in ${selectedNode.chunk_ids.length} chunk.`}</p>{selectedNode.aliases.length > 0 && <p>Alias: {selectedNode.aliases.join(', ')}</p>}<div className="knowledge-path-buttons"><button className="secondary-button" onClick={() => setQuery(q => ({ ...q, search_mode: 'paths', path_source: selectedNode.id }))}>Origine percorso</button><button className="secondary-button" onClick={() => setQuery(q => ({ ...q, search_mode: 'paths', path_target: selectedNode.id }))}>Destinazione</button></div>{sources(selectedNode.evidence)}</> : selectedEdge ? <><h3>{selectedEdge.kind}</h3><p>{label(selectedEdge.source)} {selectedEdge.directed ? '→' : '↔'} {label(selectedEdge.target)}</p><p>Peso {selectedEdge.weight.toFixed(2)} · confidenza {selectedEdge.confidence.toFixed(2)}</p><small>La confidenza non è una probabilità calibrata.</small>{sources(selectedEdge.evidence)}</> : <><Network size={28}/><h3>Seleziona un nodo o un arco</h3><p>Leggi le citazioni letterali che sostengono il collegamento e apri il documento originale.</p><small>Colori: comunità al livello 0.<br/>Verde: nodi di ingresso.<br/>Arancione: archi attraversati.</small></>}</aside></div>
        {view.display_truncated && <p className="knowledge-view-note">Vista limitata ai {view.nodes.length} nodi più collegati e a {view.edges.length} archi. Ricerca e traversata usano l’intero grafo; l’esportazione include tutti i dati.</p>}
        <details className="knowledge-advanced"><summary>Comunità, gerarchia e sintesi ({view.communities.length})</summary><div className="knowledge-community-grid">{view.communities.map(c => <article key={c.id}><span className="tag">Livello {c.level} · {c.node_ids.length} nodi · {c.summary_kind === 'llm' ? 'Sintesi LLM' : c.summary_kind === 'none' ? 'Etichette' : 'Sintesi estrattiva'}</span><h3>{c.label}</h3><p>{c.summary || 'Nessuna sintesi richiesta.'}</p>{c.parent_id && <small>Gruppo superiore {c.parent_id.slice(0, 8)}</small>}<small>{c.chunk_ids.length} chunk fonte · sintesi usata per orientare la ricerca</small></article>)}</div></details>
        <div className="knowledge-vectors"><div><strong>{view.summary.vector_ready ? 'Embedding del grafo pronti' : 'Ricerca semantica di entità e comunità'}</strong><p>Indice separato dagli embedding dei chunk. Le modalità lessicali funzionano subito.</p>{vectorPlan && <small>{vectorPlan.items} testi · {vectorPlan.cached_texts} in cache · fino a {vectorPlan.calls} chiamate · stima massima {cost(vectorPlan.cost_upper_bound_estimate_usd)} USD</small>}{vectorJob?.status === 'running' && <small>Embedding in corso: {formatJobProgress(vectorJob)}</small>}</div><button type="button" className="secondary-button" disabled={disabled} onClick={inspectVectors}>Calcola piano embedding</button>{vectorJob?.status === 'running' ? <button type="button" className="secondary-button" onClick={() => cancelJob(vectorJob.job_id).catch(e => setError(e.message))}><Square size={13}/>Annulla embedding</button> : vectorPlan && !view.summary.vector_ready && <button type="button" className="primary-button" disabled={disabled || !vectorPlan.within_budget || !status.llm_configured} onClick={prepareVectors}>Prepara embedding grafo</button>}</div>
      </>}
    </section>
    {view && <form className="panel knowledge-search" onSubmit={execute}><div className="knowledge-heading"><div><span className="eyebrow">{tr('03 / CERCA E ATTRAVERSA', '03 / SEARCH & TRAVERSE')}</span><h2>{tr('Segui le relazioni.', 'Follow relationships.')}</h2><p>{tr('Le risposte ricevono i chunk originali recuperati dal grafo, con le citazioni già usate dal RAG.', 'Answers receive original source chunks retrieved via the graph with grounded citations.')}</p></div><button type="button" className="secondary-button" disabled={disabled} onClick={useCanvas}><GitBranch size={15}/>{tr('Usa nel canvas', 'Open in canvas')}</button></div><div className="rewrite-toggle"><label className="studio-checkbox"><input type="checkbox" aria-label="Rewrite conversazionale GraphRAG" disabled={disabled} checked={rewriteEnabled} onChange={e => setRewriteEnabled(e.target.checked)}/>{tr('Rewrite con memoria della chat', 'Rewrite with chat memory')}</label><small>{conversation ? conversation.title : tr('Seleziona o crea una chat per attivarlo', 'Select or create a chat to enable')}</small></div>{rewriteEnabled && conversation && <details className="knowledge-advanced"><summary>{tr('Impostazioni Rewrite', 'Rewrite settings')}</summary><RewriteFields value={rewriteConfig} onChange={(key, value) => setRewriteConfig(c => ({ ...c, [key]: value }))} disabled={disabled} model={status.model}/></details>}<div className="agent-toggle"><label className="studio-checkbox"><input type="checkbox" aria-label="Agent Graph automatico" disabled={disabled} checked={agentEnabled} onChange={e => setAgentEnabled(e.target.checked)}/>{tr('Agent Graph · scegli la ricerca per ogni domanda', 'Agent Graph · choose search mode per query')}</label><small>{tr('1 decisione Provider AI aggiuntiva. La configurazione manuale resta disponibile.', '1 extra AI Provider call. Manual config remains available.')}</small></div>{agentEnabled && <GraphAgentFields value={agentConfig} onChange={(key, value) => setAgentConfig(c => ({ ...c, [key]: value }))} disabled={disabled} model={status.model}/>}<details className="agent-manual" open={!agentEnabled}><summary>{agentEnabled ? tr('Configurazione manuale, filtri e fallback', 'Manual settings, filters & fallback') : tr('Impostazioni di ricerca', 'Search settings')}</summary><KnowledgeFields key={graphId} value={query} onChange={changeQuery} indexId={index.id} documentNames={index.names} disabled={disabled}/></details><label className="knowledge-question">{tr('Domanda GraphRAG', 'GraphRAG question')}<textarea aria-label="Domanda GraphRAG" disabled={disabled} value={question} maxLength={4000} onChange={e => setQuestion(e.target.value)}/></label><div className="knowledge-budget"><label className="studio-checkbox"><input type="checkbox" aria-label="Genera risposta GraphRAG" disabled={disabled} checked={generate} onChange={e => setGenerate(e.target.checked)}/>{tr('Genera risposta con Provider AI', 'Generate answer via AI Provider')}</label><label>{tr('Budget contesto GraphRAG', 'GraphRAG context budget')}<input type="number" aria-label="Budget contesto GraphRAG" min={128} max={8000} step={1} value={contextTokens} disabled={disabled} onChange={e => setContextTokens(Number(e.target.value))}/></label><button type="submit" className="primary-button" disabled={disabled || !question.trim() || (generate && !status.llm_configured)}>{working ? <LoaderCircle size={15} className="spin"/> : <Play size={15}/>}{tr('Esegui GraphRAG', 'Run GraphRAG')}</button></div><p className="knowledge-view-note">{tr('Fino a 12 chiamate e 100.000 token stimati per query. Per multi-query, HyDE, MMR, reranking e budget personalizzati usa il canvas.', 'Up to 12 calls and 100,000 est. tokens per query. Use Flowgraph Studio for multi-query, HyDE, MMR, or reranking.')}</p>
      {run && <RewriteResult value={run.rewrite}/>}
      {run && <GraphAgentResult decision={run.agent_decision}/>}
      {run && <div className="knowledge-query-result"><div><strong>{run.status} · {run.retrieved.length} chunk · {trace?.visited_node_ids.length ?? 0} nodi visitati · {trace?.visited_edge_ids.length ?? 0} archi attraversati</strong><button type="button" className="text-button" onClick={onOpenResult}>Apri risposta, chunk e metriche<ArrowRight size={14}/></button></div><p>{run.answer?.text ?? run.error ?? 'Recupero completato. I nodi e gli archi in vista sono evidenziati nella mappa.'}</p><small>{run.pipeline?.requests_attempted ?? 0} chiamate API · {cost(run.pipeline?.cost_reported_usd)} USD riportati{trace?.truncated ? ' · Raggiunto un limite di esplorazione' : ''}</small>{trace?.pagerank && <small>PageRank: {trace.pagerank.iterations} iterazioni · {trace.pagerank.converged ? 'convergenza raggiunta' : 'limite iterazioni'}</small>}{!!trace?.paths.length && <ol>{trace.paths.map((path, i) => <li key={i}>{path.map(label).join(' → ')}</li>)}</ol>}{trace?.seeds.length ? <p>Nodi di ingresso: {trace.seeds.map(s => s.label).join(', ')}</p> : null}</div>}
    </form>}
  </div>;
}
