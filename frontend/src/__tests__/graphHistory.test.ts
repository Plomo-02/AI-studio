import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { GraphHistory } from '../graphHistory';
import { graphSignature, type Graph } from '../graphTypes';

function makeGraph(topK: number, extraNodes: string[] = []): Graph {
  return {
    schema_version: 1,
    kind: 'query',
    result_node: 'generate',
    layout: { retrieve: { x: 0, y: 0 }, generate: { x: 300, y: 0 } },
    nodes: [
      { id: 'retrieve', type: 'retrieve', parameters: { top_k: topK } },
      { id: 'generate', type: 'generate', parameters: {} },
      ...extraNodes.map(id => ({ id, type: 'mmr', parameters: {} })),
    ],
    edges: [{ source: 'retrieve', source_port: 'evidence', target: 'generate', target_port: 'context' }],
  };
}

describe('GraphHistory', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('pushes snapshots, supports undo/redo stacks, and clears future on new edits', () => {
    const g0 = makeGraph(10);
    const g1 = makeGraph(20);
    const g2 = makeGraph(30);
    const g3 = makeGraph(40);

    const history = new GraphHistory(g0, {
      isEqual: (a, b) => graphSignature(a) === graphSignature(b),
    });

    expect(history.canUndo).toBe(false);
    expect(history.canRedo).toBe(false);
    expect(history.present).toEqual(g0);

    // Identical snapshot should not create a history entry
    history.pushSnapshot(makeGraph(10));
    expect(history.canUndo).toBe(false);

    history.pushSnapshot(g1);
    history.pushSnapshot(g2);
    expect(history.undoCount).toBe(2);
    expect(history.canUndo).toBe(true);
    expect(history.canRedo).toBe(false);

    expect(history.undo()).toEqual(g1);
    expect(history.canUndo).toBe(true);
    expect(history.canRedo).toBe(true);
    expect(history.redoCount).toBe(1);

    expect(history.undo()).toEqual(g0);
    expect(history.canUndo).toBe(false);
    expect(history.redoCount).toBe(2);

    expect(history.redo()).toEqual(g1);
    expect(history.present).toEqual(g1);

    // Branching edit clears redo future stack
    history.pushSnapshot(g3);
    expect(history.canRedo).toBe(false);
    expect(history.redoCount).toBe(0);
    expect(history.undo()).toEqual(g1);
  });

  it('caps past stack at maxSize (50 by default)', () => {
    const history = new GraphHistory(makeGraph(0), {
      maxSize: 5,
      isEqual: (a, b) => graphSignature(a) === graphSignature(b),
    });

    for (let i = 1; i <= 8; i++) {
      history.pushSnapshot(makeGraph(i));
    }

    expect(history.undoCount).toBe(5);
    const restored: number[] = [];
    while (history.canUndo) {
      const prev = history.undo()!;
      restored.push(Number(prev.nodes[0].parameters.top_k));
    }
    expect(restored).toEqual([7, 6, 5, 4, 3]);
  });

  it('merges debounced updates with the same key and flushes on key switch or undo', () => {
    const onChange = vi.fn();
    const history = new GraphHistory(makeGraph(10), {
      isEqual: (a, b) => graphSignature(a) === graphSignature(b),
      onChange,
    });

    history.pushDebounced(makeGraph(11), 'retrieve.top_k', 400);
    history.pushDebounced(makeGraph(12), 'retrieve.top_k', 400);
    history.pushDebounced(makeGraph(13), 'retrieve.top_k', 400);

    // Pending edit is undoable immediately, but has not committed into multiple steps
    expect(history.canUndo).toBe(true);
    expect(history.undoCount).toBe(1);

    vi.advanceTimersByTime(399);
    expect(history.present.nodes[0].parameters.top_k).toBe(10);

    vi.advanceTimersByTime(1);
    expect(history.present.nodes[0].parameters.top_k).toBe(13);
    expect(history.undoCount).toBe(1);
    expect(onChange).toHaveBeenCalled();

    // Switching key commits the first debounced value before starting the next
    history.pushDebounced(makeGraph(14), 'retrieve.top_k', 400);
    history.pushDebounced(makeGraph(14, ['mmr']), 'node.add', 400);
    expect(history.undoCount).toBe(3);

    // Calling undo before timer fires commits pending and reverts straight to previous committed state
    const reverted = history.undo();
    expect(reverted?.nodes[0].parameters.top_k).toBe(14);
    expect(reverted?.nodes.some(n => n.id === 'mmr')).toBe(false);
    expect(history.canRedo).toBe(true);
    expect(history.redo()?.nodes.some(n => n.id === 'mmr')).toBe(true);
  });

  it('collapses multi-field updates inside beginBatch/endBatch into a single atomic undo step', () => {
    const g0 = makeGraph(10);
    const g1 = makeGraph(20);
    const g2 = makeGraph(30, ['mmr']);
    const g3 = makeGraph(40, ['mmr', 'rerank']);

    const history = new GraphHistory(g0, {
      isEqual: (a, b) => graphSignature(a) === graphSignature(b),
    });

    history.beginBatch();
    history.pushSnapshot(g1);
    history.beginBatch();
    history.pushSnapshot(g2);
    history.endBatch();
    history.pushSnapshot(g3);
    expect(history.undoCount).toBe(0);

    const committed = history.endBatch();
    expect(committed).toBe(true);
    expect(history.undoCount).toBe(1);
    expect(history.present).toEqual(g3);

    expect(history.undo()).toEqual(g0);
    expect(history.redo()).toEqual(g3);

    history.reset(g0);
    expect(history.canUndo).toBe(false);
    expect(history.canRedo).toBe(false);
    expect(history.present).toEqual(g0);

    history.pushDebounced(g1, 'k', 400);
    history.dispose();
    vi.advanceTimersByTime(500);
    expect(history.present).toEqual(g0);
  });

  it('coalesces synchronous pushCoalesced updates into one atomic undo step while preserving single-key debounce', async () => {
    const g0 = makeGraph(10);
    const g1 = makeGraph(20);
    const g2 = makeGraph(30, ['decision']);
    const g3 = makeGraph(40, ['decision', 'laya']);

    const history = new GraphHistory(g0, {
      isEqual: (a, b) => graphSignature(a) === graphSignature(b),
    });

    // Multi-field synchronous change (mixed debounce flags) collapses to 1 Undo entry
    history.pushCoalesced(g1, 'param:d:mode', false, 400);
    history.pushCoalesced(g2, 'param:d:connection_id', false, 400);
    history.pushCoalesced(g3, 'param:d:decision_model', true, 400);

    await Promise.resolve();
    expect(history.present).toEqual(g3);
    expect(history.undoCount).toBe(1);
    expect(history.undo()).toEqual(g0);

    // Single debounced pushCoalesced per tick still debounces rapid edits on the same key
    history.pushCoalesced(makeGraph(50), 'param:r:top_k', true, 400);
    await Promise.resolve();
    history.pushCoalesced(makeGraph(60), 'param:r:top_k', true, 400);
    await Promise.resolve();
    vi.advanceTimersByTime(400);
    expect(history.present.nodes[0].parameters.top_k).toBe(60);
    expect(history.undoCount).toBe(1);
  });
});
