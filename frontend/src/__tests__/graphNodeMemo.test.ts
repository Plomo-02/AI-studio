import { describe, expect, it, vi } from 'vitest';
import type { NodeProps } from '@xyflow/react';
import { areStudioNodePropsEqual, type StudioFlowNode } from '../GraphNode';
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
