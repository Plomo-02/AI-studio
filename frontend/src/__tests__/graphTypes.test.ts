import { describe, expect, it } from 'vitest';
import type { Edge } from '@xyflow/react';
import {
  arranged,
  duplicateNode,
  insertOptional,
  normalizeGraph,
  pipelineOrder,
  removeNode,
  removeOptional,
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
    expect(projected[0].ariaLabel).toContain('Dati trasferiti');

    expect(projected[1].className).toBe('flow-edge-inactive');
    expect(projected[1].style?.opacity).toBe(0.28);
    expect(projected[1].style?.strokeDasharray).toBe('5 5');

    expect(projected[2].className).toBe('flow-edge-excluded');
    expect(projected[2].style?.opacity).toBe(0.28);
    expect(projected[2].ariaLabel).toContain('Fuori percorso');
  });
});
