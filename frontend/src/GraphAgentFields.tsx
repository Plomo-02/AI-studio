import type { KnowledgeConfig } from './knowledgeTypes';
import { useUIPreferences } from './uiPreferences';

export function GraphAgentFields({ value, onChange, disabled, model, compact = false }: {
  value: KnowledgeConfig; onChange: (key: string, value: unknown) => void; disabled: boolean; model: string; compact?: boolean;
}) {
  const { tr } = useUIPreferences();
  const n = (key: string, label: string, fallback: number, min: number, max: number, step = 1) => <label>{label}<input type="number" aria-label={label} min={min} max={max} step={step} disabled={disabled} value={Number(value[key] ?? fallback)} onChange={e => onChange(key, Number(e.target.value))}/></label>;
  const choices = (key: string, label: string, options: [string, string][]) => <fieldset className="agent-choices"><legend>{label}</legend>{options.map(([id, text]) => <label className="studio-checkbox" key={id}><input type="checkbox" disabled={disabled} aria-label={`${label}: ${text}`} checked={((value[key] ?? options.map(o => o[0])) as string[]).includes(id)} onChange={e => { const current = (value[key] ?? options.map(o => o[0])) as string[]; onChange(key, e.target.checked ? [...current, id] : current.filter(v => v !== id)); }}/>{text}</label>)}</fieldset>;
  return <div className={`agent-fields ${compact ? 'compact' : ''}`}>
    <label>
      {tr('Prompt / indicazioni per Agent Graph', 'Prompt / instructions for Agent Graph')}
      <textarea
        aria-label={tr('Indicazioni per Agent Graph', 'Instructions for Agent Graph')}
        rows={4}
        disabled={disabled}
        maxLength={6000}
        value={String(value.instructions ?? '')}
        placeholder={tr(
          'Es. privilegia percorsi brevi per domande sulle dipendenze.',
          'e.g. Prefer short traversal paths for dependency questions.',
        )}
        onChange={e => onChange('instructions', e.target.value)}
      />
    </label>
    <p>{tr('Una decisione del Provider AI per domanda, basata su statistiche e un campione del grafo. Il backend applica solo scelte consentite e disponibili; filtri delle fonti e versione restano quelli del nodo GraphRAG.', 'One AI Provider decision per query based on graph statistics and sample topology. The backend enforces allowed choices and GraphRAG node filters.')}</p>
    <div className="knowledge-field-group"><strong>{tr('Politica di scelta', 'Selection policy')}</strong>
      {choices('allowed_search_modes', tr('Ricerche consentite', 'Allowed search modes'), [['local', tr('Locale', 'Local')], ['community', tr('Comunità', 'Community')], ['hybrid', tr('Locale + comunità', 'Local + community')], ['paths', tr('Percorsi', 'Paths')]])}
      {choices('allowed_seed_modes', tr('Seed consentiti', 'Allowed seed modes'), [['lexical', tr('Lessicali', 'Lexical')], ['dense', tr('Densi', 'Dense')], ['hybrid', tr('Ibridi', 'Hybrid')]])}
      {choices('allowed_traversals', tr('Traversate consentite', 'Allowed traversals'), [['bfs', 'BFS'], ['dfs', 'DFS'], ['weighted', tr('Pesata', 'Weighted')], ['pagerank', 'PageRank']])}
      {choices('allowed_chunk_modes', tr('Ricerca chunk consentita', 'Allowed chunk search'), [['none', tr('Solo grafo', 'Graph only')], ['bm25', 'BM25'], ['dense', tr('Densa', 'Dense')], ['hybrid', tr('Ibrida', 'Hybrid')]])}
      <small>{tr('Serve almeno una scelta per gruppo. Densa e ibrida sono escluse automaticamente quando mancano i rispettivi vettori. Con HyDE i seed devono essere densi o ibridi.', 'At least one choice per group is required. Dense and hybrid are excluded automatically when vectors are missing. With HyDE, seeds must be dense or hybrid.')}</small>
    </div>
    <div className="knowledge-field-group"><strong>{tr('Limiti delle decisioni', 'Decision limits')}</strong>
      {n('max_top_k', tr('Top-k massimo agente', 'Agent max top-k'), 20, 1, 100)}{n('max_candidates', tr('Candidati massimi agente', 'Agent max candidates'), 40, 1, 200)}
      {n('max_seed_k', tr('Seed massimi agente', 'Agent max seeds'), 8, 1, 20)}{n('max_hops', tr('Hop massimi agente', 'Agent max hops'), 3, 0, 6)}
      {n('max_visited_nodes', tr('Nodi massimi agente', 'Agent max nodes'), 120, 2, 500)}{n('max_visited_edges', tr('Archi massimi agente', 'Agent max edges'), 500, 1, 3000)}
      {n('max_neighbors', tr('Vicini massimi agente', 'Agent max neighbors'), 20, 1, 100)}{n('max_community_k', tr('Comunità massime agente', 'Agent max communities'), 4, 1, 20)}
      {n('max_paths', tr('Percorsi massimi agente', 'Agent max paths'), 3, 1, 10)}{n('path_search_budget', tr('Stati massimi percorsi agente', 'Agent max path states'), 1500, 50, 10000)}
      <small>{tr('I valori manuali ereditati sono contenuti entro questi limiti nel piano automatico. Se il modello propone valori oltre i limiti, la decisione viene rifiutata.', 'Inherited manual values are clamped within these limits in automatic mode. If the model proposes out-of-range values, the decision is rejected.')}</small>
    </div>
    <details className="knowledge-advanced"><summary>{tr('Modello, catalogo ed errori', 'Model, catalog, and errors')}</summary><div className="knowledge-field-group">
      <label>{tr('Modello Agent Graph', 'Agent Graph model')}<input aria-label={tr('Modello Agent Graph', 'Agent Graph model')} disabled={disabled} value={String(value.model ?? '')} placeholder={model} onChange={e => onChange('model', e.target.value || null)}/></label>
      {n('max_output_tokens', tr('Token output agente', 'Agent output tokens'), 1024, 256, 2048)}
      {n('catalog_nodes', tr('Nodi nel catalogo agente', 'Nodes in agent catalog'), 12, 2, 40)}{n('catalog_edges', tr('Archi nel catalogo agente', 'Edges in agent catalog'), 20, 0, 80)}
      {n('catalog_communities', tr('Comunità nel catalogo agente', 'Communities in agent catalog'), 4, 0, 20)}{n('max_catalog_bytes', tr('Byte massimi catalogo agente', 'Max agent catalog bytes'), 5000, 1500, 20000)}
      <label>{tr('Se la decisione fallisce', 'When decision fails')}<select aria-label={tr('Errore decisione agente', 'Agent decision error')} disabled={disabled} value={String(value.on_error ?? 'stop')} onChange={e => onChange('on_error', e.target.value)}><option value="stop">{tr('Interrompi e mostra l’errore', 'Stop and show error')}</option><option value="manual">{tr('Usa la configurazione manuale e segnala', 'Use manual configuration and warn')}</option></select></label>
      <small>{tr('Il catalogo è un campione: la selezione privilegia corrispondenze testuali e vicini. Aumentarlo può migliorare la descrizione, ma aumenta l’input del modello. Nessun retry automatico e nessuna garanzia che la scelta sia ottimale.', 'The catalog is a sample favoring textual matches and neighbors. Increasing it may improve context but enlarges model input. No automatic retry or optimality guarantee.')}</small>
    </div></details>
  </div>;
}
