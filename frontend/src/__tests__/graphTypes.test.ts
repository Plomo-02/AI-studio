import { describe, expect, it } from 'vitest';
import type { Edge } from '@xyflow/react';
import {
  arranged,
  duplicateNode,
  graphSignature,
  incompatibleRevisionEdges,
  insertOptional,
  insertQuestionNode,
  isGraphDirty,
  normalizeGraph,
  PASS_THROUGH_KINDS,
  pipelineOrder,
  removeNode,
  removeNodeWithAutoSplice,
  removeOptional,
  renameNodeId,
  swapPostprocessors,
  uniqueNodeId,
  type Graph,
  type NodeDefinition,
} from '../graphTypes';
import { displayEdges, flowEdgeId } from '../GraphFlow';
import type { GraphPlan } from '../graphTypes';
import type { Run } from '../types';

const node = (id: string, type = id, parameters: Record<string, unknown> = {}) => ({
  id,
  type,
  parameters,
});

const edge = (source: string, source_port: string, target: string, target_port: string) => ({
  source,
  source_port,
  target,
  target_port,
});

const def = (type: string, defaults: Record<string, unknown> = {}): NodeDefinition => ({
  type,
  label: type,
  description: type,
  cost: 'free',
  inputs: {},
  outputs: {},
  defaults,
  optional: true,
});

function baselineGraph(): Graph {
  return {
    schema_version: 1,
    kind: 'query',
    result_node: 'generate',
    layout: {},
    nodes: [
      node('query'),
      node('index', 'index_ref'),
      node('retrieve'),
      node('context'),
      node('generate'),
    ],
    edges: [
      edge('query', 'query', 'retrieve', 'query'),
      edge('index', 'index', 'retrieve', 'index'),
      edge('retrieve', 'evidence', 'context', 'evidence'),
      edge('context', 'context', 'generate', 'context'),
      edge('query', 'query', 'generate', 'query'),
    ],
  };
}

describe('graphTypes pure transformations', () => {
  it('computes topological pipelineOrder and handles disconnected cycles without dropping nodes', () => {
    const order = pipelineOrder(baselineGraph());
    expect(order.indexOf('query')).toBeLessThan(order.indexOf('retrieve'));
    expect(order.indexOf('index')).toBeLessThan(order.indexOf('retrieve'));
    expect(order.indexOf('retrieve')).toBeLessThan(order.indexOf('context'));
    expect(order.indexOf('context')).toBeLessThan(order.indexOf('generate'));

    const cyclic: Graph = {
      schema_version: 1,
      kind: 'query',
      layout: {},
      nodes: [node('a'), node('b')],
      edges: [edge('a', 'out', 'b', 'in'), edge('b', 'out', 'a', 'in')],
    };
    expect(pipelineOrder(cyclic)).toEqual(['a', 'b']);
  });

  it('arranges node coordinates by topological depth and row without mutating input', () => {
    const base = baselineGraph();
    const laidOut = arranged(base);

    expect(base.layout).toEqual({});
    expect(laidOut.layout.query).toEqual({ x: 0, y: 60 });
    expect(laidOut.layout.index).toEqual({ x: 0, y: 400 });
    expect(laidOut.layout.retrieve).toEqual({ x: 340, y: 60 });
    expect(laidOut.layout.context).toEqual({ x: 680, y: 60 });
    expect(laidOut.layout.generate).toEqual({ x: 1020, y: 60 });
  });

  it('generates sequential uniqueNodeId suffixes', () => {
    const base = baselineGraph();
    expect(uniqueNodeId(base, 'rerank')).toBe('rerank');
    expect(uniqueNodeId(base, 'retrieve')).toBe('retrieve_2');
    const withCopy = { ...base, nodes: [...base.nodes, node('retrieve_2', 'retrieve')] };
    expect(uniqueNodeId(withCopy, 'retrieve')).toBe('retrieve_3');
  });

  it('duplicates nodes with cloned parameters, incoming edges, and index_ref pinning', () => {
    const base = arranged(baselineGraph());
    const dupRetrieve = duplicateNode(base, 'retrieve', 'idx-active');

    expect(dupRetrieve.nodes.map(n => n.id)).toContain('retrieve_2');
    expect(dupRetrieve.edges).toContainEqual(edge('query', 'query', 'retrieve_2', 'query'));
    expect(dupRetrieve.edges).toContainEqual(edge('index', 'index', 'retrieve_2', 'index'));
    expect(dupRetrieve.layout.retrieve_2).toEqual({
      x: base.layout.retrieve.x + 70,
      y: base.layout.retrieve.y + 260,
    });

    const dupIndex = duplicateNode(base, 'index', 'idx-active');
    const origIndex = dupIndex.nodes.find(n => n.id === 'index');
    const copyIndex = dupIndex.nodes.find(n => n.id === 'index_ref');
    expect(origIndex?.parameters.index_id).toBe('idx-active');
    expect(copyIndex?.parameters.index_id).toBe('idx-active');
    expect(duplicateNode(base, 'nonexistent', 'idx-active')).toBe(base);
  });

  it('removes a node, cleans up connected edges/layout, and clears result_node if removed', () => {
    const base = arranged(baselineGraph());
    const afterRemove = removeNode(base, 'generate');

    expect(afterRemove.nodes.some(n => n.id === 'generate')).toBe(false);
    expect(afterRemove.edges.some(e => e.source === 'generate' || e.target === 'generate')).toBe(false);
    expect(afterRemove.layout.generate).toBeUndefined();
    expect(afterRemove.result_node).toBeUndefined();
  });

  it('normalizes legacy query edges targeting mmr nodes', () => {
    const withMmr = insertOptional(baselineGraph(), 'mmr', def('mmr'));
    const dirty: Graph = {
      ...withMmr,
      edges: [...withMmr.edges, edge('query', 'query', 'mmr', 'query')],
    };

    expect(normalizeGraph(dirty)).toEqual(withMmr);
  });

  it('inserts and removes optional pass-through nodes while preserving downstream wiring', () => {
    const withRewrite = insertOptional(baselineGraph(), 'rewrite', def('rewrite', { mode: 'auto' }));
    expect(withRewrite.edges).toContainEqual(edge('query', 'query', 'rewrite', 'query'));
    expect(withRewrite.edges).toContainEqual(edge('rewrite', 'query', 'retrieve', 'query'));
    expect(withRewrite.edges).toContainEqual(edge('rewrite', 'query', 'generate', 'query'));

    const withRerank = insertOptional(withRewrite, 'rerank', def('rerank'));
    expect(withRerank.edges).toContainEqual(edge('rewrite', 'query', 'rerank', 'query'));
    expect(withRerank.edges).toContainEqual(edge('rerank', 'evidence', 'context', 'evidence'));

    const withMmr = insertOptional(withRerank, 'mmr', def('mmr'));
    expect(withMmr.edges.some(e => e.target === 'mmr' && e.target_port === 'query')).toBe(false);
    expect(withMmr.edges).toContainEqual(edge('rerank', 'evidence', 'mmr', 'evidence'));
    expect(withMmr.edges).toContainEqual(edge('mmr', 'evidence', 'context', 'evidence'));

    // Removing mmr splices rerank -> context directly
    const afterRemoveMmr = removeOptional(withMmr, 'mmr');
    expect(afterRemoveMmr.nodes.some(n => n.id === 'mmr')).toBe(false);
    expect(afterRemoveMmr.edges).toContainEqual(edge('rerank', 'evidence', 'context', 'evidence'));

    // Removing rewrite splices query -> retrieve and query -> rerank
    const afterRemoveRewrite = removeOptional(afterRemoveMmr, 'rewrite');
    expect(afterRemoveRewrite.nodes.some(n => n.id === 'rewrite')).toBe(false);
    expect(afterRemoveRewrite.edges).toContainEqual(edge('query', 'query', 'retrieve', 'query'));
    expect(afterRemoveRewrite.edges).toContainEqual(edge('query', 'query', 'rerank', 'query'));
  });

  it('swaps consecutive mmr and rerank postprocessors without touching other branches or fanouts', () => {
    const withRerank = insertOptional(baselineGraph(), 'rerank', def('rerank'));
    const withMmr = insertOptional(withRerank, 'mmr', def('mmr'));
    const extraEdges = [
      edge('query', 'query', 'other_retrieve', 'query'),
      edge('index', 'index', 'other_retrieve', 'index'),
      edge('other_retrieve', 'evidence', 'other_context', 'evidence'),
    ];
    const branched: Graph = {
      ...withMmr,
      nodes: [...withMmr.nodes, node('other_retrieve', 'retrieve'), node('other_context', 'context')],
      edges: [...withMmr.edges, ...extraEdges],
    };

    const swapped = swapPostprocessors(branched, 'mmr');
    expect(swapped.edges).toContainEqual(edge('retrieve', 'evidence', 'mmr', 'evidence'));
    expect(swapped.edges).toContainEqual(edge('mmr', 'evidence', 'rerank', 'evidence'));
    expect(swapped.edges).toContainEqual(edge('rerank', 'evidence', 'context', 'evidence'));
    for (const extra of extraEdges) {
      expect(swapped.edges).toContainEqual(extra);
    }

    const fanout: Graph = {
      ...branched,
      edges: [...branched.edges, edge('rerank', 'evidence', 'other_context', 'evidence')],
    };
    expect(swapPostprocessors(fanout, 'rerank')).toBe(fanout);
  });

  it('auto-splices pass-through nodes on removal while preserving layout and port compatibility', () => {
    expect([...PASS_THROUGH_KINDS].sort()).toEqual(['hyde', 'mmr', 'multi_query', 'rerank', 'rewrite']);

    const defs: NodeDefinition[] = [
      { ...def('query'), outputs: { query: 'Query' } },
      { ...def('rewrite'), inputs: { query: 'Query' }, outputs: { query: 'Query' } },
      { ...def('multi_query'), inputs: { query: 'Query' }, outputs: { query: 'Query' } },
      { ...def('hyde'), inputs: { query: 'Query' }, outputs: { query: 'Query' } },
      { ...def('index_ref'), outputs: { index: 'IndexRef' } },
      { ...def('retrieve'), inputs: { query: 'Query', index: 'IndexRef' }, outputs: { evidence: 'Evidence[]' } },
      { ...def('rerank'), inputs: { query: 'Query', evidence: 'Evidence[]' }, outputs: { evidence: 'Evidence[]' } },
      { ...def('mmr'), inputs: { evidence: 'Evidence[]' }, outputs: { evidence: 'Evidence[]' } },
      { ...def('context'), inputs: { evidence: 'Evidence[]' }, outputs: { context: 'Context' } },
      { ...def('generate'), inputs: { query: 'Query', context: 'Context' }, outputs: { answer: 'Answer' } },
    ];

    const base: Graph = {
      schema_version: 1,
      kind: 'query',
      result_node: 'generate',
      layout: {
        query: { x: 10, y: 20 },
        rewrite: { x: 150, y: 20 },
        retrieve: { x: 300, y: 20 },
        rerank: { x: 500, y: 20 },
        mmr: { x: 700, y: 20 },
        context: { x: 900, y: 20 },
        generate: { x: 1100, y: 20 },
      },
      nodes: [
        node('query'),
        node('rewrite'),
        node('retrieve'),
        node('rerank'),
        node('mmr'),
        node('context'),
        node('generate'),
      ],
      edges: [
        edge('query', 'query', 'rewrite', 'query'),
        edge('rewrite', 'query', 'retrieve', 'query'),
        edge('rewrite', 'query', 'rerank', 'query'),
        edge('rewrite', 'query', 'generate', 'query'),
        edge('retrieve', 'evidence', 'rerank', 'evidence'),
        edge('rerank', 'evidence', 'mmr', 'evidence'),
        edge('mmr', 'evidence', 'context', 'evidence'),
        edge('context', 'context', 'generate', 'context'),
      ],
    };

    // Removing rerank splices retrieve.evidence -> mmr.evidence and drops rewrite.query -> rerank.query
    const withoutRerank = removeNodeWithAutoSplice(base, 'rerank', defs);
    expect(withoutRerank.nodes.some(n => n.id === 'rerank')).toBe(false);
    expect(withoutRerank.edges).toContainEqual(edge('retrieve', 'evidence', 'mmr', 'evidence'));
    expect(withoutRerank.edges.some(e => e.source === 'rerank' || e.target === 'rerank')).toBe(false);
    // Preserves custom layout of remaining nodes instead of re-arranging
    expect(withoutRerank.layout.mmr).toEqual({ x: 700, y: 20 });
    expect(withoutRerank.layout.rerank).toBeUndefined();

    // Removing rewrite splices query.query -> retrieve.query and query.query -> generate.query
    const withoutRewrite = removeNodeWithAutoSplice(withoutRerank, 'rewrite', defs);
    expect(withoutRewrite.edges).toContainEqual(edge('query', 'query', 'retrieve', 'query'));
    expect(withoutRewrite.edges).toContainEqual(edge('query', 'query', 'generate', 'query'));

    // Removing non-pass-through node does not auto-splice
    const withoutRetrieve = removeNodeWithAutoSplice(withoutRewrite, 'retrieve', defs);
    expect(withoutRetrieve.nodes.some(n => n.id === 'retrieve')).toBe(false);
    expect(withoutRetrieve.edges.some(e => e.target === 'mmr')).toBe(false);

    // Works without explicit definitions via built-in pass-through ports and avoids duplicate edges
    const withDuplicatePath: Graph = {
      ...base,
      edges: [
        ...base.edges.filter(e => e.target !== 'mmr'),
        edge('rerank', 'evidence', 'mmr', 'evidence'),
        edge('retrieve', 'evidence', 'context', 'evidence'),
      ],
    };
    const splicedNoDefs = removeNodeWithAutoSplice(withDuplicatePath, 'mmr');
    expect(splicedNoDefs.nodes.some(n => n.id === 'mmr')).toBe(false);
    expect(
      splicedNoDefs.edges.filter(e => e.target === 'context' && e.target_port === 'evidence'),
    ).toHaveLength(1);
  });

  it('renames node IDs across nodes, edges, result_node, and layout while rejecting invalid or duplicate IDs', () => {
    const base: Graph = {
      schema_version: 1,
      kind: 'query',
      result_node: 'generate',
      layout: {
        query: { x: 0, y: 0 },
        retrieve: { x: 200, y: 40, reverse: true },
        generate: { x: 500, y: 0 },
      },
      nodes: [node('query'), node('retrieve'), node('generate')],
      edges: [
        edge('query', 'query', 'retrieve', 'query'),
        edge('retrieve', 'evidence', 'generate', 'context'),
      ],
    };

    const renamed = renameNodeId(base, 'retrieve', 'dense_search');
    expect(renamed.nodes.map(n => n.id)).toEqual(['query', 'dense_search', 'generate']);
    expect(renamed.edges).toEqual([
      edge('query', 'query', 'dense_search', 'query'),
      edge('dense_search', 'evidence', 'generate', 'context'),
    ]);
    expect(renamed.layout.dense_search).toEqual({ x: 200, y: 40, reverse: true });
    expect(renamed.layout.retrieve).toBeUndefined();
    expect(base.nodes[1].id).toBe('retrieve');

    const renamedResult = renameNodeId(renamed, 'generate', 'final_answer');
    expect(renamedResult.result_node).toBe('final_answer');

    expect(renameNodeId(base, 'retrieve', 'retrieve')).toBe(base);
    expect(() => renameNodeId(base, 'retrieve', '')).toThrow();
    expect(() => renameNodeId(base, 'retrieve', 'bad id with spaces')).toThrow();
    expect(() => renameNodeId(base, 'retrieve', 'query')).toThrow();
  });

  it('computes canonical graphSignature and detects dirty state accurately', () => {
    const saved: Graph = {
      schema_version: 1,
      kind: 'query',
      result_node: 'generate',
      layout: {
        query: { x: 0, y: 60, reverse: false },
        generate: { x: 340, y: 60 },
      },
      nodes: [
        node('query', 'query', { b: 2, a: 1 }),
        node('generate', 'generate', { max_output_tokens: 512 }),
      ],
      edges: [edge('query', 'query', 'generate', 'query')],
    };

    const reorderedSame: Graph = {
      schema_version: 1,
      kind: 'query',
      result_node: 'generate',
      layout: {
        generate: { x: 340, y: 60 },
        query: { x: 0, y: 60 },
      },
      nodes: [
        node('generate', 'generate', { max_output_tokens: 512 }),
        node('query', 'query', { a: 1, b: 2 }),
      ],
      edges: [edge('query', 'query', 'generate', 'query')],
    };

    expect(graphSignature(reorderedSame)).toBe(graphSignature(saved));
    expect(isGraphDirty(reorderedSame, saved)).toBe(false);

    const paramEdited: Graph = {
      ...reorderedSame,
      nodes: [
        node('generate', 'generate', { max_output_tokens: 1024 }),
        node('query', 'query', { a: 1, b: 2 }),
      ],
    };
    expect(isGraphDirty(paramEdited, saved)).toBe(true);

    const moved: Graph = {
      ...reorderedSame,
      layout: { ...reorderedSame.layout, generate: { x: 420, y: 90 } },
    };
    expect(isGraphDirty(moved, saved)).toBe(true);
    expect(isGraphDirty(reorderedSame, saved, { draftName: 'Nuovo nome', savedName: 'Vecchio' })).toBe(true);
    expect(isGraphDirty(reorderedSame, saved, { draftName: 'Pipeline', savedName: 'Pipeline' })).toBe(false);
  });
});

describe('GraphFlow pure projection helpers', () => {
  it('formats flowEdgeId and projects run/plan states onto ReactFlow edges', () => {
    const id1 = flowEdgeId({ source: 'retrieve', source_port: 'evidence', target: 'context', target_port: 'evidence' });
    const id2 = flowEdgeId({ source: 'router', source_port: 'b', target: 'branch_b', target_port: 'query' });
    const id3 = flowEdgeId({ source: 'unused', source_port: 'out', target: 'context', target_port: 'in' });
    expect(id1).toBe('retrieve.evidence-context.evidence');

    const edges: Edge[] = [
      { id: id1, source: 'retrieve', target: 'context' },
      { id: id2, source: 'router', target: 'branch_b' },
      { id: id3, source: 'unused', target: 'context' },
    ];

    const plan = {
      order: ['retrieve', 'context', 'router', 'branch_b'],
    } as unknown as GraphPlan;

    const run = {
      flow: {
        edges: [
          { source: 'retrieve', source_port: 'evidence', target: 'context', target_port: 'evidence', status: 'passed' },
          { source: 'router', source_port: 'b', target: 'branch_b', target_port: 'query', status: 'inactive' },
        ],
      },
    } as unknown as Run;

    const projected = displayEdges(edges, run, plan);
    expect(projected[0].className).toBe('flow-edge-passed');
    expect(projected[0].style?.strokeWidth).toBe(2.4);
    expect(projected[0].style?.opacity).toBe(1);
    expect(projected[0].ariaLabel).toContain('Data transferred');

    expect(projected[1].className).toBe('flow-edge-inactive');
    expect(projected[1].style?.opacity).toBe(0.28);
    expect(projected[1].style?.strokeDasharray).toBe('5 5');

    expect(projected[2].className).toBe('flow-edge-excluded');
    expect(projected[2].style?.opacity).toBe(0.28);
    expect(projected[2].ariaLabel).toContain('Excluded');
  });

  it('checks incident revision links even when another graph edge is invalid', () => {
    const graph: Graph = {
      schema_version: 1,
      kind: 'query',
      result_node: 'answer',
      layout: {},
      nodes: [
        { id: 'agent', type: 'agent', parameters: { output_fields: [{ name: 'result', type: 'String' }] } },
        node('answer', 'generate'),
        node('unrelated', 'query'),
      ],
      edges: [
        edge('agent', 'result', 'answer', 'data'),
        edge('unrelated', 'missing-output', 'answer', 'missing-input'),
      ],
    };
    const agentDefinition = { ...def('agent'), outputs: { answer: 'Answer' } };
    const definitions = [agentDefinition, { ...def('generate'), inputs: { data: 'Data' } }, def('query')];
    const issues = incompatibleRevisionEdges(
      graph,
      'agent',
      agentDefinition,
      { output_fields: [{ name: 'result', type: 'Query' }] },
      definitions,
    );
    expect(issues).toHaveLength(1);
    expect(issues[0].message).toContain('agent.result → answer.data');
    expect(issues[0].message).toContain('Query → Data');
  });
});

describe('insertQuestionNode', () => {
  const queryDef: NodeDefinition = {
    ...def('query'),
    outputs: { query: 'Query' },
  };
  const generateDef: NodeDefinition = {
    ...def('generate'),
    inputs: { query: 'Query', context: 'Context' },
    outputs: { answer: 'Answer' },
  };
  const rewriteDef: NodeDefinition = {
    ...def('rewrite'),
    inputs: { query: 'Query' },
    outputs: { query: 'Query' },
  };
  const retrieveDef: NodeDefinition = {
    ...def('retrieve'),
    inputs: { query: 'Query', index: 'IndexRef' },
    outputs: { evidence: 'Evidence[]' },
  };
  const defs = [queryDef, generateDef, rewriteDef, retrieveDef];

  it('inserts a query node 320px left of a standalone generate node and wires it', () => {
    const graph: Graph = {
      schema_version: 1,
      kind: 'query',
      result_node: 'generate',
      layout: { generate: { x: 500, y: 200 } },
      nodes: [node('generate')],
      edges: [],
    };

    const res = insertQuestionNode(graph, defs);
    expect(res.created).toBe(true);
    expect(res.nodeId).toBe('query');
    expect(res.connectedTargets).toEqual(['generate']);
    expect(res.graph.nodes.map(n => n.id)).toEqual(['generate', 'query']);
    expect(res.graph.edges).toEqual([edge('query', 'query', 'generate', 'query')]);
    expect(res.graph.layout.query).toEqual({ x: 180, y: 200 });
    expect(graph.nodes).toHaveLength(1);
    expect(graph.edges).toHaveLength(0);
  });

  it('connects only to unconnected query ports and skips already-wired query inputs', () => {
    const graph: Graph = {
      schema_version: 1,
      kind: 'query',
      result_node: 'generate',
      layout: {
        rewrite: { x: 400, y: 120 },
        retrieve: { x: 700, y: 120 },
        generate: { x: 1000, y: 120 },
      },
      nodes: [node('rewrite'), node('retrieve'), node('generate')],
      edges: [edge('rewrite', 'query', 'retrieve', 'query')],
    };

    const res = insertQuestionNode(graph, defs);
    expect(res.created).toBe(true);
    expect(res.connectedTargets).toEqual(['rewrite', 'generate']);
    expect(res.graph.edges).toEqual([
      edge('rewrite', 'query', 'retrieve', 'query'),
      edge('query', 'query', 'rewrite', 'query'),
      edge('query', 'query', 'generate', 'query'),
    ]);
    expect(res.graph.layout.query).toEqual({ x: 80, y: 120 });
  });

  it('reuses an existing disconnected query node without creating a duplicate', () => {
    const graph: Graph = {
      schema_version: 1,
      kind: 'query',
      result_node: 'generate',
      layout: { query: { x: 40, y: 40 }, generate: { x: 420, y: 80 } },
      nodes: [node('query'), node('generate')],
      edges: [],
    };

    const res = insertQuestionNode(graph, defs);
    expect(res.created).toBe(false);
    expect(res.nodeId).toBe('query');
    expect(res.connectedTargets).toEqual(['generate']);
    expect(res.graph.nodes).toHaveLength(2);
    expect(res.graph.edges).toEqual([edge('query', 'query', 'generate', 'query')]);
    expect(res.graph.layout).toBe(graph.layout);
  });

  it('handles an empty graph using fallbackPosition', () => {
    const graph: Graph = {
      schema_version: 1,
      kind: 'query',
      layout: {},
      nodes: [],
      edges: [],
    };

    const res = insertQuestionNode(graph, defs, { x: 240.4, y: 150.6 });
    expect(res.created).toBe(true);
    expect(res.nodeId).toBe('query');
    expect(res.connectedTargets).toEqual([]);
    expect(res.graph.nodes.map(n => n.id)).toEqual(['query']);
    expect(res.graph.edges).toEqual([]);
    expect(res.graph.layout.query).toEqual({ x: 240, y: 151 });
  });

  it('skips standalone python nodes with empty bindings and wires query-bound python nodes', () => {
    const pythonDef: NodeDefinition = {
      ...def('python'),
      inputs: { query: 'Query', data: 'Data', previous: 'Answer' },
      outputs: { data: 'Data' },
    };
    const graph: Graph = {
      schema_version: 1,
      kind: 'query',
      result_node: 'generate',
      layout: {
        py_standalone: { x: 200, y: 80 },
        py_bound: { x: 200, y: 260 },
        generate: { x: 600, y: 160 },
      },
      nodes: [
        node('py_standalone', 'python', { bindings: {} }),
        node('py_bound', 'python', { bindings: { question: { port: 'query', path: 'effective' } } }),
        node('generate'),
      ],
      edges: [],
    };

    const res = insertQuestionNode(graph, [...defs, pythonDef]);
    expect(res.connectedTargets).toEqual(['py_bound', 'generate']);
    expect(res.graph.edges).toEqual([
      edge('query', 'query', 'py_bound', 'query'),
      edge('query', 'query', 'generate', 'query'),
    ]);
  });
});
