import { describe, expect, it } from 'vitest';
import { buildExperimentRequest, passthroughNodesForGraph } from '../experimentHelpers';
import type { Graph } from '../graphTypes';

const GRAPH: Graph = {
  schema_version: 1,
  kind: 'query',
  nodes: [
    { id: 'q', type: 'query', parameters: {} },
    { id: 'hyde', type: 'hyde', parameters: {} },
    { id: 'retrieve', type: 'retrieve', parameters: { top_k: 5 } },
    { id: 'rerank', type: 'rerank', parameters: {} },
  ],
  edges: [],
  layout: {},
};

describe('structural & multi-graph experiment helpers', () => {
  it('detects pass-through nodes cleanly', () => {
    expect(passthroughNodesForGraph(GRAPH).map(n => n.id)).toEqual(['hyde', 'rerank']);
  });

  it('keeps single_graph toggles/axes isolated from multi_graph candidates', () => {
    const single = buildExperimentRequest({
      name: 'Single',
      mode: 'single_graph',
      graph: GRAPH,
      indexId: 'a'.repeat(64),
      datasetId: 'b'.repeat(64),
      axes: [{ node_id: 'retrieve', field: 'top_k', values: [3, 5] }],
      structuralToggles: [{ node_id: 'rerank', values: [true, false] }],
      candidateGraphs: [{ name: 'Should omit', graph: GRAPH }],
      objective: 'evidence_recall_at_5',
      evaluationK: 5,
      maxVariants: 32,
      maxRuns: 300,
      maxCalls: 100,
      maxTokens: 1000000,
      perQueryCalls: 12,
      validateTest: true,
    });
    expect(single.mode).toBe('single_graph');
    expect(single.structural_toggles).toHaveLength(1);
    expect(single.candidate_graphs).toEqual([]);

    const multi = buildExperimentRequest({
      name: 'Multi',
      mode: 'multi_graph',
      graph: GRAPH,
      indexId: 'a'.repeat(64),
      datasetId: 'b'.repeat(64),
      axes: [{ node_id: 'retrieve', field: 'top_k', values: [3, 5] }],
      structuralToggles: [{ node_id: 'rerank', values: [true, false] }],
      candidateGraphs: [
        { id: 'g1', name: 'Baseline', graph: GRAPH },
        { id: 'g2', name: 'Variant', graph: GRAPH },
      ],
      objective: 'evidence_recall_at_5',
      evaluationK: 5,
      maxVariants: 32,
      maxRuns: 300,
      maxCalls: 100,
      maxTokens: 1000000,
      perQueryCalls: 12,
      validateTest: true,
    });
    expect(multi.mode).toBe('multi_graph');
    expect(multi.axes).toEqual([]);
    expect(multi.structural_toggles).toEqual([]);
    expect(multi.candidate_graphs).toHaveLength(2);
  });
});
