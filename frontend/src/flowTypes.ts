import type { GraphEdge } from './graphTypes';

export type FlowState = 'completed' | 'failed' | 'skipped' | 'bypassed' | 'excluded' | 'not_reached';
export type FlowEdge = GraphEdge & { status: 'passed' | 'inactive' | 'excluded' | 'not_reached' | 'not_selected'; source_output_artifact?: string | null; target_input_artifact?: string | null };
export type FlowSummary = { result_node: string; planned_order: string[]; executed_order: string[]; node_states: Record<string, FlowState>; index_refs: Record<string, string>; edges: FlowEdge[] };
