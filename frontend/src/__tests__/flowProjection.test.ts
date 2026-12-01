import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Edge } from '@xyflow/react';
import { ApiError } from '../api';
import {
  ACTIVE_EXECUTION_STORAGE_KEY,
  clearActiveExecution,
  findActiveExecutionId,
  loadActiveExecution,
  pollExecution,
  saveActiveExecution,
} from '../executionMonitor';
import {
  isRunOverlayModified,
  normalizePlanValidationErrors,
  projectLiveEdges,
  projectNodeStates,
} from '../flowProjection';
import { graphSemanticSignature, type Graph, type GraphPlan } from '../graphTypes';
import type { LiveEvent } from '../LiveTrace';
import type { Run } from '../types';
import { setStorageAccount } from '../userStorage';

function makeStorageMock(): Storage {
  const data = new Map<string, string>();
  return {
    get length() {
      return data.size;
    },
    clear: () => data.clear(),
    getItem: key => data.get(key) ?? null,
    key: index => Array.from(data.keys())[index] ?? null,
    removeItem: key => {
      data.delete(key);
    },
    setItem: (key, value) => {
      data.set(key, String(value));
    },
  };
}

function makeGraph(): Graph {
  return {
    schema_version: 1,
    kind: 'query',
    result_node: 'merge',
    nodes: [
      { id: 'query', type: 'query', parameters: {} },
      { id: 'router', type: 'router', parameters: { mode: 'keywords', keywords: ['err'] } },
      { id: 'agent_a', type: 'react_agent', parameters: { max_steps: 3 } },
      { id: 'agent_b', type: 'agent_loop', parameters: { max_iterations: 3 } },
      { id: 'merge', type: 'answer_merge', parameters: {} },
    ],
    edges: [
      { source: 'query', source_port: 'query', target: 'router', target_port: 'query' },
      { source: 'router', source_port: 'route_a', target: 'agent_a', target_port: 'query' },
      { source: 'router', source_port: 'route_b', target: 'agent_b', target_port: 'query' },
      { source: 'agent_a', source_port: 'answer', target: 'merge', target_port: 'a' },
      { source: 'agent_b', source_port: 'answer', target: 'merge', target_port: 'b' },
    ],
    layout: {
      query: { x: 0, y: 0 },
      router: { x: 250, y: 0 },
      agent_a: { x: 500, y: -100 },
      agent_b: { x: 500, y: 100 },
      merge: { x: 750, y: 0 },
    },
  };
}

function makeEdges(): Edge[] {
  return [
    { id: 'query.query-router.query', source: 'query', sourceHandle: 'query', target: 'router', targetHandle: 'query' },
    { id: 'router.route_a-agent_a.query', source: 'router', sourceHandle: 'route_a', target: 'agent_a', targetHandle: 'query' },
    { id: 'router.route_b-agent_b.query', source: 'router', sourceHandle: 'route_b', target: 'agent_b', targetHandle: 'query' },
    { id: 'agent_a.answer-merge.a', source: 'agent_a', sourceHandle: 'answer', target: 'merge', targetHandle: 'a' },
    { id: 'agent_b.answer-merge.b', source: 'agent_b', sourceHandle: 'answer', target: 'merge', targetHandle: 'b' },
  ];
}

describe('graphSemanticSignature & persistent run overlay detection', () => {
  it('ignores layout position/reverse changes while detecting parameter edits', () => {
    const base = makeGraph();
    const moved: Graph = {
      ...base,
      layout: { ...base.layout, router: { x: 999, y: 420, reverse: true } },
    };
    const edited: Graph = {
      ...base,
      nodes: base.nodes.map(n => (n.id === 'agent_a' ? { ...n, parameters: { max_steps: 5 } } : n)),
    };

    expect(graphSemanticSignature(moved)).toBe(graphSemanticSignature(base));
    expect(graphSemanticSignature(edited)).not.toBe(graphSemanticSignature(base));

    const run = {
      run_id: 'run-1',
      graph: base,
      graph_hash: 'hash-1',
      generation_enabled: true,
      index_id: 'idx-1',
      flow: {
        result_node: 'merge',
        planned_order: ['query', 'router', 'agent_a', 'agent_b', 'merge'],
        executed_order: ['query', 'router', 'agent_a', 'merge'],
        node_states: { query: 'completed', router: 'completed', agent_a: 'completed', agent_b: 'skipped', merge: 'completed' },
        index_refs: {},
        edges: [],
      },
      trace: [],
    } as unknown as Run;

    const matchingPlan = { valid: true, graph_hash: 'hash-1', order: ['query', 'router', 'agent_a', 'agent_b', 'merge'] } as GraphPlan;
    const editedPlan = { valid: true, graph_hash: 'hash-2', order: ['query', 'router', 'agent_a', 'agent_b', 'merge'] } as GraphPlan;

    expect(isRunOverlayModified(moved, run, matchingPlan, true)).toBe(false);
    expect(isRunOverlayModified(moved, run, null, true)).toBe(false);
    expect(isRunOverlayModified(edited, run, editedPlan, true)).toBe(true);
    expect(isRunOverlayModified(edited, run, null, true)).toBe(true);
    expect(isRunOverlayModified(base, run, matchingPlan, false)).toBe(true);
  });
});

describe('flowProjection live node & edge projection', () => {
  it('projects live agent steps, active tools, loop iterations, router branches, and animated edges', () => {
    const graph = makeGraph();
    const edges = makeEdges();
    const plan = {
      valid: true,
      order: ['query', 'router', 'agent_a', 'agent_b', 'merge'],
    } as unknown as GraphPlan;

    const events: LiveEvent[] = [
      { sequence: 1, timestamp: '2026-12-01T10:00:00Z', kind: 'execution_started' },
      { sequence: 2, timestamp: '2026-12-01T10:00:01Z', kind: 'node_started', node_id: 'query', node_type: 'query' },
      { sequence: 3, timestamp: '2026-12-01T10:00:01Z', kind: 'node_finished', node_id: 'query', status: 'completed', duration_ms: 4 },
      { sequence: 4, timestamp: '2026-12-01T10:00:02Z', kind: 'node_started', node_id: 'router', node_type: 'router' },
      { sequence: 5, timestamp: '2026-12-01T10:00:02Z', kind: 'decision', node_id: 'router', route: 'a' },
      { sequence: 6, timestamp: '2026-12-01T10:00:02Z', kind: 'node_finished', node_id: 'router', status: 'completed', duration_ms: 12 },
      { sequence: 7, timestamp: '2026-12-01T10:00:03Z', kind: 'node_started', node_id: 'agent_a', node_type: 'react_agent' },
      { sequence: 8, timestamp: '2026-12-01T10:00:03Z', kind: 'agent_step', node_id: 'agent_a', step: 2 },
      { sequence: 9, timestamp: '2026-12-01T10:00:04Z', kind: 'tool_started', node_id: 'agent_a', tool: 'search' },
    ];

    const nodeStates = projectNodeStates({
      nodes: graph.nodes,
      liveEvents: events,
      running: true,
      displayedRun: null,
      plan,
    });

    expect(nodeStates.query).toMatchObject({ status: 'completed', order: 1, duration: 4 });
    expect(nodeStates.router).toMatchObject({ status: 'completed', order: 2, route: 'a' });
    expect(nodeStates.agent_a).toMatchObject({
      status: 'running',
      order: 3,
      step: 2,
      activeTool: 'search',
    });

    const projectedEdges = projectLiveEdges({
      edges,
      nodeStates,
      running: true,
      displayedRun: null,
      plan,
    });

    const qToRouter = projectedEdges.find(e => e.id === 'query.query-router.query')!;
    const routerToA = projectedEdges.find(e => e.id === 'router.route_a-agent_a.query')!;
    const routerToB = projectedEdges.find(e => e.id === 'router.route_b-agent_b.query')!;
    const aToMerge = projectedEdges.find(e => e.id === 'agent_a.answer-merge.a')!;

    expect(qToRouter).toMatchObject({ liveState: 'traversed', animated: true });
    expect(routerToA).toMatchObject({ liveState: 'traversed', animated: true, active: true });
    expect(routerToB).toMatchObject({ liveState: 'skipped', animated: false, active: false });
    expect(aToMerge).toMatchObject({ liveState: 'inactive', animated: false });
  });

  it('clears activeTool on tool_completed, tracks loop iterations, and marks cancelled/failed nodes', () => {
    const graph = makeGraph();
    const events: LiveEvent[] = [
      { sequence: 1, timestamp: '2026-12-01T10:00:00Z', kind: 'node_started', node_id: 'agent_b', node_type: 'agent_loop' },
      { sequence: 2, timestamp: '2026-12-01T10:00:01Z', kind: 'loop_iteration', node_id: 'agent_b', iteration: 2 },
      { sequence: 3, timestamp: '2026-12-01T10:00:02Z', kind: 'tool_started', node_id: 'agent_b', tool: 'calculator' },
      { sequence: 4, timestamp: '2026-12-01T10:00:03Z', kind: 'tool_completed', node_id: 'agent_b', tool: 'calculator' },
      { sequence: 5, timestamp: '2026-12-01T10:00:04Z', kind: 'execution_finished', status: 'cancelled' },
    ];

    const states = projectNodeStates({
      nodes: graph.nodes,
      liveEvents: events,
      running: true,
      displayedRun: null,
      plan: null,
    });

    expect(states.agent_b.iteration).toBe(2);
    expect(states.agent_b.activeTool).toBeUndefined();
    expect(states.agent_b.status).toBe('cancelled');
  });

  it('keeps displayedRun overlay projected even when draft graph is modified or plan is invalid', () => {
    const graph = makeGraph();
    const edges = makeEdges();
    const invalidPlan = { valid: false, order: [], errors: [{ code: 'invalid_parameters', message: 'bad', node_id: 'agent_a' }] } as unknown as GraphPlan;
    const run = {
      run_id: 'run-1',
      flow: {
        result_node: 'merge',
        planned_order: ['query', 'router', 'agent_a', 'merge'],
        executed_order: ['query', 'router', 'agent_a', 'merge'],
        node_states: { query: 'completed', router: 'completed', agent_a: 'failed', agent_b: 'skipped', merge: 'not_reached' },
        index_refs: {},
        edges: [
          { source: 'query', source_port: 'query', target: 'router', target_port: 'query', status: 'passed' },
          { source: 'router', source_port: 'route_b', target: 'agent_b', target_port: 'query', status: 'inactive' },
        ],
      },
      trace: [
        { sequence: 1, node_id: 'query', node_type: 'query', status: 'completed', duration_ms: 2 },
        { sequence: 3, node_id: 'agent_a', node_type: 'react_agent', status: 'failed', duration_ms: 150, error: 'Errore' },
      ],
    } as unknown as Run;

    const states = projectNodeStates({
      nodes: graph.nodes,
      liveEvents: [],
      running: false,
      displayedRun: run,
      plan: invalidPlan,
    });

    expect(states.query.status).toBe('completed');
    expect(states.agent_a).toMatchObject({ status: 'failed', duration: 150, reason: 'Errore' });
    expect(states.agent_b.status).toBe('skipped');

    const projectedEdges = projectLiveEdges({
      edges,
      nodeStates: states,
      running: false,
      displayedRun: run,
      plan: invalidPlan,
    });
    expect(projectedEdges[0].className).toBe('flow-edge-passed');
    expect(projectedEdges[2].className).toBe('flow-edge-inactive');
  });

  it('normalizes multi-error list from 200 plan errors and 422 ApiError', () => {
    const fromPlan = normalizePlanValidationErrors(
      {
        valid: false,
        errors: [
          { code: 'invalid_parameters', message: 'retrieve: top_k invalid', node_id: 'retrieve' },
          { code: 'missing_input', message: 'generate: context missing', node_id: 'generate' },
        ],
      } as unknown as GraphPlan,
      '',
    );
    expect(fromPlan).toHaveLength(2);
    expect(fromPlan[0].node_id).toBe('retrieve');

    const fromApiError = normalizePlanValidationErrors(
      null,
      new ApiError('Errore singolo', 422, 'Errore singolo'),
    );
    expect(fromApiError).toEqual([{ code: 'validation_error', message: 'Errore singolo', node_id: null }]);
  });
});

describe('executionMonitor auto-reconnect & anti-409 polling', () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.stubGlobal('localStorage', makeStorageMock());
    setStorageAccount(null);
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('persists active execution ID, retries transient errors, and clears storage on completion', async () => {
    saveActiveExecution('exec-123');
    expect(loadActiveExecution()).toBe('exec-123');

    const received: LiveEvent[] = [];
    fetchMock
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            id: 'exec-123',
            status: 'running',
            events: [{ sequence: 1, timestamp: '2026-12-01T10:00:00Z', kind: 'node_started', node_id: 'q' }],
            result: null,
            error: null,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockRejectedValueOnce(new TypeError('network down'))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            id: 'exec-123',
            status: 'completed',
            events: [{ sequence: 2, timestamp: '2026-12-01T10:00:01Z', kind: 'execution_finished', status: 'completed' }],
            result: { run_id: 'run-1', status: 'completed' },
            error: null,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      );

    const terminal = await pollExecution('exec-123', {
      intervalMs: 1,
      baseBackoffMs: 1,
      maxBackoffMs: 4,
      maxTransientRetries: 3,
      onEvents: ev => received.push(...ev),
    });

    expect(terminal.status).toBe('completed');
    expect(received.map(e => e.sequence)).toEqual([1, 2]);
    expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/executions/exec-123?after=0', expect.any(Object));
    expect(fetchMock).toHaveBeenNthCalledWith(2, '/api/executions/exec-123?after=1', expect.any(Object));
    expect(fetchMock).toHaveBeenNthCalledWith(3, '/api/executions/exec-123?after=1', expect.any(Object));
    expect(loadActiveExecution()).toBeNull();
  });

  it('stops polling cleanly on AbortSignal without clearing active execution storage', async () => {
    saveActiveExecution('exec-abort');
    const controller = new AbortController();
    fetchMock.mockImplementation(async () => {
      controller.abort();
      throw new DOMException('Aborted', 'AbortError');
    });

    await expect(
      pollExecution('exec-abort', { signal: controller.signal, intervalMs: 1 }),
    ).rejects.toMatchObject({ name: 'AbortError' });
    expect(loadActiveExecution()).toBe('exec-abort');
  });

  it('recovers active execution from storage or /api/executions/active fallback', async () => {
    saveActiveExecution('stale-id');
    fetchMock
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Not found' }), { status: 404 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ active_id: 'live-from-other-tab' }), { status: 200 }));

    const found = await findActiveExecutionId();
    expect(found).toBe('live-from-other-tab');
    expect(loadActiveExecution()).toBe('live-from-other-tab');

    clearActiveExecution();
    expect(loadActiveExecution()).toBeNull();
  });
});
