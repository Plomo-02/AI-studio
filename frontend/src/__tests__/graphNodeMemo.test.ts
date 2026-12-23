import { describe, expect, it, vi } from 'vitest';
import type { NodeProps } from '@xyflow/react';
import { areStudioNodePropsEqual, isInputPortRequired, type StudioFlowNode } from '../GraphNode';
import type { NodeDefinition } from '../graphTypes';

const definition: NodeDefinition = {
  type: 'index_ref',
  label: 'Indice',
  category: 'rag',
  description: 'Indice documenti',
  cost: 'free',
  inputs: {},
  outputs: { index: 'IndexRef' },
  defaults: {},
  optional: false,
};

function makeProps(overrides: Partial<NodeProps<StudioFlowNode>> = {}): NodeProps<StudioFlowNode> {
  return {
    id: 'index_1',
    type: 'studio',
    selected: false,
    dragging: false,
    zIndex: 0,
    selectable: true,
    deletable: false,
    draggable: true,
    isConnectable: true,
    positionAbsoluteX: 0,
    positionAbsoluteY: 0,
    data: {
      kind: 'index_ref',
      definition,
      parameters: {},
      disabled: false,
      connectingPort: null,
      indexSummary: {
        id: 'idx-1',
        documents: 3,
        chunks: 12,
        strategy: 'Token',
        chunkTokens: 384,
        pinned: false,
      },
      onSettings: vi.fn(),
    },
    ...overrides,
  };
}

describe('areStudioNodePropsEqual', () => {
  it('treats cloned identical data and indexSummary objects as equal when position changes', () => {
    const base = makeProps();
    const prev = makeProps({
      positionAbsoluteX: 10,
      data: { ...base.data },
    });
    const next = makeProps({
      positionAbsoluteX: 150,
      data: {
        ...base.data,
        indexSummary: { ...base.data.indexSummary! },
      },
    });
    expect(areStudioNodePropsEqual(prev, next)).toBe(true);
  });

  it('returns false when selection or runtime badges change', () => {
    const onSettings = vi.fn();
    const prev = makeProps({ data: { ...makeProps().data, onSettings } });
    const nextSelected = makeProps({ selected: true, data: { ...makeProps().data, onSettings } });
    const nextLive = makeProps({
      data: { ...makeProps().data, onSettings, status: 'running', step: 2, activeTool: 'search' },
    });
    expect(areStudioNodePropsEqual(prev, nextSelected)).toBe(false);
    expect(areStudioNodePropsEqual(prev, nextLive)).toBe(false);
  });
});

describe('isInputPortRequired', () => {
  it('always marks non-optional inputs as required and non-binding optional inputs as optional', () => {
    const rewriteDef: NodeDefinition = {
      ...definition,
      type: 'rewrite',
      inputs: { query: 'Query' },
      outputs: { query: 'Query' },
      optional_inputs: [],
    };
    const generateDef: NodeDefinition = {
      ...definition,
      type: 'generate',
      inputs: { query: 'Query', context: 'Context' },
      outputs: { answer: 'Answer' },
      optional_inputs: ['query', 'context'],
    };

    expect(isInputPortRequired('rewrite', rewriteDef, {}, 'query')).toBe(true);
    expect(isInputPortRequired('generate', generateDef, {}, 'query')).toBe(false);
    expect(isInputPortRequired('generate', generateDef, {}, 'context')).toBe(false);
  });

  it('marks only ports referenced in bindings as required on python and http nodes', () => {
    const pythonDef: NodeDefinition = {
      ...definition,
      type: 'python',
      inputs: { query: 'Query', data: 'Data', previous: 'Answer' },
      outputs: { data: 'Data' },
      optional_inputs: ['query', 'data', 'previous'],
    };
    const httpDef: NodeDefinition = {
      ...definition,
      type: 'http',
      inputs: { query: 'Query', data: 'Data', previous: 'Answer' },
      outputs: { data: 'Data' },
      optional_inputs: ['query', 'data', 'previous'],
    };

    expect(isInputPortRequired('python', pythonDef, { bindings: {} }, 'query')).toBe(false);
    expect(isInputPortRequired('python', pythonDef, { bindings: {} }, 'data')).toBe(false);

    const boundQuery = { bindings: { question: { port: 'query', path: 'effective' } } };
    expect(isInputPortRequired('python', pythonDef, boundQuery, 'query')).toBe(true);
    expect(isInputPortRequired('python', pythonDef, boundQuery, 'data')).toBe(false);
    expect(isInputPortRequired('python', pythonDef, boundQuery, 'previous')).toBe(false);

    const boundData = { bindings: { payload: { port: 'data', path: '' } } };
    expect(isInputPortRequired('http', httpDef, boundData, 'query')).toBe(false);
    expect(isInputPortRequired('http', httpDef, boundData, 'data')).toBe(true);
  });
});
