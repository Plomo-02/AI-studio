import { describe, expect, it } from 'vitest';
import {
  activeStrategyLevel,
  commitActiveStrategyGraph,
  createStrategySession,
  enterStrategy,
  leaveStrategy,
  rootStrategyGraph,
  strategyHistoryKey,
  visibleNodeDefinitions,
  splitStrategyTracePath,
} from '../strategyNavigation';
import type { Graph, NodeDefinition } from '../graphTypes';

const emptyGraph = (): Graph => ({ schema_version: 1, kind: 'query', nodes: [], edges: [], layout: {} });

function parentGraph(): Graph {
  return {
    schema_version: 1,
    kind: 'query',
    nodes: [{ id: 'planner', type: 'react_agent', parameters: { prompt: 'Plan', strategy_inputs: { query: { node_id: 'start', port: 'query' } } } }],
    edges: [],
    layout: { planner: { x: 120, y: 80 } },
  };
}

describe('strategy editor levels', () => {
  it('surfaces condition nodes only inside the strategy editor', () => {
    const definition = (type: string): NodeDefinition => ({
      type, label: type, description: '', cost: 'local', inputs: {}, outputs: {}, defaults: {}, optional: false,
    });
    const definitions = [definition('react_agent'), definition('condition')];
    expect(visibleNodeDefinitions(definitions, false).map(item => item.type)).toEqual(['react_agent']);
    expect(visibleNodeDefinitions(definitions, true).map(item => item.type)).toEqual(['react_agent', 'condition']);
  });

  it('enters and commits a repeat body through the same nested editor levels', () => {
    const body = { ...emptyGraph(), nodes: [{ id: 'step', type: 'generate', parameters: {} }] };
    const graph: Graph = {
      ...emptyGraph(),
      nodes: [{ id: 'repeat', type: 'repeat', parameters: { body_graph: body } }],
    };
    const entered = enterStrategy(createStrategySession(graph, 'repeat', { x: 0, y: 0, zoom: 1 }), 'repeat', { x: 0, y: 0, zoom: 1 });
    expect(activeStrategyLevel(entered).graph).toEqual(body);
    const changed = { ...body, result_node: 'step' };
    const committed = commitActiveStrategyGraph(entered, changed, 'step', { x: 0, y: 0, zoom: 1 });
    expect(committed.levels[0].graph.nodes[0].parameters.body_graph).toEqual(changed);
  });

  it('normalizes backend-defaulted layout and node parameters when opening a saved graph', () => {
    const graph = {
      schema_version: 1,
      kind: 'query',
      nodes: [{ id: 'step', type: 'generate' }],
      edges: [],
    };
    const session = createStrategySession({
      ...emptyGraph(),
      nodes: [{ id: 'planner', type: 'agent', parameters: { strategy_graph: graph } }],
    }, 'planner', { x: 0, y: 0, zoom: 1 });
    expect(activeStrategyLevel(enterStrategy(session, 'planner', session.levels[0].viewport)).graph).toEqual({
      ...graph,
      nodes: [{ id: 'step', type: 'generate', parameters: {} }],
      layout: {},
    });
  });

  it('keeps repeat iteration IDs in artifact scope but skips them in canvas navigation', () => {
    const body = { ...emptyGraph(), nodes: [{ id: 'step', type: 'generate', parameters: {} }] };
    const repeatBody = { ...emptyGraph(), nodes: [{ id: 'loop', type: 'repeat', parameters: { body_graph: body } }] };
    const root: Graph = {
      ...emptyGraph(),
      nodes: [{ id: 'planner', type: 'agent', parameters: { strategy_graph: repeatBody } }],
    };
    expect(splitStrategyTracePath(root, ['planner', 'loop', 'iteration-2', 'step'])).toEqual({
      ownerIds: ['planner', 'loop'],
      artifactScopes: ['planner', 'loop', 'iteration-2'],
      iteration: 'iteration-2',
    });
    const nestedAgent = { ...emptyGraph(), nodes: [{ id: 'iteration-2', type: 'agent', parameters: { strategy_graph: body } }] };
    const rootWithNormalId: Graph = {
      ...emptyGraph(),
      nodes: [{ id: 'planner', type: 'agent', parameters: { strategy_graph: nestedAgent } }],
    };
    expect(splitStrategyTracePath(rootWithNormalId, ['planner', 'iteration-2', 'step']).ownerIds)
      .toEqual(['planner', 'iteration-2']);
  });

  it('retains a real iteration-shaped owner inside a Repeat', () => {
    const strategy = { ...emptyGraph(), nodes: [{ id: 'step', type: 'generate', parameters: {} }] };
    const body = { ...emptyGraph(), nodes: [{ id: 'iteration-2', type: 'agent', parameters: { strategy_graph: strategy } }] };
    const root = { ...emptyGraph(), nodes: [{ id: 'loop', type: 'repeat', parameters: { body_graph: body } }] };
    const configuration = ['loop', 'iteration-2', 'step'];
    const trace = ['loop', 'iteration-2', 'iteration-2', 'step'];
    const expected = {
      ownerIds: ['loop', 'iteration-2'],
      artifactScopes: ['loop', 'iteration-2', 'iteration-2'],
      iteration: 'iteration-2',
    };
    expect(splitStrategyTracePath(root, trace, configuration)).toEqual(expected);
    expect(splitStrategyTracePath(root, trace)).toEqual(expected);
    const direct = {
      ownerIds: ['loop', 'iteration-2'], artifactScopes: ['loop', 'iteration-2'], iteration: null,
    };
    expect(splitStrategyTracePath(root, configuration, configuration)).toEqual(direct);
    expect(splitStrategyTracePath(root, configuration)).toEqual(direct);
  });
  it('enters an existing agent strategy while preserving parent selection and viewport', () => {
    const outer = parentGraph();
    const session = createStrategySession(outer, 'planner', { x: 18, y: 44, zoom: 1.15 });
    const entered = enterStrategy(session, 'planner', { x: 18, y: 44, zoom: 1.15 });

    expect(activeStrategyLevel(entered).graph).toEqual(emptyGraph());
    expect(activeStrategyLevel(entered).selectedNodeId).toBe('');
    expect(entered.levels[0].selectedNodeId).toBe('planner');
    expect(entered.levels[0].viewport).toEqual({ x: 18, y: 44, zoom: 1.15 });
  });

  it('commits nested graph into the owner and restores parent selection and viewport on return', () => {
    const initial = createStrategySession(parentGraph(), 'planner', { x: 18, y: 44, zoom: 1.15 });
    const entered = enterStrategy(initial, 'planner', initial.levels[0].viewport);
    const inner: Graph = {
      schema_version: 1,
      kind: 'query',
      nodes: [{ id: 'start', type: 'query', parameters: {} }, { id: 'last', type: 'generate', parameters: {} }],
      edges: [{ source: 'start', source_port: 'query', target: 'last', target_port: 'query' }],
      layout: { start: { x: 0, y: 0 }, last: { x: 340, y: 0 } },
    };
    const edited = commitActiveStrategyGraph(entered, inner, 'last', { x: -210, y: 16, zoom: 0.9 });
    const rootNode = edited.levels[0].graph.nodes[0];
    expect(rootNode.parameters.strategy_graph).toEqual(inner);
    expect(rootStrategyGraph(edited).nodes[0].parameters.strategy_graph).toEqual(inner);
    expect(strategyHistoryKey(entered)).toBe('strategy:planner');

    const returned = leaveStrategy(edited);
    expect(returned).not.toBeNull();
    expect(activeStrategyLevel(returned!).graph.nodes[0].parameters.strategy_graph).toEqual(inner);
    expect(activeStrategyLevel(returned!).selectedNodeId).toBe('planner');
    expect(activeStrategyLevel(returned!).viewport).toEqual({ x: 18, y: 44, zoom: 1.15 });
  });

  it('re-enters with the last strategy draft and supports independent nested viewport state', () => {
    const initial = createStrategySession(parentGraph(), 'planner', { x: 0, y: 0, zoom: 1 });
    const entered = enterStrategy(initial, 'planner', initial.levels[0].viewport);
    const inner = { ...emptyGraph(), nodes: [{ id: 'draft', type: 'agent', parameters: {} }] };
    const edited = commitActiveStrategyGraph(entered, inner, 'draft', { x: 35, y: -8, zoom: 1.4 });
    const returned = leaveStrategy(edited)!;
    const reentered = enterStrategy(returned, 'planner', returned.levels[0].viewport);

    expect(activeStrategyLevel(reentered).graph).toEqual(inner);
    expect(activeStrategyLevel(reentered).selectedNodeId).toBe('draft');
    expect(activeStrategyLevel(reentered).viewport).toEqual({ x: 35, y: -8, zoom: 1.4 });
  });

  it('keeps a pinned revision on navigation and detaches it only after a semantic edit', () => {
    const pinned: Graph = {
      ...parentGraph(),
      nodes: [{ ...parentGraph().nodes[0], library_definition_id: 'def-1', library_revision_id: 'rev-1' }],
    };
    const session = createStrategySession(pinned, 'planner', { x: 0, y: 0, zoom: 1 });
    const entered = enterStrategy(session, 'planner', session.levels[0].viewport);
    const unchanged = commitActiveStrategyGraph(entered, emptyGraph(), '', { x: 20, y: 5, zoom: 1.2 });
    expect(unchanged.levels[0].graph.nodes[0].library_revision_id).toBe('rev-1');

    const inner = { ...emptyGraph(), nodes: [{ id: 'step', type: 'generate', parameters: {} }] };
    const edited = commitActiveStrategyGraph(entered, inner, 'step', { x: 0, y: 0, zoom: 1 });
    expect(edited.levels[0].graph.nodes[0].library_definition_id).toBeUndefined();
    expect(edited.levels[0].graph.nodes[0].library_revision_id).toBeUndefined();
    expect(edited.levels[0].graph.nodes[0].library_source_revision_id).toBe('rev-1');

    const returned = leaveStrategy(unchanged)!;
    const reopened = enterStrategy(createStrategySession(
      returned.levels[0].graph,
      'planner',
      returned.levels[0].viewport,
      returned.cachedLevels,
    ), 'planner', returned.levels[0].viewport);
    expect(activeStrategyLevel(reopened).viewport).toEqual({ x: 20, y: 5, zoom: 1.2 });
  });

  it('preserves the source hint when a nested revision pin changes with the same public parameters', () => {
    const viewport = { x: 0, y: 0, zoom: 1 };
    const child = { id: 'action', type: 'http', parameters: { endpoint_id: 'endpoint' }, library_revision_id: 'action-1' };
    const strategy = { ...emptyGraph(), nodes: [child] };
    const pinned: Graph = {
      ...emptyGraph(),
      nodes: [{
        id: 'planner', type: 'react_agent', parameters: { strategy_graph: strategy },
        library_definition_id: 'def-1', library_revision_id: 'rev-2', library_source_revision_id: 'rev-1',
      }],
    };
    const session = enterStrategy(createStrategySession(pinned, 'planner', viewport), 'planner', viewport);
    const edited = commitActiveStrategyGraph(session, {
      ...strategy, nodes: [{ ...child, library_revision_id: 'action-2' }],
    }, 'action', viewport);
    const planner = rootStrategyGraph(edited).nodes[0];
    expect(planner.library_revision_id).toBeUndefined();
    expect(planner.library_source_revision_id).toBe('rev-1');
    expect(pinned.nodes[0].library_revision_id).toBe('rev-2');
  });
});
