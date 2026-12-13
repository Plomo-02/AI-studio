import { describe, expect, it } from 'vitest';
import { diffNodeRevisions, diffWorkspaceDependencies, nodeRevisionKey, redactRunConfig, repeatExitSummary, resolveRunGraphNode } from '../runRevisions';
import type { Graph } from '../graphTypes';
import type { NodeRevisionSnapshot } from '../types';

const snapshot = (revision: string, hash = `hash-${revision}`, path: string[] = []) => ({
  node_path: path,
  node_id: 'agent',
  node_type: 'react_agent',
  definition_id: 'definition',
  revision_id: revision,
  name: 'Research agent',
  config_hash: hash,
  dependencies: [],
}) satisfies NodeRevisionSnapshot;

describe('saved revisions attached to runs', () => {
  it('keys nested instances by path and reports definition or dependency changes', () => {
    expect(nodeRevisionKey(snapshot('v1', 'h1', ['planner', 'iteration-2']))).toBe('planner/iteration-2/agent');
    expect(nodeRevisionKey({ ...snapshot('v1'), node_path: ['planner', 'agent'] })).toBe('planner/agent');
    expect(diffNodeRevisions([snapshot('v1')], [snapshot('v2')])).toEqual([
      { key: 'agent', status: 'changed', runA: snapshot('v1'), runB: snapshot('v2') },
    ]);
    expect(diffNodeRevisions([snapshot('same', 'hash', ['a'])], [snapshot('same', 'hash', ['b'])])).toHaveLength(2);
  });

  it('resolves an inner repeat node without mistaking iteration ids for graph nodes', () => {
    const body: Graph = {
      schema_version: 1,
      kind: 'query',
      nodes: [{ id: 'step', type: 'generate', parameters: { prompt: 'snapshot' } }],
      edges: [],
      layout: {},
    };
    const nested: Graph = {
      schema_version: 1,
      kind: 'query',
      nodes: [{ id: 'repeat', type: 'repeat', parameters: { body_graph: body } }],
      edges: [],
      layout: {},
    };
    const root: Graph = {
      schema_version: 1,
      kind: 'query',
      nodes: [{ id: 'planner', type: 'agent', parameters: { strategy_graph: nested } }],
      edges: [],
      layout: {},
    };
    expect(resolveRunGraphNode(root, ['planner', 'repeat', 'iteration-2', 'step'])?.parameters.prompt).toBe('snapshot');
  });

  it('uses the saved configuration path for a real iteration-shaped owner', () => {
    const graph = (nodes: Graph['nodes']): Graph => ({ schema_version: 1, kind: 'query', nodes, edges: [], layout: {} });
    const child = { id: 'target', type: 'generate', parameters: { prompt: 'snapshot' } };
    const body = graph([{ id: 'iteration-1', type: 'agent', parameters: { strategy_graph: graph([child]) } }]);
    const root = graph([{ id: 'loop', type: 'repeat', parameters: { body_graph: body } }]);
    expect(resolveRunGraphNode(root, ['loop', 'iteration-1', 'iteration-1', 'target'], ['loop', 'iteration-1', 'target']))
      .toEqual(child);
  });

  it('summarizes repeat exit reason and iteration count for run results', () => {
    expect(repeatExitSummary({ exit_reason: 'condition', iterations: 2 }, 'it')).toBe('terminato dalla condizione · 2 iterazioni');
    expect(repeatExitSummary({ exit_reason: 'limit_last_result', iterations: 3 }, 'en')).toBe('last result at iteration limit · 3 iterations');
    expect(repeatExitSummary({ exit_reason: 'unknown', iterations: 1 }, 'en')).toBeNull();
  });

  it('compares effective HTTP dependencies by node path and configuration hash', () => {
    expect(diffWorkspaceDependencies(
      [{ node_path: ['planner', 'api'], kind: 'http_endpoint', resource_id: 'svc', name: 'Search', config_hash: 'old', endpoint: { id: 'svc', name: 'Search', url: 'https://old.test', input_schema: {}, timeout_seconds: 10 } }],
      [{ node_path: ['planner', 'api'], kind: 'http_endpoint', resource_id: 'svc', name: 'Search', config_hash: 'new', endpoint: { id: 'svc', name: 'Search', url: 'https://new.test', input_schema: {}, timeout_seconds: 10 } }],
    )).toEqual([{ key: 'planner/api', nodePath: 'planner/api', status: 'changed', before: 'old', after: 'new', name: 'Search' }]);
  });

  it('compares multiple skills attached to the same node independently', () => {
    const skill = (name: string, hash: string) => ({
      kind: 'skill' as const, node_path: ['planner', 'agent'], resource_id: name, name, config_hash: hash,
    });
    expect(diffWorkspaceDependencies(
      [skill('evaluate', 'old'), skill('summarize', 'same')],
      [skill('evaluate', 'new'), skill('summarize', 'same')],
    )).toEqual([{
      key: 'planner/agent:skill:evaluate', nodePath: 'planner/agent', status: 'changed', before: 'old', after: 'new', name: 'evaluate',
    }]);
  });

  it('redacts credential-like values in snapshot config', () => {
    expect(redactRunConfig({ api_token: 'secret', endpoint: 'https://user:pass@example.test/a' })).toEqual({
      api_token: '[REDACTED]',
      endpoint: 'https://[REDACTED]@example.test/a',
    });
  });
});
