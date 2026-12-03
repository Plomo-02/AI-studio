import type { KnowledgeConfig } from './knowledgeTypes';
import { useUIPreferences } from './uiPreferences';

export function GraphAgentFields({ value, onChange, disabled, model, compact = false }: {
  value: KnowledgeConfig; onChange: (key: string, value: unknown) => void; disabled: boolean; model: string; compact?: boolean;
}) {
  const { tr } = useUIPreferences();
  const n = (key: string, label: string, fallback: number, min: number, max: number, step = 1) => <label>{label}<input type="number" aria-label={label} min={min} max={max} step={step} disabled={disabled} value={Number(value[key] ?? fallback)} onChange={e => onChange(key, Number(e.target.value))}/></label>;
  const choices = (key: string, label: string, options: [string, string][]) => <fieldset className="agent-choices"><legend>{label}</legend>{options.map(([id, text]) => <label className="studio-checkbox" key={id}><input type="checkbox" disabled={disabled} aria-label={`${label}: ${text}`} checked={((value[key] ?? options.map(o => o[0])) as string[]).includes(id)} onChange={e => { const current = (value[key] ?? options.map(o => o[0])) as string[]; onChange(key, e.target.checked ? [...current, id] : current.filter(v => v !== id)); }}/>{text}</label>)}</fieldset>;
  return <div className={`agent-fields ${compact ? 'compact' : ''}`}>
    <p>{tr('Una decisione del Provider AI per domanda, basata su statistiche e un campione del grafo. Il backend applica solo scelte consentite e disponibili; filtri delle fonti e versione restano quelli del nodo GraphRAG.', 'One AI Provider decision per query based on graph statistics and sample topology. The backend enforces allowed choices and GraphRAG node filters.')}</p>
    <div className="knowledge-field-group"><strong>Politica di scelta</strong>
      {choices('allowed_search_modes', 'Ricerche consentite', [['local', 'Locale'], ['community', 'Comunità'], ['hybrid', 'Locale + comunità'], ['paths', 'Percorsi']])}
      {choices('allowed_seed_modes', 'Seed consentiti', [['lexical', 'Lessicali'], ['dense', 'Densi'], ['hybrid', 'Ibridi']])}
      {choices('allowed_traversals', 'Traversate consentite', [['bfs', 'BFS'], ['dfs', 'DFS'], ['weighted', 'Pesata'], ['pagerank', 'PageRank']])}
      {choices('allowed_chunk_modes', 'Ricerca chunk consentita', [['none', 'Solo grafo'], ['bm25', 'BM25'], ['dense', 'Densa'], ['hybrid', 'Ibrida']])}
      <small>Serve almeno una scelta per gruppo. Densa e ibrida sono escluse automaticamente quando mancano i rispettivi vettori. Con HyDE i seed devono essere densi o ibridi.</small>
    </div>
    <div className="knowledge-field-group"><strong>Limiti delle decisioni</strong>
      {n('max_top_k', 'Top-k massimo agente', 20, 1, 100)}{n('max_candidates', 'Candidati massimi agente', 40, 1, 200)}
      {n('max_seed_k', 'Seed massimi agente', 8, 1, 20)}{n('max_hops', 'Hop massimi agente', 3, 0, 6)}
      {n('max_visited_nodes', 'Nodi massimi agente', 120, 2, 500)}{n('max_visited_edges', 'Archi massimi agente', 500, 1, 3000)}
      {n('max_neighbors', 'Vicini massimi agente', 20, 1, 100)}{n('max_community_k', 'Comunità massime agente', 4, 1, 20)}
      {n('max_paths', 'Percorsi massimi agente', 3, 1, 10)}{n('path_search_budget', 'Stati massimi percorsi agente', 1500, 50, 10000)}
      <small>I valori manuali ereditati sono contenuti entro questi limiti nel piano automatico. Se il modello propone valori oltre i limiti, la decisione viene rifiutata.</small>
    </div>
    <details className="knowledge-advanced"><summary>Modello, catalogo ed errori</summary><div className="knowledge-field-group">
      <label>Modello Agent Graph<input aria-label="Modello Agent Graph" disabled={disabled} value={String(value.model ?? '')} placeholder={model} onChange={e => onChange('model', e.target.value || null)}/></label>
      {n('max_output_tokens', 'Token output agente', 1024, 256, 2048)}
      {n('catalog_nodes', 'Nodi nel catalogo agente', 12, 2, 40)}{n('catalog_edges', 'Archi nel catalogo agente', 20, 0, 80)}
      {n('catalog_communities', 'Comunità nel catalogo agente', 4, 0, 20)}{n('max_catalog_bytes', 'Byte massimi catalogo agente', 5000, 1500, 20000)}
      <label>Se la decisione fallisce<select aria-label="Errore decisione agente" disabled={disabled} value={String(value.on_error ?? 'stop')} onChange={e => onChange('on_error', e.target.value)}><option value="stop">Interrompi e mostra l’errore</option><option value="manual">Usa la configurazione manuale e segnala</option></select></label>
      <label>Indicazioni per Agent Graph<textarea aria-label="Indicazioni per Agent Graph" disabled={disabled} maxLength={1500} value={String(value.instructions ?? '')} placeholder="Es. privilegia percorsi brevi per domande sulle dipendenze." onChange={e => onChange('instructions', e.target.value)}/></label>
      <small>Il catalogo è un campione: la selezione privilegia corrispondenze testuali e vicini. Aumentarlo può migliorare la descrizione, ma aumenta l’input del modello. Nessun retry automatico e nessuna garanzia che la scelta sia ottimale.</small>
    </div></details>
  </div>;
}
