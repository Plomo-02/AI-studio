import { describe, expect, it } from 'vitest';
import { buildExperimentRequest } from '../experimentHelpers';
import type { Graph } from '../graphTypes';

const GRAPH: Graph = {
  schema_version: 1,
  kind: 'query',
  nodes: [
    { id: 'q', type: 'query', parameters: {} },
    { id: 'retrieve', type: 'retrieve', parameters: { top_k: 5 } },
  ],
  edges: [{ source: 'q', source_port: 'query', target: 'retrieve', target_port: 'query' }],
  layout: {},
};

describe('experimentHelpers hard constraints', () => {
  it('forwards optional max_mean_ms, max_cost_usd, and max_error_rate cleanly', () => {
    const empty = buildExperimentRequest({
      name: 'No constraints',
      graph: GRAPH,
      indexId: 'a'.repeat(64),
      datasetId: 'b'.repeat(64),
      axes: [{ node_id: 'retrieve', field: 'top_k', values: [3, 5] }],
      objective: 'evidence_recall_at_5',
      evaluationK: 5,
      maxVariants: 32,
      maxRuns: 300,
      maxCalls: 100,
      maxTokens: 1000000,
      perQueryCalls: 12,
      validateTest: true,
    });
    expect(empty.constraints).toEqual({
      max_mean_ms: null,
      max_cost_usd: null,
      max_error_rate: 0,
    });

    const strict = buildExperimentRequest({
      name: 'Strict constraints',
      graph: GRAPH,
      indexId: 'a'.repeat(64),
      datasetId: 'b'.repeat(64),
      axes: [{ node_id: 'retrieve', field: 'top_k', values: [3, 5] }],
      objective: 'evidence_recall_at_5',
      evaluationK: 5,
      maxVariants: 32,
      maxRuns: 300,
      maxCalls: 100,
      maxTokens: 1000000,
      perQueryCalls: 12,
      validateTest: true,
      constraints: {
        maxMeanMs: 1200,
        maxCostUsd: 0.015,
        maxErrorRate: 0.1,
      },
    });
    expect(strict.constraints).toEqual({
      max_mean_ms: 1200,
      max_cost_usd: 0.015,
      max_error_rate: 0.1,
    });
  });
});
