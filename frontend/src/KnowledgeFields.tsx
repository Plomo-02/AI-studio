import { useEffect, useState } from 'react';
import { CommaList } from './KnowledgeInputs';
import { api as knowledgeApi } from './api';
import { knowledgeMethodLabel, type KnowledgeConfig, type KnowledgeSummary, type KnowledgeVersion } from './knowledgeTypes';

export function KnowledgeFields({ value, onChange, indexId, documentNames, disabled = false, compact = false }: {
  value: KnowledgeConfig; onChange: (key: string, value: unknown) => void; indexId: string; documentNames: string[]; disabled?: boolean; compact?: boolean;
}) {
  const [versions, setVersions] = useState<KnowledgeVersion[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [summary, setSummary] = useState<KnowledgeSummary | null>(null);
  const [lookup, setLookup] = useState('');
  const [choices, setChoices] = useState<{ id: string; label: string; kind: string; entity_type: string }[]>([]);
  const graphId = (value.knowledge_graph_id as string | null) || activeId;
  useEffect(() => { knowledgeApi<{ active_id: string | null; versions: KnowledgeVersion[] }>(`/api/knowledge?index_id=${indexId}`).then(r => { setVersions(r.versions); setActiveId(r.active_id); }).catch(() => { setVersions([]); setActiveId(null); }); }, [indexId]);
  useEffect(() => { if (!graphId) { setSummary(null); return; } let cancelled = false; knowledgeApi<{ summary: KnowledgeSummary }>(`/api/knowledge/${graphId}?limit=10`).then(r => { if (!cancelled) setSummary(r.summary); }).catch(() => { if (!cancelled) setSummary(null); }); return () => { cancelled = true; }; }, [graphId]);
  useEffect(() => {
    if (!graphId || value.search_mode !== 'paths') return;
    let cancelled = false;
    const timer = window.setTimeout(() => knowledgeApi<typeof choices>(`/api/knowledge/${graphId}/find?text=${encodeURIComponent(lookup)}`).then(r => { if (!cancelled) setChoices(r); }).catch(() => setChoices([])), 250);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [graphId, lookup, value.search_mode]);
  const n = (key: string, label: string, fallback: number, min: number, max: number, step = 1, optional = false) => <label>{label}<input aria-label={label} disabled={disabled} type="number" min={min} max={max} step={step} value={value[key] == null ? optional ? '' : fallback : Number(value[key])} placeholder={optional ? 'Nessun limite' : ''} onChange={e => onChange(key, e.target.value === '' && optional ? null : Number(e.target.value))}/></label>;
  const select = (key: string, label: string, fallback: string, values: [string, string][]) => <label>{label}<select aria-label={label} disabled={disabled} value={String(value[key] ?? fallback)} onChange={e => onChange(key, key === 'community_level' ? Number(e.target.value) : e.target.value)}>{values.map(([id, text]) => <option key={id} value={id}>{text}</option>)}</select></label>;
  const csv = (key: string, label: string, placeholder: string) => <CommaList label={label} value={value[key]} onChange={v => onChange(key, v)} disabled={disabled} placeholder={placeholder} uppercase/>;
  const bool = (key: string, label: string) => <label className="studio-checkbox"><input aria-label={label} disabled={disabled} type="checkbox" checked={value[key] === true} onChange={e => onChange(key, e.target.checked)}/>{label}</label>;
  const pathSelect = (key: string, label: string) => <label>{label}<select aria-label={label} disabled={disabled} value={String(value[key] ?? '')} onChange={e => onChange(key, e.target.value || null)}><option value="">Dai nodi di ingresso</option>{Boolean(value[key]) && !choices.some(n => n.id === value[key]) && <option value={String(value[key])}>{String(value[key]).slice(0, 12)}</option>}{choices.map(node => <option key={node.id} value={node.id}>{node.label} · {node.entity_type || node.kind}</option>)}</select></label>;
  return <div className={`knowledge-query-fields ${compact ? 'compact' : ''}`}>
    <label>Versione grafo di conoscenza<select aria-label="Versione grafo di conoscenza" disabled={disabled} value={String(value.knowledge_graph_id ?? '')} onChange={e => { onChange('knowledge_graph_id', e.target.value || null); onChange('path_source', null); onChange('path_target', null); onChange('community_level', 0); }}><option value="">Versione attiva{activeId ? ` · ${activeId.slice(0, 8)}` : ' · non presente'}</option>{versions.map(v => <option key={v.id} value={v.id}>{knowledgeMethodLabel(v.method)} · {v.nodes} nodi · {v.id.slice(0, 8)}</option>)}</select></label>
    <div className="knowledge-field-group"><strong>Strategia di ricerca</strong>
      {select('search_mode', 'Ricerca GraphRAG', 'local', [['local', 'Locale · nodi e vicini'], ['community', 'Globale · comunità'], ['hybrid', 'Locale + comunità'], ['paths', 'Percorsi tra due nodi']])}
      {select('seed_mode', 'Ricerca dei nodi di ingresso', 'lexical', [['lexical', 'Lessicale'], ['dense', 'Semantica densa'], ['hybrid', 'Lessicale + densa · RRF']])}
      {n('seed_k', 'Nodi di ingresso', 4, 1, 20)}{n('top_k', 'Top-k GraphRAG', 10, 1, 100)}
      <small>Le modalità densa/ibrida richiedono gli embedding di nodi e comunità, preparati nella scheda GraphRAG.</small>
    </div>
    <div className="knowledge-field-group"><strong>Traversata</strong>
      {select('traversal', 'Algoritmo di traversata', 'bfs', [['bfs', 'BFS · ampiezza'], ['dfs', 'DFS · profondità'], ['weighted', 'Espansione pesata'], ['pagerank', 'Personalized PageRank']])}
      {select('direction', 'Direzione degli archi', 'both', [['both', 'Entrambe'], ['out', 'Uscenti'], ['in', 'Entranti']])}
      {n('max_hops', 'Massimo hop', 2, 0, 6)}{n('max_visited_nodes', 'Budget nodi visitati', 80, 2, 500)}
      {n('max_visited_edges', 'Budget archi esaminati', 300, 1, 3000)}{n('max_neighbors', 'Vicini massimi per nodo', 12, 1, 100)}
    </div>
    {value.search_mode === 'paths' && <div className="knowledge-field-group"><strong>Percorsi</strong><label>Cerca estremi<input aria-label="Cerca estremi" disabled={disabled} value={lookup} placeholder="Nome entità o sezione…" onChange={e => setLookup(e.target.value)}/></label>{pathSelect('path_source', 'Origine percorso')}{pathSelect('path_target', 'Destinazione percorso')}{select('path_metric', 'Costo del percorso', 'hops', [['hops', 'Numero di hop'], ['inverse_weight', 'Inverso di peso × confidenza']])}{n('max_paths', 'Percorsi massimi', 3, 1, 10)}{n('path_search_budget', 'Budget stati dei percorsi', 1500, 50, 10000, 50)}<small>Con entrambi gli estremi espliciti si usano quei nodi. Selezioni e ricerca restano entro direzione, hop e limiti impostati.</small></div>}
    {['community', 'hybrid'].includes(String(value.search_mode)) && <div className="knowledge-field-group"><strong>Comunità</strong>{select('community_level', 'Livello comunità', '0', (summary?.levels ?? [0]).map(level => [String(level), `${level} · ${level === 0 ? 'gruppi fini' : 'più aggregati'}`]))}{n('community_k', 'Comunità recuperate', 3, 1, 20)}{n('community_query_weight', 'Peso query rispetto a copertura', .5, 0, 1, .05)}{bool('community_only', 'Resta nelle comunità selezionate')}<small>I riassunti guidano la scelta dei gruppi. La risposta usa i passaggi originali, senza trattare le sintesi come fonti autonome.</small></div>}
    <details className="knowledge-advanced"><summary>Filtri e pesi avanzati</summary><div className="knowledge-field-group">
      {select('edge_weighting', 'Peso degli archi', 'weight', [['weight', 'Peso e confidenza'], ['confidence', 'Solo confidenza'], ['uniform', 'Uniforme']])}
      {n('min_edge_weight', 'Peso minimo arco', 0, 0, 10000, .1)}{n('min_confidence', 'Confidenza minima relazione', 0, 0, 1, .05)}
      {n('hop_decay', 'Attenuazione per hop', .75, .05, 1, .05)}{n('hub_penalty', 'Penalità nodi hub', .3, 0, 2, .1)}
      {csv('relation_types', 'Tipi di relazione ammessi', summary?.relation_types.join(', ') ?? 'Vuoto: tutti')}
      <label>Tipi nodo di ingresso<select aria-label="Tipi nodo di ingresso" multiple disabled={disabled} value={(value.seed_kinds ?? []) as string[]} onChange={e => onChange('seed_kinds', Array.from(e.target.selectedOptions).map(o => o.value))}><option value="entity">Entità</option><option value="section">Sezioni</option><option value="chunk">Chunk</option><option value="document">Documenti</option></select></label>
      {csv('seed_entity_types', 'Tipi di entità per i seed', summary?.entity_types.join(', ') ?? 'Vuoto: tutti')}
      <label>Tipi nodo attraversabili<select aria-label="Tipi nodo attraversabili" multiple disabled={disabled} value={(value.allowed_kinds ?? []) as string[]} onChange={e => onChange('allowed_kinds', Array.from(e.target.selectedOptions).map(o => o.value))}><option value="entity">Entità</option><option value="section">Sezioni</option><option value="chunk">Chunk</option><option value="document">Documenti</option></select></label>
      <small>Liste vuote: tutti i tipi. La confidenza è dichiarata dall’estrattore e non è una probabilità calibrata. Le co-occorrenze indicano soltanto presenza nello stesso testo.</small>
      {value.traversal === 'pagerank' && <>{n('pagerank_alpha', 'Damping PageRank', .85, .01, .99, .01)}{n('pagerank_iterations', 'Iterazioni PageRank', 100, 10, 300)}{n('pagerank_tolerance', 'Tolleranza PageRank', .000001, .000000001, .01, .000000001)}</>}
      {n('candidate_k', 'Candidati GraphRAG', 20, 1, 200)}{n('max_chunks_per_node', 'Chunk massimi per nodo o gruppo', 2, 1, 20)}{n('chunk_text_weight', 'Peso rilevanza testuale dei chunk', .3, 0, 1, .05)}
      {n('min_score', 'Score minimo GraphRAG', 0, -1, 100, .01, true)}{n('max_per_document', 'Chunk per documento GraphRAG', 1, 1, 100, 1, true)}
      <label>Documento delle evidenze<select aria-label="Documento delle evidenze" disabled={disabled} value={((value.filters ?? {}) as Record<string, string>).name ?? ''} onChange={e => { const filters = { ...((value.filters ?? {}) as Record<string, string>) }; if (e.target.value) filters.name = e.target.value; else delete filters.name; onChange('filters', filters); }}><option value="">Tutti nel perimetro</option>{documentNames.map(name => <option key={name} value={name}>{name.replace(/^documents\//, '')}</option>)}</select></label>
      <label>Sezione delle evidenze<input aria-label="Sezione delle evidenze" disabled={disabled} value={String(value.section_contains ?? '')} maxLength={200} placeholder="Nessun filtro" onChange={e => onChange('section_contains', e.target.value || null)}/></label>
      {select('chunk_mode', 'Combina con ricerca sui chunk', 'none', [['none', 'Solo grafo'], ['bm25', 'Grafo + BM25'], ['dense', 'Grafo + densa'], ['hybrid', 'Grafo + ibrida']])}
      {Boolean(value.chunk_mode) && value.chunk_mode !== 'none' && <>{select('chunk_scope', 'Perimetro ricerca chunk', 'graph', [['graph', 'Solo fonti del grafo'], ['index', 'Intero indice testuale']])}{n('graph_weight', 'Peso grafo nella fusione', .7, .05, .95, .05)}</>}
      {n('rrf_k', 'Costante RRF GraphRAG', 60, 1, 1000)}
    </div></details>
  </div>;
}
