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

describe('experimentHelpers cache & pruning flags', () => {
  it('defaults ignore_cache=false, exhaustive=false, stage2_top_k=5 and forwards overrides', () => {
    const defaults = buildExperimentRequest({
      name: 'Defaults',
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
    expect(defaults.ignore_cache).toBe(false);
    expect(defaults.exhaustive).toBe(false);
    expect(defaults.stage2_top_k).toBe(5);

    const custom = buildExperimentRequest({
      name: 'Exhaustive fresh',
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
      validateTest: false,
      ignoreCache: true,
      exhaustive: true,
      stage2TopK: 8,
    });
    expect(custom.ignore_cache).toBe(true);
    expect(custom.exhaustive).toBe(true);
    expect(custom.stage2_top_k).toBe(8);
  });
});
