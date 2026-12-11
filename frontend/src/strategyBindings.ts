import { compatiblePortTypes, effectiveNodeDefinition } from './graphTypes';
import type { Graph, NodeDefinition } from './graphTypes';

export type StrategyEndpoint = { node_id: string; port: string };
export type StrategyBindingOption = { nodeId: string; port: string; type: string };
export type StrategyBindingIssue = {
  kind: 'missing-input' | 'missing-output' | 'unknown-input' | 'unknown-output' | 'incompatible-input' | 'incompatible-output';
  name: string;
};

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
