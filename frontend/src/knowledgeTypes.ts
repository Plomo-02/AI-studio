export type KnowledgeConfig = Record<string, unknown>;
export type KnowledgeEvidence = { chunk_id: string; quote: string; source: { document_id: string; start: number; end: number } };
export type KnowledgeNode = { id: string; label: string; kind: string; entity_type: string; description: string; aliases: string[]; mentions: number; chunk_ids: string[]; evidence: KnowledgeEvidence[]; community_id: string | null };
export type KnowledgeEdge = { id: string; source: string; target: string; kind: string; directed: boolean; weight: number; confidence: number; evidence: KnowledgeEvidence[]; chunk_ids: string[] };
export type KnowledgeCommunity = { id: string; level: number; label: string; node_ids: string[]; chunk_ids: string[]; summary: string; summary_kind: string; parent_id: string | null };
export type KnowledgeSummary = { id: string; index_id: string; method: string; nodes: number; edges: number; communities: number; chunks: number; documents: number; levels: number[]; entity_nodes: number; relation_types: string[]; entity_types: string[]; config: KnowledgeConfig; vector_ready: boolean };
export type KnowledgeVersion = { id: string; method: string; nodes: number; edges: number; chunks: number; created_at: string; config: KnowledgeConfig };
export type KnowledgeView = { summary: KnowledgeSummary; nodes: KnowledgeNode[]; edges: KnowledgeEdge[]; communities: KnowledgeCommunity[]; display_truncated: boolean; positions: Record<string, { x: number; y: number }> };
export type KnowledgeTrace = { algorithm?: string; visited_node_ids: string[]; visited_edge_ids: string[]; paths: string[][]; seeds: { id: string; label: string; score: number }[]; communities?: { id: string; label: string; level: number }[]; depths?: Record<string, number>; truncated?: boolean; pagerank?: { iterations: number; converged: boolean; delta: number } | null; examined_states?: number; note?: string };
export type KnowledgePlan = { within_budget: boolean; selected_chunks: number; available_chunks: number; documents: number; partial_scope: boolean; cached_extractions: number; missing_extractions: number; max_summary_calls: number; max_api_calls_estimate: number; token_upper_bound_estimate: number; model: string | null; note: string };
export type KnowledgeJob = { job_id: string; status: string; phase: string; processed_chunks: number; cached_extractions?: number; rejected_rows?: number; error?: string; knowledge_graph_id?: string; plan: KnowledgePlan; ledger: { requests_attempted: number; cost_reported_usd: number | null }; request?: { index_id: string }; nodes?: number; edges?: number; communities?: number };
export type AgentDecision = { proposal?: unknown; raw_output?: string; status: string; reason?: string; error?: string; knowledge_graph_id: string; configuration?: KnowledgeConfig; changed_parameters?: Record<string, { before: unknown; after: unknown }>; catalog?: KnowledgeConfig; capabilities?: KnowledgeConfig; diagnostics?: KnowledgeConfig };
export type KnowledgeCatalog = { agent_defaults: KnowledgeConfig; build_defaults: KnowledgeConfig; query_defaults: KnowledgeConfig; methods: { id: string; label: string; description: string; paid: boolean }[] };
export type KnowledgeVectorPlan = { ready: boolean; calls: number; items: number; cached_texts: number; unique_texts: number; within_budget: boolean; token_upper_bound_estimate: number; cost_upper_bound_estimate_usd: number };
export async function knowledgeApi<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try { response = await fetch(path, body === undefined ? undefined : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); }
  catch { throw new Error('Server locale non raggiungibile. Avvia scripts\\start-ui.cmd e ricalcola il piano.'); }
  const data = await response.json().catch(() => null);
  if (!data) throw new Error(`Risposta del server non valida (${response.status}). Ricalcola il piano.`);
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : Array.isArray(data.detail) ? data.detail.map((e: { loc: string[]; msg: string }) => `${e.loc.slice(1).join('.')}: ${e.msg}`).join(' · ') : 'Controlla i parametri GraphRAG.');
  return data;
}
export const knowledgeMethodLabel = (method: string) => ({ structure: 'Struttura', cooccurrence: 'Co-occorrenze', llm_open: 'LLM libero', llm_schema: 'LLM con schema' }[method] ?? method);
