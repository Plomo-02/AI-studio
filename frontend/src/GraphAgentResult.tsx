import { BrainCircuit } from 'lucide-react';
import type { AgentDecision } from './knowledgeTypes';
import { useUIPreferences } from './uiPreferences';

export function GraphAgentResult({ decision }: { decision: AgentDecision | null | undefined }) {
  const { tr } = useUIPreferences();
  const labels: Record<string, string> = {
    local: tr('Locale', 'Local'),
    community: tr('Comunità', 'Community'),
    hybrid: tr('Ibrida', 'Hybrid'),
    paths: tr('Percorsi', 'Paths'),
    lexical: tr('Lessicale', 'Lexical'),
    dense: tr('Densa', 'Dense'),
    bfs: 'BFS',
    dfs: 'DFS',
    weighted: tr('Pesata', 'Weighted'),
    pagerank: 'PageRank',
    none: tr('Solo grafo', 'Graph only'),
    bm25: 'BM25',
  };
  if (!decision) return null;
  const config = decision.configuration;
  return <div className={`agent-result ${decision.status === 'failed' || decision.status === 'manual_fallback' ? 'agent-warning' : ''}`}>
    <div className="agent-result-title"><BrainCircuit size={18}/><strong>{decision.status === 'selected' ? tr('Scelta di Agent Graph', 'Agent Graph selection') : decision.status === 'manual_fallback' ? tr('Configurazione manuale applicata', 'Manual configuration applied') : decision.status === 'skipped' ? tr('Decisione AI non necessaria', 'AI decision skipped') : tr('Decisione agente non applicata', 'Agent decision not applied')}</strong><span className="tag">{decision.status}</span></div>
    <p>{decision.reason ?? decision.error}</p>{decision.error && decision.reason && <p>{decision.error}</p>}
    {config && <div className="agent-result-settings"><span>{tr('Ricerca', 'Search')} <b>{labels[String(config.search_mode)] ?? String(config.search_mode)}</b></span><span>Seed <b>{labels[String(config.seed_mode)] ?? String(config.seed_mode)}</b></span><span>{tr('Traversata', 'Traversal')} <b>{config.search_mode === 'paths' ? tr('Percorsi', 'Paths') : labels[String(config.traversal)] ?? String(config.traversal)}</b></span><span>Hop <b>{String(config.max_hops)}</b></span><span>Top-k <b>{String(config.top_k)}</b></span><span>Chunk <b>{labels[String(config.chunk_mode)] ?? String(config.chunk_mode)}</b></span></div>}
    <details><summary>{tr('Parametri applicati e struttura esaminata', 'Applied parameters & inspected graph sample')}</summary><p>{tr('Il catalogo è un campione del grafo selezionato. Le modifiche valgono per questa esecuzione.', 'The catalog is a sample of the selected graph. Changes apply to this run only.')}</p><pre>{JSON.stringify({ proposta: decision.proposal, output_modello: decision.raw_output, modifiche: decision.changed_parameters, configurazione_effettiva: config, catalogo: decision.catalog, scelte_disponibili: decision.capabilities, consumi: decision.diagnostics }, null, 2)}</pre></details>
  </div>;
}
