import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Activity, Bot, ArrowDownToLine, ArrowRight, ArrowUpRight, Beaker, BookOpen, ClipboardCheck, Check, ChevronDown, ChevronRight, CircleHelp, Clock3, Database, FileText, FlaskConical, History, Layers3, LoaderCircle, MessageSquare, Network, Search, Settings2, ShieldCheck, Sparkles, Terminal, Workflow, X, Zap } from 'lucide-react';
import './style.css';
import './retrieval.css';
import { ConversationPanel } from './ConversationPanel';
import { RewriteResult } from './RewriteResult';
import type { Conversation } from './memoryTypes';
import { GraphAgentResult } from './GraphAgentResult';
import { GraphRagPanel } from './GraphRagPanel';
import { GraphStudio, type StudioIndex } from './GraphStudio';
import { FlowIcon, stateLabels } from './GraphFlow';
import { ChunkingPanel, chunkingLabel, type ChunkConfig } from './ChunkingPanel';
import { AccountGate, type Account } from './AccountGate';
import { SetupPanel } from './SetupPanel';
import { GoldenDatasetPanel } from './GoldenDatasetPanel';
import { AdvisorPanel } from './AdvisorPanel';
import type { Graph } from './graphTypes';

import './workspace.css';

import type { Citation, SearchMode, Run, Status, Example, Recent, SourceView, Judgment } from './types';
const searchLabels = { bm25: "Lessicale BM25", dense: "Semantica densa", hybrid: "Ibrida RRF", graph: "GraphRAG" };

async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, body === undefined ? undefined : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Impossibile completare la richiesta. Controlla i parametri.');
  return data as T;
}
const number = (n: number | null | undefined, digits = 0) => n == null ? '—' : n.toLocaleString('it-IT', { maximumFractionDigits: digits });
const time = (ms: number | null | undefined) => ms == null ? '—' : ms < 1000 ? `${number(ms, 1)} ms` : `${number(ms / 1000, 2)} s`;
const money = (n: number | null | undefined) => n == null ? '—' : `$${n.toFixed(6)}`;
const percent = (n: number | null | undefined) => n == null ? '—' : `${number(n * 100, 1)}%`;
const shortName = (name: string) => name.replace(/^documents\//, '').replace(/\.md$/i, '').replace(/__/g, ' / ');
const unicodeSlice = (value: string, start: number, end?: number) => Array.from(value).slice(start, end).join('');
const errorText = (error: unknown) => error instanceof Error ? error.message : 'Si è verificato un errore.';

function App({ account, onLogout }: { account: Account | null; onLogout: () => void }) {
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
  const [chunkingBusy, setChunkingBusy] = useState(false);
  const [graphBusy, setGraphBusy] = useState(false);
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState(false);
  const [judging, setJudging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState('answer');
  const [section, setSection] = useState('graphs');
  const [chunkingTarget, setChunkingTarget] = useState<{ nodeId: string; source: StudioIndex } | null>(null);
  const [indexUpdate, setIndexUpdate] = useState<{ nodeId: string; indexId: string; revision: number } | null>(null);
  const [graphRevision, setGraphRevision] = useState(0);
  const [advisorGraph, setAdvisorGraph] = useState<Graph | null>(null);
  const [incomingGraph, setIncomingGraph] = useState<{ graph: Graph; name: string; revision: number } | null>(null);
  const [experimentRevision, setExperimentRevision] = useState(0);
  const [chunkDraft, setChunkDraft] = useState<ChunkConfig | null>(null);
  const workspaceDialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { setChunkDraft(null); }, [status?.index?.id]);
  useEffect(() => { const dialog = workspaceDialog.current; if (!dialog) return; if (section !== 'graphs' && !dialog.open) dialog.showModal(); else if (section === 'graphs' && dialog.open) dialog.close(); }, [section]);
  const [pendingImport, setPendingImport] = useState<string | null>(null);
  async function editParsing(name: string) { if (!status?.index) return; setChunkingBusy(true); setError(null); try { const result = await api<{ id: string }>('/api/documents/reparse', { index_id: status.index.id, document_names: [name] }); setPendingImport(result.id); setSection('setup'); } catch (e) { setError(errorText(e)); } finally { setChunkingBusy(false); } }
  const [expanded, setExpanded] = useState<string | null>(null);
  const [source, setSource] = useState<SourceView | null>(null);
  const [loadingSource, setLoadingSource] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [docSearch, setDocSearch] = useState('');
  const modalRef = useRef<HTMLDialogElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const locked = busy || judging || indexing || chunkingBusy || graphBusy;
  async function indexChanged() {
    const [nextStatus, nextExamples] = await Promise.all([api<Status>('/api/status'), api<Example[]>('/api/questions')]);
    setStatus(nextStatus); setExamples(nextExamples); setRun(null); setExpanded(null); setExampleId(''); setDocumentName('');
  }

  function selectConversation(next: Conversation | null) { if (next?.id !== conversation?.id) setRun(null); setConversation(next); }
  async function acceptRun(result: Run) {
    setRun(result); setQuestion(result.question); setExampleId('');
    await refreshHistory();
    if (result.conversation_id) setConversation(await api<Conversation>(`/api/conversations/${result.conversation_id}`));
  }
  async function refreshHistory() { setRecent(await api<Recent[]>('/api/runs')); }
  useEffect(() => {
    api<Status>('/api/status').then(setStatus).catch(e => setError(errorText(e)));
    api<Example[]>('/api/questions').then(setExamples).catch(() => setExamples([]));
    refreshHistory().catch(e => setError(errorText(e)));
  }, []);
  useEffect(() => {
    if (source) modalRef.current?.showModal();
    else modalRef.current?.close();
  }, [source]);

  useEffect(() => {
    if (!indexing) return;
    const timer = window.setInterval(() => { api<Status>('/api/status').then(setStatus).catch(() => {}); }, 1200);
    return () => window.clearInterval(timer);
  }, [indexing]);
  async function prepareSemantic() {
    setIndexing(true); setError(null);
    try { await api('/api/semantic-index', {}); setStatus(await api<Status>('/api/status')); }
    catch (e) { setError(errorText(e)); }
    finally { setIndexing(false); }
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
    setBusy(true); setError(null); setRun(null); setExpanded(null); setTab('answer');
    try {
      const result = await api<Run>('/api/query', { question, top_k: topK, context_tokens: contextTokens, document_name: documentName || null, benchmark_id: exampleId || null, generate, mode: searchMode, candidate_k: candidateK, rrf_k: rrfK, min_score: minScore, max_per_document: maxPerDocument, section_contains: sectionContains || null, conversation_id: conversation?.id ?? null, conversation_revision: conversation?.revision ?? null, rewrite: conversation && useRewrite ? {} : null });
      await acceptRun(result);
    } catch (e) { setError(errorText(e)); }
    finally { setBusy(false); }
  }
  async function openHistory(id: string) {
    if (locked) return;
    setError(null); setBusy(true); setSection('playground');
    try { const result = await api<Run>(`/api/runs/${id}`); setRun(result); if (result.conversation_id && result.index_id === status?.index?.id) setConversation(await api<Conversation>(`/api/conversations/${result.conversation_id}`)); setQuestion(result.question); setSearchMode(result.retrieval?.mode === 'graph' ? 'bm25' : result.retrieval?.mode ?? 'bm25'); setExampleId(''); setTab('answer'); }
    catch (e) { setError(errorText(e)); }
    finally { setBusy(false); }
  }
  async function openSource(path: string) {
    setLoadingSource(true);
    try { setSource(await api<SourceView>(path)); }
    catch (e) { setError(errorText(e)); }
    finally { setLoadingSource(false); }
  }
  async function judge() {
    if (!run || locked) return;
    const id = run.run_id;
    setJudging(true); setError(null);
    try {
      const result = await api<Judgment>(`/api/runs/${id}/judge`, {});
      setRun(previous => previous?.run_id === id ? { ...previous, judgment: result } : previous);
    } catch (e) { setError(errorText(e)); }
    finally { setJudging(false); }
  }

  const m = run?.metrics;
  const index = status?.index;
  const runMode = run?.retrieval?.mode ?? 'bm25';
  const scoreType = run?.retrieval?.score_type ?? runMode;
  const scoreHelp = scoreType === 'evidence_merge' ? 'Risultati uniti e deduplicati: prima A, poi B. Gli score conservano la scala della propria ricerca.' : scoreType === 'graph_rrf' ? 'Fusione RRF pesata tra ranking del grafo e ranking dei chunk. Non è una probabilità.' : scoreType === 'graph' ? 'Supporto dei nodi visitati e rilevanza BM25, normalizzati sul gruppo di candidati. Non è una probabilità.' : scoreType === 'mmr' ? 'MMR: rilevanza in ingresso normalizzata min–max, meno ridondanza coseno. I risultati seguono l’ordine di selezione, non lo score decrescente.' : scoreType === 'rerank' ? 'Score del modello reranker OpenRouter; non è una probabilità di correttezza.' : scoreType === 'query_rrf' ? 'RRF tra i ranking delle diverse query. Non è una probabilità.' : runMode === 'bm25' ? 'BM25: punteggio lessicale non limitato, non una probabilità.' : runMode === 'dense' ? 'Similarità coseno tra vettori normalizzati, da -1 a 1. Non è una probabilità.' : 'RRF: somma di 1 / (costante + posizione) nelle due classifiche. Non è una probabilità.';
  return <div className="app-shell">
    <aside className="workspace-rail" aria-label="Strumenti del workspace">
      <button className="rail-brand" aria-label="Torna al Flowgraph" onClick={() => setSection('graphs')}>A</button>
      <span className="rail-current" title="Workspace Flowgraph"><Workflow size={21}/></span>
      <button title="Documenti" aria-label="Apri documenti" onClick={() => setSection('corpus')}><Database size={21}/><small>Documenti</small></button>
      <button title="Consulente" aria-label="Apri consulente di progetto" onClick={() => setSection('advisor')}><Bot size={21}/><small>Consulente</small></button>
      <button title="Golden dataset" aria-label="Apri golden dataset" onClick={() => setSection('golden')}><ClipboardCheck size={21}/><small>Golden dataset</small></button>
      <button title="Risultati e test" aria-label="Apri risultati e test" onClick={() => setSection('playground')}><MessageSquare size={21}/><small>Risultati</small></button>
      <button title="Conoscenza GraphRAG" aria-label="Apri conoscenza GraphRAG" onClick={() => setSection('knowledge')}><Network size={21}/><small>Conoscenza</small></button>
      <button title="Configurazione" aria-label="Apri configurazione" onClick={() => setSection('setup')}><Settings2 size={21}/><small>Impostazioni</small></button>
      <span className="rail-avatar" title={account?.username ?? 'Workspace locale'}>{(account?.username ?? 'AI').slice(0, 2).toUpperCase()}</span>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div><strong className="workspace-brand">AI Studio</strong><span>/</span><span>Il mio laboratorio</span></div><div className="connection"><span className={`status-dot ${status?.llm_configured ? '' : 'muted'}`}/>{status?.llm_configured ? 'Chiave OpenRouter salvata' : 'OpenRouter da configurare'}</div></header>
      <main className="workspace-main">
        <div className="workspace-heading"><div><span className="eyebrow">WORKSPACE / FLOWGRAPH</span><h1>Collega le idee.<br className="mobile-break"/> Costruisci le risposte.</h1><p>Una pipeline, tutti i tuoi strumenti. Seleziona un nodo per iniziare.</p></div><span className="workspace-model"><Sparkles size={16}/>{status?.model ?? 'Caricamento…'}</span></div>
        {index && <details className="workspace-conversation" open><summary><MessageSquare size={14}/>Memoria e conversazione <ChevronDown size={13}/></summary><ConversationPanel indexId={index.id} session={conversation} onSelect={selectConversation} locked={locked} model={status?.model ?? ''}/></details>}
        {status ? <GraphStudio incomingGraph={incomingGraph} onGraphChange={setAdvisorGraph} experimentRevision={experimentRevision} onDocuments={() => setSection('corpus')} loadRevision={graphRevision} conversation={conversation} status={status} examples={examples} locked={locked} lastRun={run} onBusy={setGraphBusy} onRun={async result => { await acceptRun(result); setSearchMode(result.retrieval?.mode === 'graph' ? 'bm25' : result.retrieval?.mode ?? 'bm25'); }} onOpenResult={() => { setSection('playground'); setTab('answer'); }} indexUpdate={indexUpdate} onChunking={(nodeId, source) => { setChunkingTarget({ nodeId, source }); setChunkDraft(source.chunk_config); setSection('chunking'); }} onKnowledge={() => setSection('knowledge')} onPrepareDense={() => { setSection('playground'); setSearchMode('dense'); }}/> : <section className="workspace-empty panel"><Workflow size={42}/><h2>{error ? 'Il workspace non è disponibile.' : 'Caricamento del workspace…'}</h2><p>{error ?? 'Caricamento del Flowgraph…'}</p></section>}
        <dialog ref={workspaceDialog} className={`workspace-dialog workspace-dialog-${section}`} onCancel={() => setSection('graphs')} onClose={() => setSection('graphs')}>
          <div className="workspace-dialog-bar"><span><Workflow size={16}/>Workspace Flowgraph</span><button aria-label="Chiudi pannello e torna al Flowgraph" onClick={() => setSection('graphs')}><X size={20}/>Torna al Flowgraph</button></div>
        <div className="page-heading"><div><div className="eyebrow"><span/>AI STUDIO</div><h1>{section === 'advisor' ? 'Progetta con gli esperti.' : section === 'golden' ? 'Golden dataset.' : section === 'setup' ? 'Prepara il tuo laboratorio.' : section === 'knowledge' ? 'Connetti la conoscenza.' : section === 'graphs' ? 'Disegna la tua pipeline.' : section === 'chunking' ? 'Dai forma al contesto.' : section === 'corpus' ? 'Il tuo corpus.' : 'Playground RAG.'}</h1><p>{section === 'advisor' ? 'Definisci prima il progetto teorico della pipeline.' : section === 'golden' ? 'Domande, risposte attese e fonti per valutare le tue pipeline.' : section === 'setup' ? 'Scegli modelli e credenziali. Carica i documenti. Controlla cosa entra nel tuo indice.' : section === 'knowledge' ? 'Crea un grafo dai documenti. Scegli gli ingressi. Segui le relazioni.' : section === 'graphs' ? 'Collega i passaggi. Configura la ricerca. Osserva ogni risultato.' : section === 'chunking' ? 'Scegli i confini. Ispeziona i passaggi. Confronta le versioni.' : section === 'corpus' ? 'Le fonti che alimentano le tue risposte, nella versione indicizzata.' : 'Fai una domanda. Esplora le fonti. Misura il risultato.'}</p></div><div className="model-badge"><span className="model-icon"><Sparkles size={17}/></span><div><small>MODELLO GENERATIVO</small><strong>{status?.model.replace(/^qwen\//, '') ?? 'Caricamento…'}</strong><span>via OpenRouter</span></div></div></div>
        {!index && section !== 'setup' && <div className="setup-plan"><p>Modalità bozza: puoi disegnare e salvare il Flowgraph ora. Per validarlo ed eseguirlo, indicizza i documenti in seguito.</p></div>}
        {error && <div role="alert" className="error-banner"><Activity size={17}/><span>{error}</span><button aria-label="Chiudi errore" onClick={() => setError(null)}><X size={15}/></button></div>}

        {section === 'graphs' ? null : section === 'advisor' ? <AdvisorPanel index={index ?? null} graph={advisorGraph} configured={status?.llm_configured ?? false} model={status?.model ?? ''} locked={locked} onSetup={() => setSection('setup')} onUse={(graph, name) => { setIncomingGraph({ graph, name, revision: Date.now() }); setSection('graphs'); }}/> : section === 'golden' ? <GoldenDatasetPanel index={index ?? null} locked={locked} onSetup={() => setSection('setup')} onExperiments={() => { setSection('graphs'); setExperimentRevision(value => value + 1); }}/> : section === 'setup' ? <SetupPanel initialImportId={pendingImport} account={account} onChanged={indexChanged} locked={locked} onBusy={setChunkingBusy} onLogout={onLogout}/> : section === 'knowledge' && status && index ? <GraphRagPanel status={status} locked={locked} conversation={conversation} lastRun={run} onBusy={setGraphBusy} onRun={acceptRun} onOpenResult={() => { setSection('playground'); setTab('answer'); }} onOpenSource={openSource} onUseGraph={() => { setGraphRevision(previous => previous + 1); setSection('graphs'); }}/> : section === 'chunking' && index ? <ChunkingPanel activateResult={!chunkingTarget} onApplied={chunkingTarget ? async result => { const source = await api<StudioIndex>(`/api/indexes/${result.index_id}`); setIndexUpdate({ nodeId: chunkingTarget.nodeId, indexId: result.index_id, revision: Date.now() }); setChunkingTarget({ ...chunkingTarget, source }); setChunkDraft(source.chunk_config); } : undefined} initialConfig={chunkDraft ?? undefined} onConfigChange={setChunkDraft} index={chunkingTarget?.source ?? index} locked={locked} configured={status?.llm_configured ?? false} onBusy={setChunkingBusy} onChange={indexChanged}/> : section === 'corpus' ? <section className="corpus-panel panel"><div className="panel-title"><div><Database size={17}/><h2>Documenti indicizzati</h2><button className="secondary-button" disabled={locked} onClick={() => setSection('setup')}>Carica documenti</button><span className="tag">{index?.documents ?? 0} documenti · {index?.chunks ?? 0} chunk</span></div></div><label className="doc-search"><Search size={17}/><input placeholder="Cerca un documento…" value={docSearch} onChange={e => setDocSearch(e.target.value)}/></label><p className="chunk-note">Per cambiare OCR, immagini o tabelle usa Modifica parsing sul documento. Per cambiare soltanto i confini dei chunk apri Chunking.</p><div className="document-grid">{index?.names.filter(name => name.toLowerCase().includes(docSearch.toLowerCase())).map(name => <div className="corpus-document" key={name}><button onClick={() => { setDocumentName(name); setSection('playground'); setShowSettings(true); textarea.current?.focus(); }}><FileText size={22}/><div><strong>{shortName(name)}</strong><small>{name.toLowerCase().endsWith('.pdf') ? 'PDF' : 'Markdown'} · versione {index.id.slice(0, 8)}</small></div><ArrowUpRight size={16}/></button><button className="text-button corpus-reparse" disabled={locked} aria-label={`Modifica parsing ${name}`} onClick={() => editParsing(name)}>Modifica parsing · OCR, tabelle e immagini</button></div>)}</div>{!index && <p className="muted-text">Nessun indice disponibile. Apri Configurazione per caricare e indicizzare i tuoi documenti.</p>}</section> : <>
          <form className="query-panel panel" onSubmit={submit}>
            <div className="query-chunking"><span><Layers3 size={14}/>{chunkingLabel(index?.chunk_config.strategy ?? 'tokens')} · {index?.chunks ?? 0} chunk · versione {index?.id.slice(0, 8)}</span><button type="button" disabled={locked} onClick={() => { setChunkingTarget(null); setChunkDraft(null); setSection('chunking'); }}>Configura chunking</button></div>
            {run && (run.source_index_ids?.length ?? 0) > 1 ? <p className="run-version-note">Questa esecuzione usa {run.source_index_ids?.length} versioni di indice. Apri Flowgraph per vedere il chunking e la ricerca di ciascun ramo.</p> : run && run.index_id !== index?.id && <p className="run-version-note">Questa esecuzione usa la versione {run.index_id.slice(0, 8)} ({chunkingLabel(run.chunk_config.strategy)}). La prossima domanda userà l’indice attivo.</p>}
            {run?.graph?.nodes.some(n => ['multi_query', 'hyde', 'mmr', 'rerank', 'graph_retrieve', 'graph_agent', 'rewrite'].includes(n.type)) && <p className="graph-result-note">Questo risultato usa una pipeline Flowgraph. <button type="button" onClick={() => setSection('graphs')}>Apri Flowgraph per ripetere il percorso</button>.</p>}
            <div className="rewrite-toggle"><label className="studio-checkbox"><input type="checkbox" aria-label="Rewrite conversazionale Playground" disabled={locked} checked={useRewrite} onChange={e => setUseRewrite(e.target.checked)}/>Rewrite con memoria</label><small>{conversation ? conversation.title : 'Attivo quando selezioni una chat'}</small></div><div className="query-top"><label htmlFor="question"><MessageSquare size={16}/>La tua domanda</label><label className="examples-select"><Sparkles size={13}/><select aria-label="Domande di esempio" value={exampleId} disabled={locked} onChange={e => chooseExample(e.target.value)}><option value="">Prova una domanda annotata</option>{examples.map(e => <option key={e.id} value={e.id}>{e.id} · {e.question}</option>)}</select><ChevronDown size={13}/></label></div>
            <div className="search-type-picker" role="radiogroup" aria-label="Tipo di ricerca">{(['bm25', 'dense', 'hybrid'] as SearchMode[]).map(mode => <button key={mode} type="button" role="radio" aria-checked={searchMode === mode} disabled={locked} className={searchMode === mode ? 'selected' : ''} onClick={() => setSearchMode(mode)}>{mode === 'bm25' ? <Search size={16}/> : mode === 'dense' ? <Sparkles size={16}/> : <Layers3 size={16}/>}<span><strong>{searchLabels[mode]}</strong><small>{mode === 'bm25' ? 'Corrispondenza tra parole' : mode === 'dense' ? 'Significato · embedding' : 'BM25 + semantica'}</small></span><span className="radio-indicator"/></button>)}</div>
            {searchMode !== 'bm25' && <div className={`semantic-notice ${status?.semantic?.ready ? 'ready' : ''}`}><div>{status?.semantic?.ready ? <Check size={15}/> : <Database size={15}/>}<span><strong>{status?.semantic?.ready ? 'Indice semantico pronto' : indexing ? 'Preparazione degli embedding…' : 'Prepara l’indice semantico'}</strong><small>{status?.semantic?.ready ? `${status.semantic.model} · ${status.semantic.dimensions} dimensioni · OpenRouter` : `${status?.semantic?.cached_chunks ?? 0}/${index?.chunks ?? 0} chunk in cache · fino a ${status?.semantic?.calls ?? '—'} chiamate · stima ${money(status?.semantic?.cost_upper_bound_estimate_usd)} USD`}</small></span></div>{!status?.semantic?.ready && <button className="secondary-button" type="button" disabled={locked || !status?.llm_configured || !status?.semantic?.within_budget} onClick={prepareSemantic}>{indexing ? <LoaderCircle className="spin" size={14}/> : <Zap size={14}/>} {indexing ? 'Indicizzazione…' : 'Prepara embedding'}</button>}</div>}
            <textarea id="question" ref={textarea} placeholder="Come posso gestire gli errori HTTP in FastAPI?" value={question} disabled={locked} onChange={e => { setQuestion(e.target.value); setExampleId(''); }} onKeyDown={e => { if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); submit(); } }} maxLength={4000}/>
            <p className="query-help">{searchMode === 'bm25' ? 'La ricerca lessicale confronta le parole della domanda con quelle presenti nei documenti.' : 'Embedding multilingue: puoi cercare anche in italiano nei documenti inglesi.'}</p>
            {showSettings && <div className="settings-row"><label>Top-k<input aria-label="Top-k" type="number" min="1" max="20" value={topK} onChange={e => setTopK(Number(e.target.value))} disabled={locked}/></label><label>Budget contesto<input aria-label="Budget contesto" type="number" min="128" max="8000" step="1" value={contextTokens} onChange={e => setContextTokens(Number(e.target.value))} disabled={locked}/></label><label className="document-filter">Documenti<select aria-label="Filtro documento" value={documentName} onChange={e => setDocumentName(e.target.value)} disabled={locked}><option value="">Tutto il corpus</option>{index?.names.map(name => <option value={name} key={name}>{shortName(name)}</option>)}</select></label><label>Candidati per ricerca<input aria-label="Candidati per ricerca" type="number" min={topK} max="100" value={candidateK} onChange={e => setCandidateK(Number(e.target.value))} disabled={locked}/></label>{searchMode === 'hybrid' && <><label>Costante RRF<input aria-label="Costante RRF" type="number" min="1" max="1000" value={rrfK} onChange={e => setRrfK(Number(e.target.value))} disabled={locked}/></label></>}<label>Score minimo<input aria-label="Score minimo retrieval" type="number" min="-1" step="0.01" value={minScore ?? ''} placeholder="Nessuna soglia" onChange={e => setMinScore(e.target.value === '' ? null : Number(e.target.value))} disabled={locked}/></label><label>Chunk per documento<input aria-label="Massimo chunk per documento retrieval" type="number" min="1" max="100" value={maxPerDocument ?? ''} placeholder="Nessun limite" onChange={e => setMaxPerDocument(e.target.value === '' ? null : Number(e.target.value))} disabled={locked}/></label><label className="section-filter">La sezione contiene<input aria-label="Filtro sezione retrieval" value={sectionContains} maxLength={200} placeholder="Nessun filtro" onChange={e => setSectionContains(e.target.value)} disabled={locked}/></label><small className="retrieval-threshold-note">La soglia usa lo score grezzo del metodo scelto: BM25, coseno o RRF.</small></div>}
            <div className="query-footer"><div className="query-options"><button className={`settings-toggle ${showSettings ? 'is-active' : ''}`} type="button" aria-expanded={showSettings} onClick={() => setShowSettings(!showSettings)}><Settings2 size={15}/>Parametri<span>{topK} chunk</span></button><div className="mode-switch" aria-label="Modalità di esecuzione"><button type="button" className={generate ? 'selected' : ''} disabled={locked} onClick={() => setGenerate(true)}>RAG completo</button><button type="button" className={!generate ? 'selected' : ''} disabled={locked} onClick={() => setGenerate(false)}>Solo retrieval</button></div></div><button className="primary-button" type="submit" disabled={!question.trim() || locked || !index || (searchMode !== 'bm25' && !status?.semantic?.ready)}>{busy ? <LoaderCircle className="spin" size={16}/> : <ArrowRight size={16}/>}<span>{busy ? 'Esecuzione in corso…' : 'Esegui domanda'}</span><kbd>Ctrl ↵</kbd></button></div>
            {status && !status.llm_configured && <p className="configuration-note">{status.configuration_error} · Puoi usare la modalità Solo retrieval.</p>}
          </form>
          <div className="overview-metrics">
            <Metric icon={<Clock3 size={16}/>} label="Tempo totale" value={time(m?.total_ms)} note={m ? `Retrieval ${time(m.retrieval_ms)}` : 'Dalla domanda al risultato'}/>
            <Metric icon={<Layers3 size={16}/>} label="Chunk recuperati" value={m ? `${m.retrieved_chunks}` : '—'} note={m ? `${m.context_chunks} nel contesto · ${m.retrieved_documents} documenti` : `Top-k impostato a ${topK}`}/>
            <Metric icon={<Zap size={16}/>} label="Token risposta finale" value={number(m?.total_tokens)} note={m ? `${number(m.prompt_tokens)} input / ${number(m.completion_tokens)} output` : 'Consumo riportato da OpenRouter'}/>
            <Metric icon={<Activity size={16}/>} label="Costo query" value={money(m?.query_cost_usd ?? m?.cost_usd)} note={(m?.query_cost_usd ?? m?.cost_usd) != null ? 'USD · riportato da OpenRouter' : 'Generazione + embedding domanda'}/>
          </div>
          <div className="results-grid">
            <section className="response-panel panel"><div className="tabs" role="tablist" aria-label="Risultato">{[['answer', 'Risposta'], ['metrics', 'Metriche'], ['trace', 'Trace']].map(([key, title]) => <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)} className={tab === key ? 'selected' : ''}>{key === 'answer' ? <MessageSquare size={15}/> : key === 'metrics' ? <Activity size={15}/> : <Terminal size={15}/>} {title}</button>)}{run && <a className="export-button" href={`/api/runs/${run.run_id}/export`} title="Scarica run JSON" aria-label="Scarica run JSON"><ArrowDownToLine size={16}/></a>}</div>
              {!run ? <div className="empty-result"><div className={`empty-symbol ${busy ? 'working' : ''}`}>{busy ? <LoaderCircle size={29} className="spin"/> : <MessageSquare size={28}/>}</div><h2>{busy ? 'La ricerca è in corso' : 'Ogni risposta parte da una fonte.'}</h2><p>{busy ? 'Recuperiamo i passaggi utili e costruiamo una risposta dai documenti.' : 'Inserisci una domanda per vedere la risposta, le citazioni e ciò che accade nella pipeline.'}</p>{!busy && <button className="text-button" onClick={() => chooseExample(examples.find(e => e.id === 'dev-07')?.id ?? examples[0]?.id ?? '')}>Prova un esempio <ArrowRight size={14}/></button>}</div> : tab === 'answer' ? <div className="answer-content"><div className="answer-status"><span className={`tag ${run.status === 'completed' ? 'green' : run.status === 'retrieval_only' ? '' : 'orange'}`}>{run.status === 'completed' ? <Check size={12}/> : <Activity size={12}/>} {run.status === 'completed' ? run.answer?.abstained ? 'Astensione' : 'Risposta completata' : run.status === 'retrieval_only' ? 'Solo retrieval' : 'Generazione non completata'}</span><span className="tiny-label">{run.run_id.slice(0, 8)}</span></div><RewriteResult value={run.rewrite}/><GraphAgentResult decision={run.agent_decision}/><div className="answer-text">{run.answer?.text ?? (run.status === 'retrieval_only' ? 'Le fonti sono pronte. Esplora i chunk recuperati nel pannello a destra oppure esegui la domanda in modalità RAG completo.' : run.error ?? 'Nessuna risposta disponibile.')}</div>{!!run.answer?.citations.length && <div className="answer-sources"><h3><BookOpen size={14}/>Fonti citate</h3>{run.answer.citations.map(c => <button key={c.label} disabled={loadingSource} onClick={() => openSource(`/api/runs/${run.run_id}/source/${c.label}`)}><span>{c.label}</span><div>{shortName(c.name)}<small>{c.page ? `Pagina ${c.page}` : 'Apri il passaggio nel documento'}</small></div><ArrowUpRight size={15}/></button>)}</div>}<div className="answer-provenance"><ShieldCheck size={14}/><span>{run.model ?? status?.model} {run.upstream_provider ? `· ${run.upstream_provider}` : ''}<small>Le citazioni verificano i riferimenti; il supporto delle affermazioni richiede una valutazione.</small></span></div></div> : tab === 'metrics' ? <div className="metrics-content"><div className="metric-section-heading"><div><h2>Qualità del retrieval</h2><p>{m?.quality.available ? 'Misurata sulle evidenze annotate della domanda.' : 'Seleziona una domanda annotata per misurare il recupero.'}</p></div><span className="tag">Ground truth</span></div><div className="quality-grid"><Score label="Evidence Recall@5" value={percent(m?.quality.evidence_recall_at_5)} help="Evidenze coperte almeno all’80% dall’unione dei primi 5 chunk."/><Score label={`Precision@${m?.quality.k ?? topK}`} value={percent(m?.quality.precision_at_k)} help="Chunk che intersecano un’evidenza annotata divisi per k; risultati mancanti contano come non rilevanti."/><Score label={`MRR@${m?.quality.k ?? topK}`} value={number(m?.quality.mrr_at_k, 3)} help="Reciproco della posizione del primo chunk che interseca un’evidenza."/><Score label={`nDCG@${m?.quality.k ?? topK}`} value={number(m?.quality.ndcg_at_k, 3)} help="Qualità del ranking con rilevanza binaria e sconto logaritmico."/></div><div className="inline-metric"><span>Insieme completo di evidenze</span><strong>{m?.quality.complete_evidence == null ? 'Non misurato' : m.quality.complete_evidence ? 'Recuperato' : 'Incompleto'}</strong></div><div className="inline-metric" title="Copertura delle evidenze annotate nel contesto effettivo, dopo espansione e budget. Recall@5 sopra misura invece i passaggi cercati."><span>Evidenze nel contesto del modello</span><strong>{percent(m?.context_evidence_recall)}</strong></div><div className="inline-metric"><span>Validità dei riferimenti citati</span><strong>{percent(m?.citation_validity)}</strong></div><div className="metric-section-heading judge-heading"><div><h2>Qualità della risposta</h2><p>Valutazione del modello su rubrica 0 / 0,5 / 1. Da verificare.</p></div><span className="tag purple">Stima LLM</span></div>{run.judgment ? <>{run.judgment.status === 'completed' && run.judgment.grades ? <div className="judge-scores">{[['faithfulness', 'Faithfulness'], ['answer_relevance', 'Pertinenza'], ['answer_correctness', 'Correttezza']].map(([key, title]) => { const grade = run.judgment!.grades![key as keyof NonNullable<Judgment['grades']>]; return <div key={key}><div><strong>{title}</strong><span>{grade.score == null ? 'Non valutabile' : number(grade.score, 1)}</span></div><p>{grade.explanation}</p></div>; })}</div> : <p className="inline-error">{run.judgment.error}</p>}<p className="judge-footnote">Valutazione salvata · {time(run.judgment.duration_ms)} · {money(run.judgment.cost)} USD · {run.judgment.model}</p></> : <div className="judge-invitation"><p>Controlla supporto nelle fonti e pertinenza. La correttezza richiede una risposta di riferimento.</p><button className="secondary-button" disabled={run.status !== 'completed' || locked} onClick={judge}>{judging ? <LoaderCircle size={15} className="spin"/> : <Sparkles size={15}/>} {judging ? 'Valutazione in corso…' : 'Valuta qualità · 1 chiamata'}</button><small>Chiamata OpenRouter aggiuntiva, contabilizzata separatamente.</small></div>}{run.benchmark && <details className="reference-answer"><summary>Risposta di riferimento <ChevronDown size={14}/></summary><p>{run.benchmark.expected_answer}</p><small>Annotazione di sviluppo · revisione umana da completare</small></details>}{run.retrieval?.embedding_config && <div className="embedding-details"><span>Embedding domanda · {run.retrieval?.embedding_config?.model}</span><span>{m?.embedding_cache_hit ? 'Da cache · nessuna chiamata' : `${number(m?.embedding_tokens)} token · ${time(m?.embedding_ms)} · ${money(m?.embedding_cost_usd)} USD`}</span></div>}{run.pipeline && <div className="pipeline-cost-details">{run.pipeline.requests_attempted} richieste API complessive · {number(m?.api_total_tokens)} token API · memoria, rewrite, agente, multi-query, HyDE e reranking: {money(m?.retrieval_enhancement_cost_usd)} USD. Costo query comprensivo di tutti i nodi.</div>}<div className="runtime-grid"><Score label="Generazione" value={time(m?.generation_ms)} help="Durata del nodo generativo, comprensiva della richiesta API."/><Score label="Contesto" value={`${number(m?.context_tokens_e5)} token`} help="Conteggio con tokenizer E5, distinto dai token fatturati dal generatore."/></div></div> : <div className="trace-content"><div className="metric-section-heading"><div><h2>Una domanda, ogni passaggio</h2><p>Eventi del motore eseguiti per questa run.</p></div></div>{run.trace.map(event => <div className="trace-row" key={event.sequence}><span className={`trace-icon ${event.status === 'failed' ? 'failed' : ''}`}>{<FlowIcon state={event.diagnostics?.skipped ? 'skipped' : event.status}/>}</span><div><strong>{({ query: 'Domanda', index_ref: 'Indice', rewrite: 'Riscrittura e memoria', graph_agent: 'Decisione Agent Graph', graph_retrieve: 'Ricerca e traversata GraphRAG', retrieve: runMode === 'bm25' ? 'Recupero BM25' : runMode === 'dense' ? 'Ricerca semantica' : 'Fusione RRF', multi_query: 'Varianti della domanda', hyde: 'Passaggi ipotetici HyDE', mmr: 'Diversificazione MMR', rerank: 'Reranking OpenRouter', context: 'Composizione del contesto', generate: 'Generazione' } as Record<string, string>)[event.node_type] ?? event.node_type}</strong><small>{event.error ?? (typeof event.diagnostics?.reason === 'string' ? event.diagnostics.reason : stateLabels[event.diagnostics?.skipped ? 'skipped' : event.status] ?? event.status)}</small></div><span>{time(event.duration_ms)}</span></div>)}<a className="text-button trace-export" href={`/api/runs/${run.run_id}/export`}>Scarica la trace completa <ArrowDownToLine size={14}/></a></div>}
            </section>
            <section className="chunks-panel panel"><div className="panel-title"><div><Layers3 size={16}/><h2>Chunk recuperati</h2><span className="count-pill">{run?.retrieved.length ?? 0}</span></div><span className="tiny-label" title={scoreHelp}>{scoreType === 'evidence_merge' ? 'RISULTATI UNITI' : scoreType === 'graph_rrf' ? 'RRF GRAFO ↓' : scoreType === 'graph' ? 'GRAFO ↓' : scoreType === 'mmr' ? 'MMR · SELEZIONE' : scoreType === 'rerank' ? 'RERANK ↓' : scoreType === 'query_rrf' ? 'RRF QUERY ↓' : runMode === 'bm25' ? 'BM25 ↓' : runMode === 'dense' ? 'COSENO ↓' : 'RRF ↓'}</span></div>{!run?.retrieved.length ? <div className="empty-chunks"><Search size={28}/><h3>{run ? 'Nessun passaggio trovato' : 'Le evidenze, in primo piano.'}</h3><p>{run ? 'Prova termini presenti nei documenti o amplia il filtro.' : 'Qui vedrai i passaggi recuperati, il punteggio e le fonti originali.'}</p><div className="ghost-chunk"><span/><span/><span/></div></div> : <div className="chunk-list">{run.retrieved.map((hit, rank) => { const contains = (c: Citation) => c.source.document_id === hit.chunk.source.document_id && c.source.start <= hit.chunk.source.start && c.source.end >= hit.chunk.source.end; const c = run.context_citations.find(contains); const cited = run.answer?.citations.some(contains); const isExpanded = expanded === hit.chunk.id; return <article key={hit.chunk.id} className={`chunk-card ${isExpanded ? 'expanded' : ''}`}><div className="chunk-top"><span className="chunk-rank">{String(rank + 1).padStart(2, '0')}</span><span className={`tag ${cited ? 'green' : ''}`}>{cited ? 'Citato' : c ? 'Nel contesto' : 'Fuori contesto'}</span><span className="bm25-score" title={scoreHelp}>{hit.score.toFixed(runMode === 'hybrid' ? 6 : 3)} <small>score</small></span></div><h3><FileText size={14}/>{shortName(hit.chunk.metadata.name ?? '')}</h3><p className="chunk-section">{hit.chunk.page ? `Pagina ${hit.chunk.page} · ` : ''}{hit.chunk.section ?? 'Testo del documento'}</p>{runMode === 'hybrid' && <p className="chunk-components">BM25 #{hit.components?.bm25_rank ?? '—'} · coseno #{hit.components?.cosine_rank ?? '—'} {hit.components?.cosine != null ? `(${hit.components.cosine.toFixed(3)})` : ''}</p>}<pre className={isExpanded ? '' : 'clamped'}>{hit.chunk.text}</pre><div className="chunk-expanded-note">{hit.chunk.context_source && <>{hit.chunk.context_kind === 'parent' ? 'Ricerca sul child · contesto parent' : 'Ricerca sulla frase · contesto con frasi vicine'}{c && <> · <button disabled={loadingSource} onClick={() => openSource(`/api/runs/${run.run_id}/source/${c.label}`)}>Apri contesto {c.label}</button></>}{run.context_expansions?.some(e => e.chunk_id === hit.chunk.id && e.fallback_to_child) ? ' · budget: usato solo il passaggio' : ''}</>}</div><div className="chunk-footer"><span>{hit.chunk.metadata.element_type ? `${hit.chunk.metadata.element_type} · ` : ''}{hit.chunk.metadata.evidence_type?.startsWith('model_') ? 'Derivato AI · ' : ''}{hit.chunk.token_count} token · {c?.label ?? `R${rank + 1}`}</span><div><button onClick={() => setExpanded(isExpanded ? null : hit.chunk.id)} aria-label={`${isExpanded ? 'Riduci' : 'Espandi'} chunk ${rank + 1}`}>{isExpanded ? 'Riduci' : 'Espandi'}<ChevronDown size={12}/></button><button disabled={loadingSource} aria-label={`Apri fonte chunk ${rank + 1}`} title="Apri fonte originale" onClick={() => openSource(`/api/runs/${run.run_id}/chunks/${hit.chunk.id}/source`)}><ArrowUpRight size={15}/></button></div></div></article>; })}</div>}</section>
          </div>
          <section className="workspace-history"><h2>Esecuzioni recenti</h2>{recent.length === 0 ? <p>Le tue esecuzioni appariranno qui.</p> : recent.map(item => <button key={item.id} data-run-id={item.id} disabled={locked} onClick={() => openHistory(item.id)}><History size={14}/>{item.question}</button>)}</section><footer className="page-footer"><span><ShieldCheck size={13}/>Fonti versionate · esecuzioni tracciate</span><span>{index ? `${index.documents} documenti / ${index.chunks} chunk` : 'Corpus non indicizzato'}<span className="footer-dot"/>{searchLabels[run ? runMode : searchMode]}</span></footer>
        </>}
        </dialog>
      </main>
    </div>
    <dialog ref={modalRef} className="source-dialog" onCancel={() => setSource(null)} onClick={e => { if (e.target === modalRef.current) setSource(null); }}><div className="source-dialog-header"><div><span className="eyebrow">FONTE E PROVENIENZA</span><h2>{source ? shortName(source.name) : ''}</h2></div><button aria-label="Chiudi fonte" onClick={() => setSource(null)}><X size={20}/></button></div>{source && <><div className="source-metadata"><span>{source.citation.page ? `Pagina ${source.citation.page}` : 'Testo canonico'}</span><span>Versione {source.citation.source.document_id.slice(0, 12)}</span>{run && <a className="text-button" href={`/api/documents/${run.index_id}/${source.citation.source.document_id}/original`}>Scarica originale</a>}<span>Caratteri {source.citation.source.start}–{source.citation.source.end}</span></div>{source.citation.metadata?.image_artifact && <img className="source-image" src={`/api/assets/${source.citation.metadata.image_artifact}`} alt="Regione originale della fonte"/>}{source.citation.metadata?.evidence_type?.startsWith('model_') && <p className="evidence-origin">Contenuto derivato dal modello: {source.citation.metadata.evidence_type} · {source.citation.metadata.model}. Verifica la regione originale.</p>}<pre className="source-text">{unicodeSlice(source.text, 0, source.citation.source.start)}<mark ref={el => { if (el) window.setTimeout(() => el.scrollIntoView({ block: 'center' }), 80); }}>{unicodeSlice(source.text, source.citation.source.start, source.citation.source.end)}</mark>{unicodeSlice(source.text, source.citation.source.end)}</pre></>}</dialog>
  </div>;
}

function Metric({ icon, label, value, note }: { icon: React.ReactNode; label: string; value: string; note: string }) { return <div className="metric-card"><div className="metric-label">{icon}{label}</div><strong>{value}</strong><p>{note}</p></div>; }
function Score({ label, value, help }: { label: string; value: string; help: string }) { return <div className="score-card"><div>{label}<span title={help} tabIndex={0} aria-label={help}><CircleHelp size={12}/></span></div><strong>{value}</strong></div>; }

createRoot(document.getElementById('root')!).render(<AccountGate>{(account, logout) => <App key={account?.id ?? 'legacy'} account={account} onLogout={logout}/>}</AccountGate>);
