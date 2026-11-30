import { BrainCircuit } from 'lucide-react';
import type { AgentDecision } from './knowledgeTypes';

const labels: Record<string, string> = { local: 'Locale', community: 'Comunità', hybrid: 'Ibrida', paths: 'Percorsi', lexical: 'Lessicale', dense: 'Densa', bfs: 'BFS', dfs: 'DFS', weighted: 'Pesata', pagerank: 'PageRank', none: 'Solo grafo', bm25: 'BM25' };
export function GraphAgentResult({ decision }: { decision: AgentDecision | null | undefined }) {
  if (!decision) return null;
  const config = decision.configuration;
  return <div className={`agent-result ${decision.status === 'failed' || decision.status === 'manual_fallback' ? 'agent-warning' : ''}`}>
    <div className="agent-result-title"><BrainCircuit size={18}/><strong>{decision.status === 'selected' ? 'Scelta di Agent Graph' : decision.status === 'manual_fallback' ? 'Configurazione manuale applicata' : decision.status === 'skipped' ? 'Decisione AI non necessaria' : 'Decisione agente non applicata'}</strong><span className="tag">{decision.status}</span></div>
    <p>{decision.reason ?? decision.error}</p>{decision.error && decision.reason && <p>{decision.error}</p>}
    {config && <div className="agent-result-settings"><span>Ricerca <b>{labels[String(config.search_mode)] ?? String(config.search_mode)}</b></span><span>Seed <b>{labels[String(config.seed_mode)] ?? String(config.seed_mode)}</b></span><span>Traversata <b>{config.search_mode === 'paths' ? 'Percorsi' : labels[String(config.traversal)] ?? String(config.traversal)}</b></span><span>Hop <b>{String(config.max_hops)}</b></span><span>Top-k <b>{String(config.top_k)}</b></span><span>Chunk <b>{labels[String(config.chunk_mode)] ?? String(config.chunk_mode)}</b></span></div>}
    <details><summary>Parametri applicati e struttura esaminata</summary><p>Il catalogo è un campione del grafo selezionato. Le modifiche valgono per questa esecuzione.</p><pre>{JSON.stringify({ proposta: decision.proposal, output_modello: decision.raw_output, modifiche: decision.changed_parameters, configurazione_effettiva: config, catalogo: decision.catalog, scelte_disponibili: decision.capabilities, consumi: decision.diagnostics }, null, 2)}</pre></details>
  </div>;
}
