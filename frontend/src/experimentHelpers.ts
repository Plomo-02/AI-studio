import {
  filterModelsByCapability,
  filterProfilesByCapability,
  type AIProviderProfile,
  type DiscoveredModel,
} from './providerCapabilities';
import type { Graph } from './graphTypes';

export const JUDGED_OBJECTIVES = new Set([
  'faithfulness',
  'answer_relevance',
  'answer_correctness',
]);

export const PASSTHROUGH_NODE_TYPES = new Set([
  'hyde',
  'multi_query',
  'rerank',
  'mmr',
  'rewrite',
]);

export function passthroughNodesForGraph(graph: Graph) {
  return graph.nodes.filter(n => PASSTHROUGH_NODE_TYPES.has(n.type));
}

export type ExperimentMode = 'smart_search' | 'single_graph' | 'multi_graph';

export type StructuralToggleInput = {
  node_id: string;
  values: boolean[];
};

export type SavedGraphCandidateInput = {
  id?: string | null;
  name: string;
  graph: Graph;
};

export type ApplyVariantResponse = {
  variant_id: string;
  label: string;
  mode: ExperimentMode;
  drifted: boolean;
  graph: Graph;
};

export function isJudgedObjective(objective: string): boolean {
  return JUDGED_OBJECTIVES.has(objective);
}

/** Return only provider profiles supporting chat completions for LLM-as-a-Judge. */
export function chatCapableProviders(profiles: readonly AIProviderProfile[]): AIProviderProfile[] {
  return filterProfilesByCapability(profiles, 'chat');
}

/** Return discovered chat-capable models for the selected judge provider or workspace generation default. */
export function chatModelsForProvider(
  profiles: readonly AIProviderProfile[],
  judgeProviderId?: string | null,
  roleDefaultProviderId?: string | null,
): DiscoveredModel[] {
  const targetId = judgeProviderId || roleDefaultProviderId || 'openrouter';
  const profile = profiles.find(p => p.id === targetId);
  if (!profile) return [];
  return filterModelsByCapability(profile.models_cache ?? [], 'chat');
}

export type ExperimentAxisInput = {
  node_id: string;
  field: string;
  values: unknown[];
};

export type ConstraintsInput = {
  maxMeanMs?: number | null;
  maxCostUsd?: number | null;
  maxErrorRate?: number;
};

export type AutoTunePreset = 'fast' | 'balanced' | 'thorough';

export type SuggestedAxis = {
  node_id: string;
  field: string;
  label: string;
  values: unknown[];
  options: unknown[];
};

export type SuggestedToggle = {
  node_id: string;
  node_type: string;
  values: boolean[];
};

export type AutoTuneSuggestion = {
  preset: AutoTunePreset;
  is_pure_bm25: boolean;
  dense_ready: boolean;
  compatible_indexes: { id: string; label: string; chunks: number; strategy: string; max_tokens: number }[];
  axes: SuggestedAxis[];
  structural_toggles: SuggestedToggle[];
  limits: {
    max_variants: number;
    stage2_top_k: number;
    exhaustive: boolean;
    validate_test: boolean;
  };
  estimated_variants: number;
};

export function toggleAxisChipValue(
  axes: ExperimentAxisInput[],
  nodeId: string,
  field: string,
  value: unknown,
): ExperimentAxisInput[] {
  return axes.map(axis => {
    if (axis.node_id !== nodeId || axis.field !== field) return axis;
    const exists = axis.values.some(item => JSON.stringify(item) === JSON.stringify(value));
    if (exists) {
      if (axis.values.length <= 1) return axis;
      return {
        ...axis,
        values: axis.values.filter(item => JSON.stringify(item) !== JSON.stringify(value)),
      };
    }
    if (axis.values.length >= 8) return axis;
    return { ...axis, values: [...axis.values, value] };
  });
}

export function suggestionToAxes(suggestion: AutoTuneSuggestion): ExperimentAxisInput[] {
  return suggestion.axes.map(axis => ({
    node_id: axis.node_id,
    field: axis.field,
    values: [...axis.values],
  }));
}

export function estimateVariantCount(
  axes: ExperimentAxisInput[],
  structuralToggles: StructuralToggleInput[],
): number {
  if (!axes.length && !structuralToggles.length) return 1;
  const toggleCombos: boolean[][] = structuralToggles.length
    ? structuralToggles.reduce<boolean[][]>(
        (acc, toggle) => {
          const vals = Array.from(new Set(toggle.values));
          const next: boolean[][] = [];
          for (const prefix of acc) {
            for (const val of vals) next.push([...prefix, val]);
          }
          return next;
        },
        [[]],
      )
    : [[]];
  let total = 0;
  for (const combo of toggleCombos) {
    const offNodes = new Set<string>();
    structuralToggles.forEach((toggle, idx) => {
      if (!combo[idx]) offNodes.add(toggle.node_id);
    });
    const activeAxes = axes.filter(a => !offNodes.has(a.node_id));
    total += activeAxes.length
      ? activeAxes.reduce((prod, axis) => prod * Math.max(1, axis.values.length), 1)
      : 1;
  }
  return total + 1;
}

/** Estimate remaining wall-clock duration for uncached sequential trials. */
export function estimateDurationLabel(
  maxRuns: number,
  estimatedCacheHits: number,
  isJudged: boolean,
  locale: 'it' | 'en' = 'it',
): string {
  const uncached = Math.max(0, maxRuns - Math.max(0, estimatedCacheHits));
  if (uncached === 0) {
    return locale === 'en' ? '< 1s (cached)' : '< 1s (in cache)';
  }
  const seconds = Math.max(1, Math.round(uncached * (isJudged ? 3.5 : 0.4)));
  if (seconds < 60) {
    return `~${seconds}s`;
  }
  const minutes = Math.max(1, Math.round(seconds / 60));
  return `~${minutes} min`;
}

/** Decide whether applying an experiment variant can proceed immediately or requires drift confirmation. */
export function resolveApplyOutcome(
  response: ApplyVariantResponse,
): { kind: 'apply'; graph: Graph } | { kind: 'confirm_drift'; pending: ApplyVariantResponse } {
  if (response.drifted) {
    return { kind: 'confirm_drift', pending: response };
  }
  return { kind: 'apply', graph: response.graph };
}

export type NoWinnerReportInput = {
  status: string;
  best?: unknown | null;
  no_winner_reason?: string | null;
  constraint_summary?: {
    active?: boolean;
    evaluated?: number;
    passed?: number;
    excluded_by?: Record<string, number>;
  } | null;
};

/** Format a clear banner when a completed experiment yields best = null (e.g. constraints excluded all variants). */
export function describeNoWinnerBanner(
  report: NoWinnerReportInput,
  locale: 'it' | 'en' = 'it',
): { title: string; body: string } | null {
  if (report.status !== 'completed' || report.best || !report.no_winner_reason) {
    return null;
  }
  const excluded = report.constraint_summary?.excluded_by ?? {};
  const parts = Object.entries(excluded)
    .filter(([, count]) => count > 0)
    .map(([key, count]) => `${key}: ${count}`);
  const summarySuffix = parts.length
    ? locale === 'en'
      ? ` (Excluded by: ${parts.join(', ')})`
      : ` (Escluse per: ${parts.join(', ')})`
    : '';
  return {
    title: locale === 'en' ? 'No automatic winner' : 'Nessun vincitore automatico',
    body: `${report.no_winner_reason}${summarySuffix}`,
  };
}

export type ExperimentRequestInput = {
  name: string;
  mode?: ExperimentMode;
  smartBudget?: AutoTunePreset;
  graph: Graph;
  indexId: string;
  datasetId: string;
  axes: ExperimentAxisInput[];
  structuralToggles?: StructuralToggleInput[];
  candidateGraphs?: SavedGraphCandidateInput[];
  objective: string;
  evaluationK: number;
  maxVariants: number;
  maxRuns: number;
  maxCalls: number;
  maxTokens: number;
  perQueryCalls: number;
  validateTest: boolean;
  judgeProviderId?: string | null;
  judgeModel?: string | null;
  ignoreCache?: boolean;
  exhaustive?: boolean;
  stage2TopK?: number;
  constraints?: ConstraintsInput;
};

/** Build the payload sent to POST /api/experiments/plan and POST /api/experiments. */
export function buildExperimentRequest(input: ExperimentRequestInput) {
  const mode = input.mode ?? 'single_graph';
  const judged = isJudgedObjective(input.objective);
  const providerId = judged ? input.judgeProviderId?.trim() || null : null;
  const model = judged ? input.judgeModel?.trim() || null : null;
  return {
    name: input.name,
    mode,
    ...(mode === 'smart_search' ? { smart_budget: input.smartBudget ?? 'balanced' } : {}),
    graph: input.graph,
    index_id: input.indexId,
    dataset_id: input.datasetId,
    axes: mode === 'single_graph' ? input.axes : [],
    structural_toggles: mode === 'single_graph' ? (input.structuralToggles ?? []) : [],
    candidate_graphs: mode === 'multi_graph' ? (input.candidateGraphs ?? []) : [],
    objective: input.objective,
    evaluation_k: input.evaluationK,
    max_variants: input.maxVariants,
    max_runs: input.maxRuns,
    max_api_calls: input.maxCalls,
    max_estimated_tokens: input.maxTokens,
    per_query_calls: input.perQueryCalls,
    validate_test: input.validateTest,
    judge_provider_id: providerId,
    judge_model: model,
    ignore_cache: input.ignoreCache ?? false,
    exhaustive: input.exhaustive ?? false,
    stage2_top_k: input.stage2TopK ?? 5,
    constraints: {
      max_mean_ms:
        input.constraints?.maxMeanMs != null && input.constraints.maxMeanMs > 0
          ? input.constraints.maxMeanMs
          : null,
      max_cost_usd:
        input.constraints?.maxCostUsd != null && input.constraints.maxCostUsd >= 0
          ? input.constraints.maxCostUsd
          : null,
      max_error_rate: input.constraints?.maxErrorRate ?? 0,
    },
  };
}
