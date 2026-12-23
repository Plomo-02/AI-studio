import type { FlowSummary } from './flowTypes';
import type { ChunkConfig } from "./ChunkingPanel";
import type { Graph } from "./graphTypes";
import type { AgentDecision, KnowledgeTrace } from "./knowledgeTypes";
export type Source = { document_id: string; start: number; end: number };
export type Citation = { metadata?: Record<string, string>; label: string; chunk_id: string; name: string; source: Source; section: string | null; page: number | null };
export type SearchMode = "bm25" | "dense" | "hybrid";

export type Hit = { components?: Record<string, number | null>; score: number; chunk: { id: string; text: string; token_count: number; metadata: Record<string, string>; source: Source; context_source?: Source | null; context_kind?: string | null; section: string | null; page: number | null } };
export type Quality = { available: boolean; evidence_recall_at_5: number | null; complete_evidence: boolean | null; precision_at_k: number | null; mrr_at_k: number | null; ndcg_at_k: number | null; k?: number };
export type Metrics = { total_ms: number | null; retrieval_ms: number | null; context_ms: number | null; generation_ms: number | null; retrieved_chunks: number; retrieved_documents: number; context_chunks: number; context_tokens_e5: number; context_evidence_recall?: number | null; prompt_tokens: number | null; completion_tokens: number | null; total_tokens: number | null; reasoning_tokens: number | null; cost_usd: number | null; query_cost_usd?: number | null; cost_partial?: boolean; has_unknown_cost?: boolean; cost_source?: string | null; cost_note?: string | null; retrieval_enhancement_cost_usd?: number | null; api_requests_attempted?: number; api_total_tokens?: number | null; embedding_cost_usd?: number | null; embedding_tokens?: number | null; embedding_cache_hit?: boolean; embedding_ms?: number | null; citation_count: number; citation_validity: number | null; abstained: boolean | null; quality: Quality };
export type Grade = { score: number | null; explanation: string };
export type Judgment = { status: string; grades: { faithfulness: Grade; answer_relevance: Grade; answer_correctness: Grade } | null; error?: string; model: string; duration_ms: number; cost?: number | null; reference_available: boolean };
export type NodeRevisionRef = { node_path: string[]; node_id: string; node_type: string; definition_id: string; revision_id: string; name: string; config_hash: string };
export type NodeRevisionSnapshot = NodeRevisionRef & { dependencies?: NodeRevisionRef[] };
export type WorkspaceDependency = {
  node_path: string[];
  resource_id: string;
  name: string;
  config_hash: string;
} & (
  | { kind: 'http_endpoint'; endpoint?: { id: string; name: string; url: string; input_schema: Record<string, unknown>; timeout_seconds: number } }
  | { kind: 'skill' }
);
export type Run = { execution_id?: string | null; flow?: FlowSummary; source_index_ids?: string[]; generation_enabled?: boolean; conversation_id?: string | null; conversation_revision?: number | null; conversation_save_error?: string; rewrite?: import("./memoryTypes").RewriteResult | null; memory?: import("./memoryTypes").MemorySnapshot | null; agent_decision?: AgentDecision | null; graph?: Graph; graph_hash?: string; effective_graph_hash?: string; node_revisions?: NodeRevisionSnapshot[]; workspace_dependencies?: WorkspaceDependency[]; pipeline?: Pipeline; index_id: string | null; chunk_config: ChunkConfig | null; context_expansions?: { chunk_id: string; fallback_to_child: boolean }[]; retrieval?: { mode: SearchMode | "graph"; knowledge_graph_id?: string; graph?: KnowledgeTrace; graph_searches?: KnowledgeTrace[]; score_type: string; vector_index_id?: string; embedding_config?: { model: string }; embedding?: { cache_hit?: boolean } }; run_id: string; question: string; status: string; answer: { text: string; abstained: boolean; citations: Citation[] } | null; error: string | null; retrieved: Hit[]; context_citations: Citation[]; metrics: Metrics; benchmark: { expected_answer: string; answerable: boolean } | null; trace: { sequence: number; node_id?: string; node_path?: string[]; configuration_node_path?: string[]; node_revision?: NodeRevisionRef; diagnostics?: Record<string, unknown>; node_type: string; status: string; duration_ms: number; error?: string }[]; model: string | null; upstream_provider: string | null; judgment: Judgment | null };
export type Status = { gateway?: string; semantic: { ready: boolean; model: string; provider?: string; provider_id?: string | null; provider_kind?: string; provider_name?: string; embedding_configured?: boolean; dimensions: number | null; late_chunking_mode?: 'off' | 'http' | 'local'; late_chunking_supported?: boolean; local_ml_available?: boolean; total_chunks: number; cached_chunks: number; calls: number; max_index_calls?: number; max_index_token_estimate?: number; cost_upper_bound_estimate_usd: number | null; within_budget: boolean; error?: string } | null; model: string; llm_configured: boolean; vision_configured?: boolean; vision_model?: string; configuration_error: string | null; allow_local_execution?: boolean; index: { id: string; name?: string; documents: number; chunks: number; names: string[]; chunk_tokens: number; overlap: number; chunk_config: ChunkConfig } | null };
export type Example = { id: string; question: string; category: string; language: string };
export type Recent = {
  id: string;
  question: string;
  status: string;
  started_at: string;
  model?: string | null;
  duration_ms?: number | null;
  cost_reported_usd?: number | null;
  cost_partial?: boolean;
  cost_source?: string | null;
  index_id?: string | null;
  graph_hash?: string | null;
  mode?: string | null;
  generation_enabled?: boolean | null;
  node_revisions?: NodeRevisionSnapshot[];
  workspace_dependencies?: WorkspaceDependency[];
};
export type SourceView = { citation: Citation; text: string; name: string; metadata: Record<string, string> };
export type PipelineCall = { node_id: string; kind: string; status: string; requests_attempted: number; duration_ms: number; cost: number | null; cost_source?: string | null; cost_note?: string | null; usage: Record<string, number> | null; response_model?: string };
export type Pipeline = { requests_attempted: number; cost_reported_usd: number | null; cost_partial?: boolean; has_unknown_cost?: boolean; cost_source?: string | null; cost_note?: string | null; calls: PipelineCall[] };
