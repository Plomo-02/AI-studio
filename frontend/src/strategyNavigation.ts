import type { Graph, GraphNode, NodeDefinition } from './graphTypes';
import { graphSemanticSignature } from './graphTypes';
import type { Locale } from './uiPreferences';

export type GraphViewport = { x: number; y: number; zoom: number };
export type StrategyEditorLevel = {
  ownerNodeId: string | null;
  graph: Graph;
  selectedNodeId: string;
  viewport: GraphViewport;
};
export type StrategyEditorSession = {
  levels: StrategyEditorLevel[];
  cachedLevels: Record<string, Pick<StrategyEditorLevel, 'selectedNodeId' | 'viewport'>>;
};

const emptyGraph = (): Graph => ({ schema_version: 1, kind: 'query', nodes: [], edges: [], layout: {} });
const defaultViewport = (): GraphViewport => ({ x: 0, y: 0, zoom: 1 });
const agentKinds = new Set(['agent', 'react_agent', 'self_rag', 'reflection_agent', 'agent_loop']);
const strategyOwnerKinds = new Set([...agentKinds, 'repeat']);

export function createStrategySession(
  graph: Graph,
  selectedNodeId: string,
  viewport: GraphViewport,
  cachedLevels: StrategyEditorSession['cachedLevels'] = {},
): StrategyEditorSession {
  return {
    levels: [{ ownerNodeId: null, graph, selectedNodeId, viewport }],
    cachedLevels,
  };
}

export function activeStrategyLevel(session: StrategyEditorSession, locale: Locale = 'en'): StrategyEditorLevel {
  const active = session.levels.at(-1);
  if (!active) {
    throw new Error(
      locale === 'it'
        ? 'La strategia non ha un livello attivo.'
        : 'The strategy has no active level.',
    );
  }
  return active;
}

export function activeStrategyOwner(session: StrategyEditorSession | null): GraphNode | undefined {
  const ownerId = session?.levels.at(-1)?.ownerNodeId;
  return session?.levels.at(-2)?.graph.nodes.find(node => node.id === ownerId);
}

export function detachLibraryRevision(node: GraphNode): GraphNode {
  const local = { ...node };
  if (!local.library_source_revision_id && local.library_revision_id) {
    local.library_source_revision_id = local.library_revision_id;
  }
  delete local.library_definition_id;
  delete local.library_revision_id;
  return local;
}

export function rootStrategyGraph(session: StrategyEditorSession): Graph {
  return session.levels[0]?.graph ?? emptyGraph();
}

export function strategyHistoryKey(session: StrategyEditorSession | null): string {
  if (!session || session.levels.length <= 1) return 'root';
  return `strategy:${session.levels.slice(1).map(level => level.ownerNodeId ?? '').join('/')}`;
}

function nestedGraph(node: GraphNode, locale: Locale = 'en'): Graph {
  const it = locale === 'it';
  const field = node.type === 'repeat' ? 'body_graph' : 'strategy_graph';
  const graph = node.parameters?.[field];
  if (graph === undefined || graph === null) return emptyGraph();
  if (!graph || typeof graph !== 'object') {
    throw new Error(
      it
        ? 'La strategia salvata non è un Flowgraph valido.'
        : 'The saved strategy is not a valid Flowgraph.',
    );
  }
  const candidate = graph as Partial<Graph>;
  const layout = candidate.layout ?? {};
  if (
    candidate.schema_version !== 1 || candidate.kind !== 'query' ||
    !Array.isArray(candidate.nodes) || !Array.isArray(candidate.edges) ||
    !layout || typeof layout !== 'object' || Array.isArray(layout)
  ) {
    throw new Error(
      it
        ? 'La strategia salvata non è un Flowgraph valido.'
        : 'The saved strategy is not a valid Flowgraph.',
    );
  }
  return {
    ...candidate,
    nodes: candidate.nodes.map(node => ({ ...node, parameters: node.parameters ?? {} })),
    layout,
  } as Graph;
}

function levelKey(levels: StrategyEditorLevel[], ownerNodeId: string): string {
  return ['root', ...levels.slice(1).map(level => level.ownerNodeId ?? ''), ownerNodeId].join('/');
}

export function enterStrategy(
  session: StrategyEditorSession,
  ownerNodeId: string,
  viewport: GraphViewport,
  locale: Locale = 'en',
): StrategyEditorSession {
  const current = activeStrategyLevel(session, locale);
  const owner = current.graph.nodes.find(node => node.id === ownerNodeId);
  if (!owner || !strategyOwnerKinds.has(owner.type)) {
    throw new Error(
      locale === 'it'
        ? 'Il nodo selezionato non supporta una strategia interna.'
        : 'The selected node does not support an inner strategy.',
    );
  }
  const parentLevels = session.levels.map((level, index) => index === session.levels.length - 1
    ? { ...level, selectedNodeId: ownerNodeId, viewport }
    : level);
  const key = levelKey(parentLevels, ownerNodeId);
  const cached = session.cachedLevels[key];
  return {
    levels: [
      ...parentLevels,
      {
        ownerNodeId,
        graph: nestedGraph(owner, locale),
        selectedNodeId: cached?.selectedNodeId ?? '',
        viewport: cached?.viewport ?? defaultViewport(),
      },
    ],
    cachedLevels: session.cachedLevels,
  };
}

export function commitActiveStrategyGraph(
  session: StrategyEditorSession,
  graph: Graph,
  selectedNodeId: string,
  viewport: GraphViewport,
): StrategyEditorSession {
  const levels = session.levels.map((level, index) => index === session.levels.length - 1
    ? { ...level, graph, selectedNodeId, viewport }
    : { ...level });
  for (let index = levels.length - 1; index > 0; index -= 1) {
    const child = levels[index];
    const parent = levels[index - 1];
    if (!child.ownerNodeId) continue;
    parent.graph = {
      ...parent.graph,
      nodes: parent.graph.nodes.map(node => {
        if (node.id !== child.ownerNodeId) return node;
        const field = node.type === 'repeat' ? 'body_graph' : 'strategy_graph';
        const existing = node.parameters[field] as Graph | undefined;
        const changed = existing
          ? graphSemanticSignature(existing) !== graphSemanticSignature(child.graph)
          : child.graph.nodes.length > 0 || child.graph.edges.length > 0;
        const parameters = { ...node.parameters };
        if (existing || child.graph.nodes.length || child.graph.edges.length) parameters[field] = child.graph;
        const updated = { ...node, parameters };
        return changed ? detachLibraryRevision(updated) : updated;
      }),
    };
  }
  return { ...session, levels };
}

export function leaveStrategy(session: StrategyEditorSession): StrategyEditorSession | null {
  if (session.levels.length <= 1) return null;
  const active = activeStrategyLevel(session);
  const key = levelKey(session.levels.slice(0, -1), active.ownerNodeId ?? '');
  return {
    levels: session.levels.slice(0, -1),
    cachedLevels: {
      ...session.cachedLevels,
      [key]: { selectedNodeId: active.selectedNodeId, viewport: active.viewport },
    },
  };
}

export function strategyBreadcrumbs(
  session: StrategyEditorSession,
  labels: Record<string, string> = {},
): { level: number; ownerNodeId: string | null; label: string }[] {
  return session.levels.map((level, index) => ({
    level: index,
    ownerNodeId: level.ownerNodeId,
    label: level.ownerNodeId
      ? labels[level.ownerNodeId] ?? level.ownerNodeId
      : 'Flowgraph',
  }));
}

export function visibleNodeDefinitions(definitions: NodeDefinition[], insideStrategy: boolean): NodeDefinition[] {
  return insideStrategy ? definitions : definitions.filter(definition => !['condition', 'repeat'].includes(definition.type));
}

export function splitStrategyTracePath(root: Graph, path: string[], configurationPath?: string[]): {
  ownerIds: string[];
  artifactScopes: string[];
  iteration: string | null;
} {
  const ownerIds: string[] = [];
  const artifactScopes: string[] = [];
  let graph = root;
  const hasIterationScopes = !configurationPath || path.length > configurationPath.length;
  let expectsIteration = false;
  let iteration: string | null = null;
  for (const [index, segment] of path.slice(0, -1).entries()) {
    const next = path[index + 1];
    if (expectsIteration && hasIterationScopes && /^iteration-[1-8]$/.test(segment) &&
        (configurationPath ? next === configurationPath[ownerIds.length] : graph.nodes.some(node => node.id === next))) {
      artifactScopes.push(segment);
      iteration = segment;
      expectsIteration = false;
      continue;
    }
    if (configurationPath && segment !== configurationPath[ownerIds.length]) break;
    const owner = graph.nodes.find(node => node.id === segment);
    if (!owner || !strategyOwnerKinds.has(owner.type)) break;
    ownerIds.push(segment);
    artifactScopes.push(segment);
    expectsIteration = owner.type === 'repeat';
    graph = nestedGraph(owner);
  }
  return { ownerIds, artifactScopes, iteration };
}
