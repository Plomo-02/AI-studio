import { compatiblePortTypes, effectiveNodeDefinition } from './graphTypes';
import type { Graph, GraphNode, NodeDefinition } from './graphTypes';

export type StrategyEndpoint = { node_id: string; port: string };
export type StrategyBindingOption = { nodeId: string; port: string; type: string };
export type StrategyBindingIssue = {
  kind: 'missing-input' | 'missing-output' | 'unknown-input' | 'unknown-output' | 'incompatible-input' | 'incompatible-output';
  name: string;
};

type StrategyInterfaceBinding = {
  direction: 'input' | 'output';
  name: string;
  endpoint: StrategyEndpoint;
  type?: string;
};

function parseStrategyEndpoint(value: unknown): StrategyEndpoint | undefined {
  if (!value || typeof value !== 'object') return undefined;
  const { node_id, port } = value as { node_id?: unknown; port?: unknown };
  if (typeof node_id === 'string' && typeof port === 'string') return { node_id, port };
  return undefined;
}

function strategyInterfaceBindings(owner: GraphNode): StrategyInterfaceBinding[] {
  const repeat = owner.type === 'repeat';
  const maps = {
    input: repeat ? 'inputs' : 'strategy_inputs',
    output: repeat ? 'outputs' : 'strategy_outputs',
  } as const;
  const bindings: StrategyInterfaceBinding[] = [];
  for (const direction of ['input', 'output'] as const) {
    const map = owner.parameters[maps[direction]];
    if (!map || typeof map !== 'object' || Array.isArray(map)) continue;
    for (const [name, value] of Object.entries(map)) {
      const endpoint = parseStrategyEndpoint(value);
      if (endpoint) bindings.push({ direction, name, endpoint });
    }
  }
  if (repeat) {
    for (const [name, direction, type] of [
      ['state_input', 'input', 'Data'],
      ['state_output', 'output', 'Data'],
      ['continue_output', 'output', 'Boolean'],
    ] as const) {
      const endpoint = parseStrategyEndpoint(owner.parameters[name]);
      if (endpoint) bindings.push({ direction, name, type, endpoint });
    }
  }
  return bindings;
}

export function strategyOwnerInputPorts(owner: GraphNode | undefined): Set<string> {
  const bindings = owner ? strategyInterfaceBindings(owner) : [];
  return new Set(bindings.filter(binding => binding.direction === 'input')
    .map(({ endpoint }) => `${endpoint.node_id}.${endpoint.port}`));
}

export function incompatibleRevisionBindings(
  owner: GraphNode,
  candidate: GraphNode,
  definitions: NodeDefinition[],
): string[] {
  const ownerBase = definitions.find(definition => definition.type === owner.type);
  const candidateBase = definitions.find(definition => definition.type === candidate.type);
  const outer = ownerBase && effectiveNodeDefinition(ownerBase, owner.parameters);
  const inner = candidateBase && effectiveNodeDefinition(candidateBase, candidate.parameters);
  const problems: string[] = [];
  for (const { direction, name, endpoint, type } of strategyInterfaceBindings(owner)) {
    if (endpoint.node_id !== candidate.id) continue;
    const ports = direction === 'input' ? 'inputs' : 'outputs';
    const outerType = type ?? outer?.[ports][name];
    const innerType = inner?.[ports][endpoint.port];
    const outerLink = `${owner.id}.${name} (${outerType ?? 'missing port'})`;
    const innerLink = `${candidate.id}.${endpoint.port} (${innerType ?? 'missing port'})`;
    const [sourceType, targetType] = direction === 'input' ? [outerType, innerType] : [innerType, outerType];
    if (sourceType && targetType && compatiblePortTypes(sourceType, targetType)) continue;
    problems.push(direction === 'input' ? `${outerLink} → ${innerLink}` : `${innerLink} → ${outerLink}`);
  }
  return problems;
}

export function unboundRequiredInnerInputs(
  graph: Graph,
  definitions: NodeDefinition[],
  inputs: Record<string, StrategyEndpoint>,
): StrategyEndpoint[] {
  const boundTargets = new Set(Object.values(inputs).map(endpoint => `${endpoint.node_id}\u0000${endpoint.port}`));
  return graph.nodes.flatMap(node => {
    const definition = definitions.find(item => item.type === node.type);
    if (!definition) return [];
    const connected = new Set(graph.edges.filter(edge => edge.target === node.id).map(edge => edge.target_port));
    return Object.entries(definition.inputs)
      .filter(([port]) => !(definition.optional_inputs ?? []).includes(port))
      .filter(([port]) => !connected.has(port) && !boundTargets.has(`${node.id}\u0000${port}`))
      .map(([port]) => ({ node_id: node.id, port }));
  });
}

export function strategyBindingOptions(
  direction: 'input' | 'output',
  _outerPort: string,
  outerType: string,
  graph: Graph,
  definitions: NodeDefinition[],
): StrategyBindingOption[] {
  return graph.nodes.flatMap(node => {
    const base = definitions.find(definition => definition.type === node.type);
    if (!base) return [];
    const ports = effectiveNodeDefinition(base, node.parameters)[direction === 'input' ? 'inputs' : 'outputs'];
    return Object.entries(ports)
      .filter(([port]) => direction !== 'input' || !graph.edges.some(edge => edge.target === node.id && edge.target_port === port))
      .filter(([, type]) => direction === 'input'
        ? compatiblePortTypes(outerType, type)
        : compatiblePortTypes(type, outerType))
      .map(([port, type]) => ({ nodeId: node.id, port, type }));
  });
}

export function findBindingIssues({
  graph,
  definitions,
  outerInputs,
  outerOutputs,
  inputs,
  outputs,
  requiredInputs = [],
  requiredOutputs = Object.keys(outerOutputs).filter(name => !['query', 'evidence', 'data'].includes(name)),
}: {
  graph: Graph;
  definitions: NodeDefinition[];
  outerInputs: Record<string, string>;
  outerOutputs: Record<string, string>;
  inputs: Record<string, StrategyEndpoint>;
  outputs: Record<string, StrategyEndpoint>;
  requiredInputs?: string[];
  requiredOutputs?: string[];
}): StrategyBindingIssue[] {
  const issues: StrategyBindingIssue[] = [];
  for (const name of new Set([...requiredInputs, ...Object.keys(inputs)])) {
    const type = outerInputs[name];
    if (!type) continue;
    const binding = inputs[name];
    if (!binding) {
      if (requiredInputs.includes(name)) issues.push({ kind: 'missing-input', name });
      continue;
    }
    const node = graph.nodes.find(candidate => candidate.id === binding.node_id);
    const definition = node && definitions.find(candidate => candidate.type === node.type);
    const actualType = node && definition && effectiveNodeDefinition(definition, node.parameters).inputs[binding.port];
    if (!actualType) issues.push({ kind: 'unknown-input', name });
    else if (!compatiblePortTypes(type, actualType)) issues.push({ kind: 'incompatible-input', name });
  }
  for (const name of new Set([...requiredOutputs, ...Object.keys(outputs)])) {
    const binding = outputs[name];
    if (!binding) {
      if (requiredOutputs.includes(name)) issues.push({ kind: 'missing-output', name });
      continue;
    }
    const node = graph.nodes.find(candidate => candidate.id === binding.node_id);
    const definition = node && definitions.find(candidate => candidate.type === node.type);
    const actualType = node && definition && effectiveNodeDefinition(definition, node.parameters).outputs[binding.port];
    if (!actualType) issues.push({ kind: 'unknown-output', name });
    else if (!compatiblePortTypes(actualType, outerOutputs[name] ?? '')) issues.push({ kind: 'incompatible-output', name });
  }
  return issues;
}
