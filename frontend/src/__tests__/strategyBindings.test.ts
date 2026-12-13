import { describe, expect, it } from 'vitest';
import { findBindingIssues, incompatibleRevisionBindings, strategyBindingOptions, strategyOwnerInputPorts, unboundRequiredInnerInputs } from '../strategyBindings';
import type { Graph, GraphNode, NodeDefinition } from '../graphTypes';

const definitions: NodeDefinition[] = [
  { type: 'query', label: 'Query', description: '', cost: 'local', inputs: {}, outputs: { query: 'Query' }, defaults: {}, optional: false },
  { type: 'generate', label: 'Generate', description: '', cost: 'llm', inputs: { query: 'Query' }, outputs: { answer: 'String' }, defaults: {}, optional: false },
  { type: 'react_agent', label: 'Agent', description: '', cost: 'llm', inputs: { query: 'Query', evidence: 'Evidence[]', data: 'Data' }, outputs: { answer: 'String', query: 'Query', evidence: 'Evidence[]' }, defaults: {}, optional: false },
  { type: 'python', label: 'Python', description: '', cost: 'local', inputs: { payload: 'Data' }, outputs: { result: 'String' }, defaults: {}, optional: false },
  { type: 'repeat', label: 'Repeat', description: '', cost: 'local', inputs: { data: 'Data', state: 'Data' }, outputs: { data: 'Data' }, defaults: {}, optional: false },
];

const inner: Graph = {
  schema_version: 1,
  kind: 'query',
  nodes: [
    { id: 'question', type: 'query', parameters: {} },
    { id: 'writer', type: 'generate', parameters: {} },
  ],
  edges: [{ source: 'question', source_port: 'query', target: 'writer', target_port: 'query' }],
  layout: {},
};

describe('strategy bindings', () => {
  it('offers typed inner endpoints for external agent ports', () => {
    const options = strategyBindingOptions('input', 'query', 'Query', {
      ...inner,
      edges: [],
    }, definitions);
    expect(options).toEqual([{ nodeId: 'writer', port: 'query', type: 'Query' }]);
    expect(strategyBindingOptions('output', 'answer', 'String', inner, definitions)).toEqual([
      { nodeId: 'writer', port: 'answer', type: 'String' },
    ]);
    expect(strategyBindingOptions('input', 'payload', 'String', {
      ...inner,
      nodes: [{ id: 'tool', type: 'python', parameters: {} }],
      edges: [],
    }, definitions)).toEqual([{ nodeId: 'tool', port: 'payload', type: 'Data' }]);
  });

  it('reports absent required answer and incompatible selected endpoints', () => {
    const issues = findBindingIssues({
      graph: inner,
      definitions,
      outerInputs: { query: 'Query' },
      outerOutputs: { answer: 'String' },
      inputs: {},
      outputs: { answer: { node_id: 'question', port: 'query' } },
      requiredInputs: ['query'],
    });
    expect(issues).toContainEqual({ kind: 'missing-input', name: 'query' });
    expect(issues).toContainEqual({ kind: 'incompatible-output', name: 'answer' });
  });

  it('only reports genuinely unconnected required inner inputs', () => {
    const graph = {
      ...inner,
      nodes: [...inner.nodes, { id: 'tool', type: 'python', parameters: {} }],
    };
    expect(unboundRequiredInnerInputs(graph, definitions, { query: { node_id: 'writer', port: 'query' } })).toEqual([
      { node_id: 'tool', port: 'payload' },
    ]);
  });

  it('offers typed repeat continuation and state endpoints', () => {
    const graph: Graph = {
      ...inner,
      nodes: [
        { id: 'tool', type: 'python', parameters: {} },
        { id: 'review', type: 'react_agent', parameters: { output_fields: [{ name: 'continue', type: 'Boolean' }] } },
      ],
      edges: [],
    };
    expect(strategyBindingOptions('output', 'continue_output', 'Boolean', graph, definitions)).toEqual([
      { nodeId: 'review', port: 'continue', type: 'Boolean' },
    ]);
    expect(strategyBindingOptions('output', 'state_output', 'Data', graph, definitions)).toEqual([
      { nodeId: 'tool', port: 'result', type: 'String' },
      { nodeId: 'review', port: 'answer', type: 'String' },
      { nodeId: 'review', port: 'data', type: 'Data' },
      { nodeId: 'review', port: 'continue', type: 'Boolean' },
    ]);
  });

  it('checks a revision against the parent agent input and typed output bindings', () => {
    const owner: GraphNode = {
      id: 'planner', type: 'react_agent', parameters: {
        output_fields: [{ name: 'score', type: 'Integer' }],
        strategy_inputs: { query: { node_id: 'draft', port: 'query' } },
        strategy_outputs: {
          score: { node_id: 'draft', port: 'score' },
          answer: { node_id: 'other', port: 'removed' },
        },
      },
    };
    const candidate: GraphNode = {
      id: 'draft', type: 'react_agent', parameters: { output_fields: [{ name: 'score', type: 'Integer' }] },
    };
    expect(incompatibleRevisionBindings(owner, candidate, definitions)).toEqual([]);
    expect(incompatibleRevisionBindings(owner, { ...candidate, parameters: {} }, definitions)).toEqual([
      'draft.score (missing port) → planner.score (Integer)',
    ]);
    expect(incompatibleRevisionBindings(owner, {
      ...candidate, parameters: { output_fields: [{ name: 'score', type: 'Number' }] },
    }, definitions)).toEqual(['draft.score (Number) → planner.score (Integer)']);
    expect(incompatibleRevisionBindings(owner, { ...candidate, type: 'python' }, definitions)).toEqual([
      'planner.query (Query) → draft.query (missing port)',
      'draft.score (missing port) → planner.score (Integer)',
    ]);
  });

  it('checks repeat body bindings and enforces the state and continuation types', () => {
    const worker: GraphNode = {
      id: 'worker', type: 'react_agent', parameters: { output_fields: [{ name: 'keep_going', type: 'Boolean' }] },
    };
    const repeat: GraphNode = {
      id: 'loop', type: 'repeat', parameters: {
        inputs: { data: { node_id: 'other', port: 'data' } },
        outputs: { data: { node_id: 'worker', port: 'data' } },
        state_input: { node_id: 'worker', port: 'data' },
        state_output: { node_id: 'worker', port: 'keep_going' },
        continue_output: { node_id: 'worker', port: 'keep_going' },
      },
    };
    expect(strategyOwnerInputPorts(repeat)).toEqual(new Set(['worker.data', 'other.data']));
    expect(incompatibleRevisionBindings(repeat, worker, definitions)).toEqual([]);
    expect(incompatibleRevisionBindings(repeat, {
      ...worker, parameters: { output_fields: [{ name: 'keep_going', type: 'String' }] },
    }, definitions)).toEqual(['worker.keep_going (String) → loop.continue_output (Boolean)']);
    expect(incompatibleRevisionBindings(repeat, { ...worker, parameters: {} }, definitions)).toEqual([
      'worker.data (missing port) → loop.data (Data)',
      'worker.keep_going (missing port) → loop.state_output (Data)',
      'worker.keep_going (missing port) → loop.continue_output (Boolean)',
    ]);
    expect(incompatibleRevisionBindings(repeat, { ...worker, type: 'python' }, definitions)).toContain(
      'loop.state_input (Data) → worker.data (missing port)',
    );
  });

  it('recognizes the data port exposed through an agent strategy output binding', () => {
    const owner: GraphNode = {
      id: 'loop', type: 'repeat', parameters: { outputs: { data: { node_id: 'worker', port: 'data' } } },
    };
    const worker: GraphNode = {
      id: 'worker', type: 'react_agent', parameters: { strategy_outputs: { data: { node_id: 'inner', port: 'data' } } },
    };
    expect(incompatibleRevisionBindings(owner, worker, definitions)).toEqual([]);
  });
});
