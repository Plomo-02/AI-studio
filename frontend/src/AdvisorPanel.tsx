import { useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, ArrowRight, Bot, Check, LoaderCircle, Play, Square } from 'lucide-react';
import { Controls, MarkerType, Position, ReactFlow, ReactFlowProvider } from '@xyflow/react';
import { api } from './api';
import { getObjectives } from './MetricsGuide';
import { arranged, type Graph } from './graphTypes';
import { userStorage } from './userStorage';
import { datasetKey } from './datasetSelection';
import type { Status } from './types';
import { type Locale, useUIPreferences } from './uiPreferences';
import './advisor.css';
import { DesignReport, type PipelineDesign, type DesignReview, type DesignCompilation } from './DesignReport';

type Role = { id: string; label: string; tools: { name: string; description: string }[]; design_tools?: { name: string; description: string }[] };
type Event = { sequence: number; timestamp: string; kind: string; role?: string; tool?: string; message?: string; error?: string; from?: string; to?: string; text?: string };
type ExpertReport = { role: string; round: number; hash: string; report: { summary: string; findings: string[]; recommendations: string[]; assumptions: string[]; capability_gaps: string[]; utility_probability: number | null; confidence: string; confidence_reasons: string[]; calibration: string; test_suggestions: string[] } };
type Candidate = { id: string; name: string; rationale: string[]; tradeoffs: string[]; requirements_coverage: string[]; capability_gaps: string[]; graph: Graph; resources: { key: string; kind: string }[] };
type Score = { id: string; measured: boolean; score: number | null; mean_ms?: number; cost_usd?: number | null; error?: string };
type Report = { compilation?: DesignCompilation; pipeline_design?: PipelineDesign; design_review?: DesignReview; design_hash?: string; constraint_issues?: string[]; error?: string; phase?: string; round?: number; ready?: boolean; questions?: string[]; explanation?: string; selected_id?: string | null; goal?: { purpose: string; requirements: string[]; must_preserve: string[]; assumptions: string[] }; profile?: { coverage: { metadata_documents: number; sample_documents: number; sample_passages: number }; chunks: number }; reports?: Record<string, ExpertReport>; messages?: Event[]; bundle?: { summary: string; candidates: Candidate[] }; validation?: { id: string; structural: boolean; error?: string; resources_ready?: boolean }[]; critic?: { accepted: boolean; summary: string; issues: string[] }; verifier?: { accepted: boolean; summary: string; issues: string[] }; dev?: { status: string; reason?: string; candidates: Score[]; winner_id?: string; improvement?: number | null }; test_verification?: { status: string; reason?: string; candidate?: Score; baseline?: Score }; built?: Record<string, { id: string; name: string; graph: Graph; post_validation: string; functional_check?: { status: string } }> };
type Job = { id: string; status: string; request: { mode: string; name: string; index_id: string; goal: string; max_api_calls: number; max_estimated_tokens: number; max_query_calls: number; max_query_tokens: number; prepare_resources: boolean }; report: Report; events: Event[]; budget: { calls: number; estimated_tokens: number; tool_calls: number } };
type History = { id: string; status: string; name: string; index_id: string };
function getStatuses(locale: Locale): Record<string, string> {
  return locale === 'it'
    ? {
        pending: 'In attesa',
        running: 'Esperti al lavoro',
        waiting_input: 'Serve un chiarimento',
        completed: 'Consulenza completata',
        incomplete: 'Proposta da rivedere',
        failed: 'Operazione non riuscita',
        interrupted: 'Consulenza interrotta',
        cancelled: 'Arrestata',
        budget_limited: 'Limite raggiunto',
        building: 'Costruzione della bozza',
      }
    : {
        pending: 'Pending',
        running: 'Experts working',
        waiting_input: 'Clarification needed',
        completed: 'Consultation completed',
        incomplete: 'Proposal needs review',
        failed: 'Failed',
        interrupted: 'Consultation interrupted',
        cancelled: 'Stopped',
        budget_limited: 'Budget limit reached',
        building: 'Building draft',
      };
}

function getEventLabels(locale: Locale): Record<string, string> {
  return locale === 'it'
    ? {
        created: 'Consulenza creata',
        agent_started: 'Analisi avviata',
        agent_call: 'Risposta ricevuta',
        agent_finished: 'Analisi conclusa',
        agent_output_rejected: 'Proposta da correggere',
        agent_message_omitted: 'Messaggio omesso',
        expert_report: 'Report pubblicato',
        agent_message: 'Messaggio a un altro esperto',
        agent_messages_delivered: 'Messaggi consegnati al modello',
        tool_started: 'Strumento avviato',
        tool_finished: 'Strumento completato',
        tool_rejected: 'Richiesta strumento rifiutata',
        benchmark_candidate: 'Confronto completato',
        resource_prepared: 'Risorsa preparata',
        clarification_requested: 'Chiarimento richiesto',
        consultation_finished: 'Consulenza conclusa',
        draft_built: 'Bozza costruita e riletta',
        execution_stopped: 'Esecuzione fermata',
        retry_authorized: 'Ripetizione autorizzata',
      }
    : {
        created: 'Consultation created',
        agent_started: 'Analysis started',
        agent_call: 'Response received',
        agent_finished: 'Analysis finished',
        agent_output_rejected: 'Proposal needs fixes',
        agent_message_omitted: 'Message omitted',
        expert_report: 'Report published',
        agent_message: 'Message to another expert',
        agent_messages_delivered: 'Messages delivered to model',
        tool_started: 'Tool started',
        tool_finished: 'Tool finished',
        tool_rejected: 'Tool request rejected',
        benchmark_candidate: 'Comparison completed',
        resource_prepared: 'Resource prepared',
        clarification_requested: 'Clarification requested',
        consultation_finished: 'Consultation finished',
        draft_built: 'Draft built & reviewed',
        execution_stopped: 'Execution stopped',
        retry_authorized: 'Retry authorized',
      };
}

const score = (value: number | null | undefined, locale: Locale = 'en') =>
  value == null
    ? locale === 'it'
      ? 'Non disponibile'
      : 'Not available'
    : value.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US', { maximumFractionDigits: 4 });

function Preview({ graph, label }: { graph: Graph; label: string }) {
  const positioned = arranged(graph);
  return <div className="advisor-graph" aria-label={label}><ReactFlowProvider><ReactFlow
    nodes={positioned.nodes.map((n, i) => ({ id: n.id, position: positioned.layout?.[n.id] ?? { x: i * 260, y: 0 }, data: { label: `${n.id} · ${n.type}` }, sourcePosition: Position.Right, targetPosition: Position.Left, style: { borderColor: '#7845ed', borderRadius: 12, background: '#f4efff' } }))}
    edges={graph.edges.map((e, i) => ({ id: String(i), source: e.source, target: e.target, label: `${e.source_port} → ${e.target_port}`, markerEnd: { type: MarkerType.ArrowClosed } }))}
    fitView nodesDraggable={false} nodesConnectable={false} elementsSelectable={false} minZoom={0.1} maxZoom={1.5}><Controls showInteractive={false}/></ReactFlow></ReactFlowProvider></div>;
}

function changes(before: Graph | null, after: Graph, locale: Locale = 'en') {
  const it = locale === 'it';
  if (!before) return after.nodes.map(n => `${it ? 'Aggiunge' : 'Adds'} ${n.id} · ${n.type}`);
  const result = after.nodes.flatMap(node => { const previous = before.nodes.find(n => n.id === node.id); return !previous ? [`${it ? 'Aggiunge' : 'Adds'} ${node.id} · ${node.type}`] : previous.type !== node.type || JSON.stringify(previous.parameters) !== JSON.stringify(node.parameters) ? [`${it ? 'Modifica' : 'Modifies'} ${node.id} · ${node.type}`] : []; });
  result.push(...before.nodes.filter(n => !after.nodes.some(v => v.id === n.id)).map(n => `${it ? 'Rimuove' : 'Removes'} ${n.id}`));
  if (JSON.stringify(before.edges) !== JSON.stringify(after.edges)) result.push(it ? 'Aggiorna i collegamenti fra i nodi' : 'Updates node connections');
  if (before.result_node !== after.result_node) result.push(`${it ? 'Risultato finale' : 'Final result'}: ${after.result_node ?? (it ? 'automatico' : 'auto')}`);
  return result.length ? result : [it ? 'Conserva il Flowgraph attuale' : 'Keeps the current Flowgraph'];
}

export function AdvisorPanel({ index, graph, configured, model, locked, onUse, onSetup }: { index: Status['index']; graph: Graph | null; configured: boolean; model: string; locked: boolean; onUse: (graph: Graph, name: string) => void; onSetup: () => void }) {
  const { locale, tr } = useUIPreferences();
  const objectives = getObjectives(locale);
  const statuses = getStatuses(locale);
  const eventLabels = getEventLabels(locale);
  const [roles, setRoles] = useState<Role[]>([]), [history, setHistory] = useState<History[]>([]), [datasets, setDatasets] = useState<{ id: string; name: string }[]>([]);
  const [name, setName] = useState(() => tr('Il mio progetto', 'My project')), [goal, setGoal] = useState(''), [constraints, setConstraints] = useState(''), [mode, setMode] = useState('design');
  const [datasetId, setDatasetId] = useState(() => userStorage.getItem(datasetKey(index?.id ?? '')) ?? '');
  const [models, setModels] = useState<Record<string, string>>({});
  const [advisorModel, setAdvisorModel] = useState(model);
  const [advisorReasoning, setAdvisorReasoning] = useState('');
  const [evaluate, setEvaluate] = useState(false), [prepare, setPrepare] = useState(false), [objective, setObjective] = useState('evidence_recall_at_5');
  const [maxCalls, setMaxCalls] = useState(64), [maxTokens, setMaxTokens] = useState(10000000), [maxQuestions, setMaxQuestions] = useState(10), [maxCandidates, setMaxCandidates] = useState(2), [maxRounds, setMaxRounds] = useState(2);
  const [maxQueryCalls, setMaxQueryCalls] = useState(8), [maxQueryTokens, setMaxQueryTokens] = useState(100000);
  const [latencyLimit, setLatencyLimit] = useState(''), [costLimit, setCostLimit] = useState(''), [minimumImprovement, setMinimumImprovement] = useState('0');
  const [jobId, setJobId] = useState(() => userStorage.getItem(`ragstudio.advisor.${index?.id ?? ''}`) ?? '');
  const [job, setJob] = useState<Job | null>(null), [events, setEvents] = useState<Event[]>([]), [error, setError] = useState(''), [busy, setBusy] = useState(''), [answer, setAnswer] = useState(''), [retry, setRetry] = useState(false), [refresh, setRefresh] = useState(0);
  const cursor = useRef(0);
  const active = !!job && ['pending', 'running', 'building'].includes(job.status);
  const blocked = locked || !!busy || active;
  const label = (role?: string) => roles.find(r => r.id === role)?.label ?? role ?? '';
  useEffect(() => {
    setName(prev => (prev === 'Il mio progetto' || prev === 'My project' ? tr('Il mio progetto', 'My project') : prev));
  }, [locale]);
  useEffect(() => { Promise.all([api<{ roles: Role[]; default_model_policy: { model: string; reasoning_enabled?: boolean; reasoning_effort?: string } }>(`/api/advisor/catalog?locale=${locale}`), api<History[]>('/api/advisor/jobs'), api<typeof datasets>('/api/datasets')]).then(([catalog, rows, data]) => { setRoles(catalog.roles); setAdvisorModel(catalog.default_model_policy.model); setAdvisorReasoning(catalog.default_model_policy.reasoning_enabled === false ? '' : catalog.default_model_policy.reasoning_effort ?? ''); setHistory(rows); setDatasets(data); }).catch(e => setError(e.message)); }, [index?.id, refresh, locale]);
  useEffect(() => {
    cursor.current = 0; setEvents([]); setJob(null); if (!jobId) return;
    userStorage.setItem(`ragstudio.advisor.${index?.id ?? ''}`, jobId);
    let cancelled = false; let timer: ReturnType<typeof setTimeout>;
    async function poll() { try { const value = await api<Job>(`/api/advisor/jobs/${jobId}?after=${cursor.current}`); if (cancelled) return; setJob(value); setHistory(rows => rows.map(row => row.id === value.id ? { ...row, status: value.status } : row)); if (value.events.length) { cursor.current = value.events[value.events.length - 1].sequence; setEvents(previous => [...previous, ...value.events].slice(-200)); } if (['pending', 'running', 'building'].includes(value.status) || value.events.length === 500) timer = setTimeout(poll, 800); } catch (e) { if (!cancelled) setError((e as Error).message); } }
    poll(); return () => { cancelled = true; clearTimeout(timer); };
  }, [jobId, refresh]);
  async function action(kind: string, perform: () => Promise<void>) { setBusy(kind); setError(''); try { await perform(); } catch (e) { setError((e as Error).message); } finally { setBusy(''); } }
  async function start() {
    if (!index) return;
    const value = await api<{ id: string }>('/api/advisor/jobs', { name, goal, constraints, mode, index_id: index.id, graph: ['create', 'design'].includes(mode) ? null : graph, dataset_id: mode === 'design' ? null : datasetId || null, models: Object.fromEntries(Object.entries(models).filter(([, v]) => v.trim())), evaluate: mode === 'design' ? false : evaluate, prepare_resources: mode === 'design' ? false : prepare, objective, max_api_calls: maxCalls, max_estimated_tokens: maxTokens, max_dev_questions: maxQuestions, max_candidates: maxCandidates, max_rounds: maxRounds, max_query_calls: maxQueryCalls, max_query_tokens: maxQueryTokens, latency_limit_ms: latencyLimit ? Number(latencyLimit) : null, query_cost_limit_usd: costLimit ? Number(costLimit) : null, minimum_improvement: Number(minimumImprovement) });
    setJobId(value.id); setRefresh(v => v + 1);
  }
  const report = job?.report;
  return <section className="panel advisor-panel" aria-label={tr('Consulente di progetto', 'Project Advisor')}><header className="advisor-heading"><div><span className="eyebrow">{tr('PROGETTA CON GLI ESPERTI', 'DESIGN WITH EXPERTS')}</span><h2>{tr('Dal tuo obiettivo a una pipeline verificabile.', 'From your goal to a verifiable pipeline.')}</h2><p>{tr('Prima definisci e valuta il progetto teorico della pipeline. La costruzione del Flowgraph e le prove di qualità sono passaggi separati.', 'First define and evaluate the theoretical pipeline design. Flowgraph building and quality benchmarks are separate stages.')}</p></div><Bot size={32}/></header>
    {!index ? <div className="advisor-note"><p>{tr('Prepara il corpus per analizzare documenti e progettare la pipeline.', 'Prepare your corpus to analyze documents and design your pipeline.')}</p><button className="primary-button" onClick={onSetup}>{tr('Prepara il corpus', 'Prepare corpus')}</button></div> : <>
      <div className="advisor-form"><label>{tr('Nome progetto', 'Project name')}<input aria-label={tr('Nome progetto consulente', 'Advisor project name')} value={name} onChange={e => setName(e.target.value)} disabled={blocked} maxLength={100}/></label><label>{tr('Come vuoi lavorare', 'Work mode')}<select aria-label={tr('Modalità consulente', 'Advisor mode')} value={mode} onChange={e => setMode(e.target.value)} disabled={blocked}><option value="design">{tr('Progetta la pipeline · solo schema teorico', 'Design pipeline · conceptual only')}</option><option value="improve">{tr('Migliora il Flowgraph attuale', 'Improve current Flowgraph')}</option><option value="create">{tr('Crea una pipeline da zero', 'Create pipeline from scratch')}</option><option value="explain">{tr('Analizza e spiega il progetto', 'Analyze & explain project')}</option></select></label>
      <label className="advisor-wide">{tr('Cosa deve fare il tuo progetto?', 'What should your project do?')}<textarea aria-label={tr('Obiettivo del progetto', 'Project goal')} rows={4} value={goal} onChange={e => setGoal(e.target.value)} disabled={blocked} placeholder={tr('Per esempio: aiutare i tecnici a consultare i manuali, rispondere in italiano con fonti e ricordare i riferimenti della conversazione.', 'For example: help technicians browse manuals, answer with sources, and remember conversation references.')} maxLength={10000}/></label>
      <label className="advisor-wide">{tr('Requisiti e vincoli', 'Requirements & constraints')}<textarea aria-label={tr('Vincoli del progetto', 'Project constraints')} rows={2} value={constraints} onChange={e => setConstraints(e.target.value)} disabled={blocked} placeholder={tr('Funzioni da mantenere, tempi, budget, citazioni, operazioni consentite…', 'Features to preserve, latency, budget, citations, allowed operations…')} maxLength={5000}/></label></div>
      <div className="advisor-note"><strong>{index.documents} {tr('documenti', 'documents')} · {index.chunks} {tr('chunk', 'chunks')}</strong><span>{mode === 'design' ? tr('L’analista consulta gli specialisti e consolida il brief; progettista e revisore valutano il JSON. La compilazione separata non esegue pipeline o benchmark.', 'The analyst consults specialists and consolidates the brief; designer and reviewer evaluate the JSON. Separate compilation does not run pipelines or benchmarks.') : mode === 'create' ? tr('La proposta parte dal corpus selezionato.', 'The proposal starts from the selected corpus.') : `${graph?.nodes.length ?? 0} ${tr('nodi nel Flowgraph attuale.', 'nodes in the current Flowgraph.')}`}</span></div>
      {mode !== 'design' && <details><summary>{tr('Golden dataset e confronto delle proposte', 'Golden dataset & proposal comparison')}</summary><div className="advisor-form"><label>{tr('Dataset di riferimento', 'Reference dataset')}<select aria-label={tr('Dataset consulente', 'Advisor dataset')} value={datasetId} onChange={e => { setDatasetId(e.target.value); if (!e.target.value) setEvaluate(false); }} disabled={blocked}><option value="">{tr('Nessun golden dataset', 'No golden dataset')}</option>{datasets.map(d => <option value={d.id} key={d.id}>{d.name}</option>)}</select></label><label>{tr('Metrica principale', 'Primary metric')}<select aria-label={tr('Metrica consulente', 'Advisor metric')} value={objective} onChange={e => setObjective(e.target.value)} disabled={blocked || !evaluate}>{Object.entries(objectives).map(([id, title]) => <option key={id} value={id}>{title}</option>)}</select></label><label>{tr('Tempo medio massimo · ms', 'Max average latency · ms')}<input aria-label={tr('Limite latenza consulente', 'Advisor latency limit')} type="number" min={1} value={latencyLimit} disabled={blocked} placeholder={tr('Facoltativo', 'Optional')} onChange={e => setLatencyLimit(e.target.value)}/></label><label>{tr('Costo massimo per domanda · USD', 'Max cost per question · USD')}<input aria-label={tr('Limite costo consulente', 'Advisor cost limit')} type="number" min={0.000001} step="any" value={costLimit} disabled={blocked} placeholder={tr('Facoltativo', 'Optional')} onChange={e => setCostLimit(e.target.value)}/></label><label>{tr('Miglioramento minimo della metrica', 'Minimum metric improvement')}<input aria-label={tr('Miglioramento minimo consulente', 'Advisor minimum improvement')} type="number" min={0} max={1} step={0.01} value={minimumImprovement} disabled={blocked} onChange={e => setMinimumImprovement(e.target.value)}/></label><label className="studio-checkbox advisor-wide"><input type="checkbox" checked={evaluate} disabled={blocked || !datasetId} onChange={e => setEvaluate(e.target.checked)}/>{tr('Confronta baseline e proposte sulle domande dev, poi verifica il candidato sul test separato', 'Compare baseline and proposals on dev questions, then verify winner on held-out test')}</label><label>{tr('Massimo domande per split', 'Max questions per split')}<input aria-label={tr('Domande consulente', 'Advisor questions')} type="number" min={1} max={50} value={maxQuestions} disabled={blocked} onChange={e => setMaxQuestions(Number(e.target.value))}/></label><label className="studio-checkbox"><input type="checkbox" checked={prepare} disabled={blocked} onChange={e => setPrepare(e.target.checked)}/>{tr('Consenti risorse sperimentali', 'Allow experimental resources')}</label></div><p className="advisor-hint">{tr('Parsing, embedding, GraphRAG e risposte possono usare il provider configurato. Tutte le richieste rientrano nei limiti. I benchmark ripetuti con tool operativi esterni richiedono servizi di prova; non vengono eseguiti automaticamente.', 'Parsing, embeddings, GraphRAG, and answers may use the configured provider. All requests respect limits. Repeated benchmarks with external operational tools require staging services and are not run automatically.')}</p></details>}
      <details><summary>{tr('Esperti, modelli e strumenti assegnati', 'Experts, models & assigned tools')}</summary><div className="advisor-role-settings">{roles.filter(role => mode !== 'design' || !['coordinator', 'assembler', 'verifier'].includes(role.id)).map(role => <div key={role.id}><label>{role.label}<input aria-label={tr(`Modello ${role.label}`, `${role.label} model`)} value={models[role.id] ?? ''} placeholder={advisorModel} disabled={blocked} onChange={e => setModels(current => ({ ...current, [role.id]: e.target.value }))}/></label><small>{(mode === 'design' ? role.design_tools ?? [] : role.tools).map(t => t.name).join(' · ') || tr('Nessuno strumento assegnato', 'No tools assigned')}</small></div>)}</div><p className="advisor-hint">{tr(`Tutti i ruoli usano il modello predefinito ${advisorModel || 'configurato'}${advisorReasoning ? ` con ragionamento ${advisorReasoning}` : ''}. Lascia vuoto per usare questo modello, oppure indica un modello diverso per il singolo ruolo. Il progetto teorico consulta anche gli specialisti pertinenti. In questa fase i tool consentono soltanto letture locali; prove e preparazioni sono bloccate dal backend.`, `All roles default to ${advisorModel || 'the configured model'}${advisorReasoning ? ` with reasoning ${advisorReasoning}` : ''}. Leave blank to use this model, or specify a different model per role. Conceptual design consults relevant specialists too. In this phase tools are read-only; trials and preparations are blocked by the backend.`)}</p></details>
      <details><summary>{tr('Limiti della consulenza', 'Consultation limits')}</summary><div className="advisor-form"><label>{tr('Richieste API massime', 'Max API requests')}<input aria-label={tr('Richieste massime consulente', 'Advisor max requests')} type="number" min={8} max={300} value={maxCalls} onChange={e => setMaxCalls(Number(e.target.value))} disabled={active}/></label><label>{tr('Budget token stimati', 'Estimated token budget')}<input aria-label={tr('Token massimi consulente', 'Advisor max tokens')} type="number" min={10000} max={10000000} value={maxTokens} onChange={e => setMaxTokens(Number(e.target.value))} disabled={active}/></label>{mode !== 'design' && <><label>{tr('Richieste per domanda o prova', 'Requests per question or trial')}<input aria-label={tr('Richieste massime per prova consulente', 'Advisor max requests per trial')} type="number" min={1} max={30} value={maxQueryCalls} onChange={e => setMaxQueryCalls(Number(e.target.value))} disabled={active}/></label><label>{tr('Token per domanda o prova', 'Tokens per question or trial')}<input aria-label={tr('Token massimi per prova consulente', 'Advisor max tokens per trial')} type="number" min={1000} max={500000} value={maxQueryTokens} onChange={e => setMaxQueryTokens(Number(e.target.value))} disabled={active}/></label><label>{tr('Proposte massime', 'Max proposals')}<input aria-label={tr('Proposte massime consulente', 'Advisor max proposals')} type="number" min={1} max={3} value={maxCandidates} onChange={e => setMaxCandidates(Number(e.target.value))} disabled={blocked}/></label><label>{tr('Round massimi', 'Max rounds')}<input aria-label={tr('Round massimi consulente', 'Advisor max rounds')} type="number" min={1} max={3} value={maxRounds} onChange={e => setMaxRounds(Number(e.target.value))} disabled={blocked}/></label></>}</div></details>
      {!configured && <p className="advisor-note">{tr('Configura il modello e la chiave in Impostazioni per avviare gli esperti.', 'Configure your model and key in Settings to start the experts.')}</p>}
      <div className="integration-actions"><button className="primary-button" disabled={blocked || !configured || goal.trim().length < 10 || !name.trim() || (!['create', 'design'].includes(mode) && !graph)} onClick={() => action('start', start)}>{busy === 'start' ? <LoaderCircle size={16} className="spin"/> : <Play size={16}/>}{mode === 'design' ? tr('Genera progetto teorico', 'Generate conceptual design') : tr('Avvia consulenza', 'Start consultation')}</button>{active && <button className="secondary-button" disabled={!!busy} onClick={() => action('cancel', async () => { await api(`/api/advisor/jobs/${jobId}/cancel`, {}); setRefresh(v => v + 1); })}><Square size={15}/>{tr('Arresta', 'Stop')}</button>}</div>
    </>}
    {error && <p className="integration-error" role="alert">{error}</p>}
    <label>{tr('Consulenze salvate', 'Saved consultations')}<select aria-label={tr('Consulenze salvate', 'Saved consultations')} value={jobId} onChange={e => { setJobId(e.target.value); setError(''); }}><option value="">{tr('Scegli una consulenza', 'Choose a consultation')}</option>{history.map(row => <option key={row.id} value={row.id}>{row.name} · {statuses[row.status] ?? row.status}</option>)}</select></label>
    {job && <div className="advisor-job" aria-live="polite"><div className="advisor-status"><strong>{job.request.mode === 'design' && job.status === 'completed' ? tr('Progetto teorico e revisione disponibili', 'Conceptual design and review ready') : statuses[job.status] ?? job.status}</strong><span>{job.budget.calls} / {job.request.max_api_calls} {tr('richieste', 'requests')} · {job.budget.estimated_tokens.toLocaleString(locale === 'it' ? 'it-IT' : 'en-US')} {tr('token stimati', 'estimated tokens')} · {job.budget.tool_calls} {tr('strumenti', 'tools')}</span><a className="secondary-button" href={`/api/advisor/jobs/${job.id}/export`} download><ArrowDownToLine size={15}/>{tr('Scarica progetto e report', 'Download design & report')}</a></div>
      {report?.error && <p className="integration-error" role="alert">{report.error}</p>}
      {job.status === 'waiting_input' && <div className="advisor-note">{report?.questions?.map(q => <p key={q}>{q}</p>)}<label>{tr('Risposta all’analista', 'Reply to analyst')}<textarea aria-label={tr("Chiarimento per l'analista", 'Clarification for analyst')} rows={3} value={answer} onChange={e => setAnswer(e.target.value)}/></label><button className="primary-button" disabled={!!busy || !answer.trim()} onClick={() => action('resume', async () => { await api(`/api/advisor/jobs/${jobId}/resume`, { answer }); setAnswer(''); setRefresh(v => v + 1); })}>{tr('Invia e continua', 'Send & continue')}<ArrowRight size={15}/></button></div>}
      {['failed', 'interrupted', 'cancelled', 'budget_limited'].includes(job.status) && <div className="advisor-note"><p>{tr('Puoi riprendere dal checkpoint. Aumenta i limiti se il budget è esaurito.', 'You can resume from the checkpoint. Increase limits if budget ran out.')}</p><label className="studio-checkbox"><input type="checkbox" checked={retry} onChange={e => setRetry(e.target.checked)}/>{tr('Consenti di ripetere richieste dall’esito incerto: potrebbero essere conteggiate di nuovo dal servizio', 'Allow retrying uncertain-outcome requests: providers may charge them again')}</label><button className="secondary-button" disabled={!!busy} onClick={() => action('resume', async () => { await api(`/api/advisor/jobs/${jobId}/resume`, { retry_uncertain: retry, max_api_calls: Math.max(maxCalls, job.request.max_api_calls), max_estimated_tokens: Math.max(maxTokens, job.request.max_estimated_tokens), max_query_calls: Math.max(maxQueryCalls, job.request.max_query_calls), max_query_tokens: Math.max(maxQueryTokens, job.request.max_query_tokens) }); setRefresh(v => v + 1); })}>{tr('Riprendi consulenza', 'Resume consultation')}</button></div>}
      {report?.pipeline_design && <DesignReport design={report.pipeline_design} review={report.design_review} jobId={job.id} designHash={report.design_hash} compilation={report.compilation} active={active} onUse={onUse}/> }
      {report?.goal && <details open><summary>{tr('Obiettivi definiti dall’analista', 'Goals defined by analyst')}</summary><p>{report.goal.purpose}</p><ul>{report.goal.requirements.map((r, i) => <li key={i}>{r}</li>)}</ul>{report.goal.assumptions.length > 0 && <p>{tr('Ipotesi', 'Assumptions')}: {report.goal.assumptions.join(' · ')}</p>}</details>}
      {report?.profile && <p className="advisor-hint">{tr(`Profilo: ${report.profile.coverage.metadata_documents} documenti · campione di ${report.profile.coverage.sample_documents} documenti e ${report.profile.coverage.sample_passages} passaggi. Le conclusioni sul campione restano distinte dalle statistiche globali.`, `Profile: ${report.profile.coverage.metadata_documents} documents · sample of ${report.profile.coverage.sample_documents} documents and ${report.profile.coverage.sample_passages} passages. Sample findings remain distinct from global statistics.`)}</p>}
      {!!report?.reports && <div className="advisor-reports">{Object.values(report.reports).map(value => <details key={value.role}><summary>{label(value.role)}<span className="tag">Round {value.round + 1}</span></summary><p>{value.report.summary}</p>{value.report.utility_probability != null && <p className="advisor-hint">{tr('Utilità stimata', 'Estimated utility')}: {Math.round(value.report.utility_probability * 100)}% · {tr('non calibrata · confidenza', 'uncalibrated · confidence')} {({ low: tr('bassa', 'low'), medium: tr('media', 'medium'), high: tr('alta', 'high') } as Record<string, string>)[value.report.confidence]}</p>}<ul>{value.report.recommendations.map((r, i) => <li key={i}>{r}</li>)}</ul>{value.report.capability_gaps.length > 0 && <p>{tr('Capacità da aggiungere', 'Capabilities to add')}: {value.report.capability_gaps.join(' · ')}</p>}<details><summary>{tr('Dettagli e configurazioni proposte', 'Details & proposed configurations')}</summary><pre>{JSON.stringify(value.report, null, 2)}</pre></details></details>)}</div>}
      {!!report?.messages?.length && <details><summary>{tr('Scambi tra esperti', 'Expert exchanges')} · {report.messages.length}</summary>{report.messages.map((message, i) => <div className="advisor-message" key={i}><strong>{label(message.from)} → {label(message.to)}</strong><p>{message.text}</p></div>)}</details>}
      {!!report?.constraint_issues?.length && <div className="integration-error" role="alert">{report.constraint_issues.map((issue, i) => <p key={i}>{issue}</p>)}</div>}
      {report?.dev?.status === 'completed' && <section className="advisor-measurements"><h3>{tr('Confronto sui dev', 'Dev split comparison')}</h3><div className="advisor-table-wrap"><table><thead><tr><th>{tr('Configurazione', 'Configuration')}</th><th>{tr('Punteggio', 'Score')}</th><th>{tr('Tempo medio', 'Average latency')}</th><th>{tr('Costo totale prove', 'Total trial cost')}</th></tr></thead><tbody>{report.dev.candidates.map(row => <tr key={row.id}><td>{row.id === 'baseline' ? tr('Baseline attuale', 'Current baseline') : report.bundle?.candidates.find(c => c.id === row.id)?.name ?? row.id}</td><td>{row.measured ? score(row.score, locale) : row.error ?? tr('Non valutabile', 'Not evaluable')}</td><td>{score(row.mean_ms, locale)} ms</td><td>{score(row.cost_usd, locale)} USD</td></tr>)}</tbody></table></div><p className="advisor-hint">{tr('Confronto sulle stesse domande dev. Un valore di costo assente non viene considerato zero.', 'Comparison on the same dev questions. Missing cost values are not treated as zero.')}</p></section>}
      {report?.bundle && <div className="advisor-candidates"><h3>{tr('Proposte di pipeline', 'Pipeline proposals')}</h3><p>{report.bundle.summary}</p>{report.bundle.candidates.map(candidate => { const validation = report.validation?.find(v => v.id === candidate.id); const measured = report.dev?.candidates?.find(v => v.id === candidate.id); const built = report.built?.[candidate.id]; return <article className="advisor-candidate" key={candidate.id}><header><h3>{candidate.name}</h3><span className={`tag ${validation?.structural ? 'green' : 'orange'}`}>{validation?.structural ? tr('Struttura valida', 'Valid structure') : tr('Da correggere', 'Needs fixes')}</span>{candidate.id === report.selected_id && <span className="tag purple">{tr('Proposta selezionata', 'Selected proposal')}</span>}</header><ul>{candidate.rationale.map((r, i) => <li key={i}>{r}</li>)}</ul><Preview graph={candidate.graph} label={tr('Anteprima del Flowgraph suggerito', 'Suggested Flowgraph preview')}/><details><summary>{tr('Modifiche e prerequisiti', 'Changes & prerequisites')}</summary><ul>{changes(graph, candidate.graph, locale).map((r, i) => <li key={i}>{r}</li>)}</ul>{candidate.resources.length > 0 && <p>{tr('Risorse da preparare', 'Resources to prepare')}: {candidate.resources.map(r => `${r.key} (${r.kind})`).join(' · ')}</p>}{candidate.tradeoffs.map((r, i) => <p key={i}>{r}</p>)}</details>{validation?.error && <p className="integration-error">{validation.error}</p>}<p className="advisor-hint">{measured?.measured ? tr(`Misurato sui dev · punteggio ${score(measured.score, locale)} · ${score(measured.mean_ms, locale)} ms · costo ${score(measured.cost_usd, locale)} USD`, `Measured on dev · score ${score(measured.score, locale)} · ${score(measured.mean_ms, locale)} ms · cost ${score(measured.cost_usd, locale)} USD`) : `${tr('Qualità da verificare', 'Quality unmeasured')}${measured?.error ? `: ${measured.error}` : ''}`}</p>{built ? <div className="integration-actions"><span className="tag green"><Check size={14}/>{tr('Bozza costruita e riletta', 'Draft built & reviewed')}</span><span className="advisor-hint">{built.functional_check?.status === 'passed' ? tr('Prova funzionale superata', 'Functional check passed') : tr('Prova funzionale non eseguita sui tool operativi esterni', 'Functional check not run on external operational tools')}</span><button className="primary-button" onClick={() => onUse(built.graph, built.name)}>{tr('Apri nel canvas', 'Open on canvas')}<ArrowRight size={15}/></button></div> : <button className="primary-button" disabled={!report.ready || !validation?.structural || active || !!busy || candidate.capability_gaps.length > 0} onClick={() => action('build', async () => { await api(`/api/advisor/jobs/${jobId}/build`, { candidate_id: candidate.id, prepare_resources: candidate.resources.length > 0 }); setRefresh(v => v + 1); })}>{candidate.resources.length ? tr('Prepara risorse e crea bozza', 'Prepare resources & create draft') : tr('Crea bozza nel Flowgraph', 'Create draft in Flowgraph')}<ArrowRight size={15}/></button>}</article>; })}</div>}
      {report?.critic && <p className="advisor-note"><strong>{tr('Critico', 'Critic')} · {report.critic.accepted ? tr('Proposta accettata', 'Proposal accepted') : tr('Revisione richiesta', 'Revision requested')}</strong><span>{report.critic.summary}</span>{report.critic.issues.map((issue, i) => <span key={i}>{issue}</span>)}</p>}
      {report?.verifier && <p className="advisor-note"><strong>{tr('Verifica indipendente', 'Independent verification')} · {report.verifier.accepted ? tr('Superata', 'Passed') : tr('Da completare', 'Incomplete')}</strong><span>{report.verifier.summary}</span>{report.verifier.issues.map((issue, i) => <span key={i}>{issue}</span>)}</p>}
      {report?.test_verification?.status === 'completed' && <p className="advisor-note"><strong>{tr('Test finale separato', 'Final held-out test')}</strong><span>{tr('Candidato', 'Candidate')}: {score(report.test_verification.candidate?.score, locale)} · baseline: {score(report.test_verification.baseline?.score, locale)}. {tr('Queste domande non hanno guidato le revisioni.', 'These questions did not guide revisions.')}</span></p>}
      {report?.explanation && <p>{report.explanation}</p>}
      <details open={active}><summary>{tr('Attività e log', 'Activity & logs')} · {events.length} {tr('eventi recenti', 'recent events')}</summary><div className="advisor-log">{events.map(event => <div key={event.sequence}><time>{new Date(event.timestamp).toLocaleTimeString(locale === 'it' ? 'it-IT' : 'en-US')}</time><strong>{label(event.role)}</strong><span>{eventLabels[event.kind] ?? event.kind}{event.tool ? ` · ${event.tool}` : ''}{event.error || event.message ? ` · ${event.error || event.message}` : ''}</span></div>)}</div></details>
    </div>}
  </section>;
}
