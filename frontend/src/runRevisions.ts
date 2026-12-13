import type { Graph, GraphNode } from './graphTypes';
import type { NodeRevisionRef, NodeRevisionSnapshot, WorkspaceDependency } from './types';
import { splitStrategyTracePath } from './strategyNavigation';

export type NodeRevisionDiff = {
  key: string;
  status: 'added' | 'removed' | 'changed';
  runA: NodeRevisionSnapshot | null;
  runB: NodeRevisionSnapshot | null;
};

export type WorkspaceDependencyDiff = {
  key: string;
  nodePath: string;
  status: 'added' | 'removed' | 'changed';
  before: string | null;
  after: string | null;
  name: string;
};

export function diffWorkspaceDependencies(
  dependenciesA: WorkspaceDependency[] = [],
  dependenciesB: WorkspaceDependency[] = [],
): WorkspaceDependencyDiff[] {
  const keyOf = (item: WorkspaceDependency) => {
    const path = item.node_path.join('/');
    return item.kind === 'http_endpoint' ? path : `${path}:${item.kind}:${item.resource_id}`;
  };
  const a = new Map(dependenciesA.map(item => [keyOf(item), item]));
  const b = new Map(dependenciesB.map(item => [keyOf(item), item]));
  return [...new Set([...a.keys(), ...b.keys()])].sort().flatMap<WorkspaceDependencyDiff>(key => {
    const before = a.get(key);
    const after = b.get(key);
    const dependency = after ?? before;
    if (!dependency || (before?.config_hash === after?.config_hash && before?.resource_id === after?.resource_id)) return [];
    return [{
      key,
      nodePath: dependency.node_path.join('/'),
      status: !before ? 'added' : !after ? 'removed' : 'changed',
      before: before?.config_hash ?? null,
      after: after?.config_hash ?? null,
      name: dependency.name,
    }];
  });
}

export function nodeRevisionKey(revision: Pick<NodeRevisionRef, 'node_path' | 'node_id'>): string {
  const path = revision.node_path.at(-1) === revision.node_id
    ? revision.node_path
    : [...revision.node_path, revision.node_id];
  return path.join('/');
}

export function repeatExitSummary(
  diagnostics: Record<string, unknown> | undefined,
  locale: 'it' | 'en' = 'en',
): string | null {
  if (!diagnostics) return null;
  const reason = diagnostics.exit_reason;
  if (reason !== 'condition' && reason !== 'limit_last_result') return null;
  const iterations = typeof diagnostics.iterations === 'number' && diagnostics.iterations > 0
    ? diagnostics.iterations
    : null;
  const text = reason === 'condition'
    ? locale === 'it' ? 'terminato dalla condizione' : 'stopped by condition'
    : locale === 'it' ? 'ultimo risultato al limite' : 'last result at iteration limit';
  if (iterations === null) return text;
  return locale === 'it'
    ? `${text} · ${iterations} ${iterations === 1 ? 'iterazione' : 'iterazioni'}`
    : `${text} · ${iterations} ${iterations === 1 ? 'iteration' : 'iterations'}`;
}

function revisionSignature(revision: NodeRevisionSnapshot): string {
  const dependencies = [...(revision.dependencies ?? [])]
    .map(item => `${nodeRevisionKey(item)}:${item.revision_id}:${item.config_hash}`)
    .sort();
  return JSON.stringify([revision.definition_id, revision.revision_id, revision.config_hash, dependencies]);
}

export function diffNodeRevisions(
  revisionsA: NodeRevisionSnapshot[] = [],
  revisionsB: NodeRevisionSnapshot[] = [],
): NodeRevisionDiff[] {
  const a = new Map(revisionsA.map(item => [nodeRevisionKey(item), item]));
  const b = new Map(revisionsB.map(item => [nodeRevisionKey(item), item]));
  const keys = [...new Set([...a.keys(), ...b.keys()])].sort();
  return keys.flatMap<NodeRevisionDiff>(key => {
    const runA = a.get(key) ?? null;
    const runB = b.get(key) ?? null;
    if (!runA) return [{ key, status: 'added' as const, runA: null, runB }];
    if (!runB) return [{ key, status: 'removed' as const, runA, runB: null }];
    if (revisionSignature(runA) === revisionSignature(runB)) return [];
    return [{ key, status: 'changed' as const, runA, runB }];
  });
}

export function resolveRunGraphNode(graph: Graph | undefined, nodePath: string[], configurationPath?: string[]): GraphNode | null {
  if (!graph || !nodePath.length) return null;
  const ownerIds = configurationPath?.slice(0, -1) ?? splitStrategyTracePath(graph, nodePath).ownerIds;
  let current = graph;
  for (const ownerId of ownerIds) {
    const owner = current.nodes.find(node => node.id === ownerId);
    if (!owner) return null;
    const field = owner.type === 'repeat' ? 'body_graph' : 'strategy_graph';
    const nested = owner.parameters?.[field];
    if (!nested || typeof nested !== 'object') return null;
    current = nested as Graph;
  }
  const leafId = (configurationPath ?? nodePath).at(-1);
  return current.nodes.find(node => node.id === leafId) ?? null;
}

const sensitiveKey = /(secret|password|token|api[_-]?key|authorization|credential|headers?)/i;

export function redactRunConfig(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(redactRunConfig);
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [
      key,
      sensitiveKey.test(key) ? '[REDACTED]' : redactRunConfig(item),
    ]));
  }
  if (typeof value === 'string') {
    return value.replace(/(https?:\/\/)[^/@\s:]+:[^/@\s]+@/gi, '$1[REDACTED]@');
  }
  return value;
}
