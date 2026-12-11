import { describe, expect, it } from 'vitest';
import { findBindingIssues, strategyBindingOptions, unboundRequiredInnerInputs } from '../strategyBindings';
import type { Graph, NodeDefinition } from '../graphTypes';

const definitions: NodeDefinition[] = [
  { type: 'query', label: 'Query', description: '', cost: 'local', inputs: {}, outputs: { query: 'Query' }, defaults: {}, optional: false },
  { type: 'generate', label: 'Generate', description: '', cost: 'llm', inputs: { query: 'Query' }, outputs: { answer: 'String' }, defaults: {}, optional: false },
  { type: 'react_agent', label: 'Agent', description: '', cost: 'llm', inputs: { query: 'Query', evidence: 'Evidence[]' }, outputs: { answer: 'String', query: 'Query', evidence: 'Evidence[]' }, defaults: {}, optional: false },
  { type: 'python', label: 'Python', description: '', cost: 'local', inputs: { payload: 'Data' }, outputs: { result: 'String' }, defaults: {}, optional: false },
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
});
