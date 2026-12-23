import type { Locale } from './uiPreferences';

export type GraphNode = { id: string; type: string; parameters: Record<string, unknown>; library_definition_id?: string; library_revision_id?: string; library_source_revision_id?: string };
export type GraphEdge = { source: string; source_port: string; target: string; target_port: string };
export type Graph = { schema_version: 1; kind: 'query'; result_node?: string; nodes: GraphNode[]; edges: GraphEdge[]; layout: Record<string, { x: number; y: number; reverse?: boolean }> };
export type NodeDefinition = { type: string; label: string; description: string; cost: string; category?: string; category_label?: string; inputs: Record<string, string>; outputs: Record<string, string>; defaults: Record<string, unknown>; optional: boolean; optional_inputs?: string[] };
export type GraphPlanError = { code: string; message: string; node_id: string | null; node_path?: string[] };
export type GraphPlan = { valid: boolean; errors?: GraphPlanError[]; draft?: boolean; graph_hash: string | null; order: string[]; index_id?: string | null; index_refs?: Record<string, string>; requires_index?: boolean; requires_question?: boolean; requires_dense_index: boolean; requires_llm?: boolean; dense_ready: boolean; knowledge_ready: boolean; knowledge_vectors_ready: boolean; knowledge_graph_id: string | null; max_search_queries: number; max_api_calls_estimate: number; can_run: boolean; warnings: string[]; cache_note: string };
export type GraphVersion = { id: string; name: string; created_at: string };

const AGENT_KINDS = new Set(['agent', 'react_agent', 'self_rag', 'reflection_agent', 'agent_loop']);

export function effectiveNodeDefinition<T extends { type?: string; inputs: Record<string, string>; outputs: Record<string, string> }>(
  definition: T,
  parameters: Record<string, unknown>,
): T {
  if (!definition.type || !AGENT_KINDS.has(definition.type)) return definition;
  const fields = Array.isArray(parameters.output_fields) ? parameters.output_fields : [];
  const outputs = { ...definition.outputs };
  const strategyOutputs = parameters.strategy_outputs;
  if (fields.length || (strategyOutputs && typeof strategyOutputs === 'object' && 'data' in strategyOutputs)) {
    outputs.data = 'Data';
  }
  for (const raw of fields) {
    if (!raw || typeof raw !== 'object') continue;
    const field = raw as { name?: unknown; type?: unknown };
    if (typeof field.name === 'string' && typeof field.type === 'string') outputs[field.name] = field.type;
  }
  return { ...definition, outputs: outputs as T['outputs'] };
}

export function compatiblePortTypes(sourceType: string, targetType: string): boolean {
  return sourceType === targetType || targetType === 'Data' &&
    ['Boolean', 'Integer', 'Number', 'String', 'Object', 'Array'].includes(sourceType);
}

export type RevisionPortProblem = { edge: GraphEdge; message: string };

/** Check every preserved edge incident to a node without relying on whole-graph validity. */
export function incompatibleRevisionEdges(
  graph: Graph,
  nodeId: string,
  nextDefinition: NodeDefinition,
  nextParameters: Record<string, unknown>,
  definitions: NodeDefinition[],
): RevisionPortProblem[] {
  const byId = new Map(graph.nodes.map(node => [node.id, node]));
  const byType = new Map(definitions.map(definition => [definition.type, definition]));
  const next = effectiveNodeDefinition(nextDefinition, nextParameters);
  const problems: RevisionPortProblem[] = [];

  for (const edge of graph.edges.filter(item => item.source === nodeId || item.target === nodeId)) {
    const source = byId.get(edge.source);
    const target = byId.get(edge.target);
    const sourceBase = edge.source === nodeId ? next : source ? byType.get(source.type) : undefined;
    const targetBase = edge.target === nodeId ? next : target ? byType.get(target.type) : undefined;
    const sourceDefinition = sourceBase && source
      ? edge.source === nodeId ? sourceBase : effectiveNodeDefinition(sourceBase, source.parameters)
      : undefined;
    const targetDefinition = targetBase && target
      ? edge.target === nodeId ? targetBase : effectiveNodeDefinition(targetBase, target.parameters)
      : undefined;
    const sourceType = sourceDefinition?.outputs[edge.source_port];
    const targetType = targetDefinition?.inputs[edge.target_port];
    if (sourceType && targetType && compatiblePortTypes(sourceType, targetType)) continue;
    const link = `${edge.source}.${edge.source_port} → ${edge.target}.${edge.target_port}`;
    problems.push({
      edge,
      message: `${link}: ${sourceType ?? 'missing output'} → ${targetType ?? 'missing input'}`,
    });
  }
  return problems;
}

export function pipelineOrder(graph: Graph): string[] {
  const seen = new Set<string>(); const result: string[] = [];
  while (seen.size < graph.nodes.length) {
    const ready = graph.nodes.filter(n => !seen.has(n.id) && graph.edges.filter(e => e.target === n.id).every(e => seen.has(e.source)));
    if (!ready.length) { result.push(...graph.nodes.filter(n => !seen.has(n.id)).map(n => n.id)); break; }
    ready.forEach(n => { result.push(n.id); seen.add(n.id); });
  }
  return result;
}
export function arranged(graph: Graph): Graph {
  const order = pipelineOrder(graph); const levels: Record<string, number> = {};
  const rows: Record<number, number> = {}; const layout: Graph['layout'] = {};
  for (const id of order) {
    const level = Math.min(8, Math.max(0, ...graph.edges.filter(e => e.target === id).map(e => (levels[e.source] ?? -1) + 1)));
    levels[id] = level; const row = rows[level] ?? 0; rows[level] = row + 1;
    layout[id] = { x: level * 340, y: row * 340 + 60 };
  }
  return { ...graph, layout };
}
export function uniqueNodeId(graph: Graph, kind: string): string {
  let id = kind, suffix = 2;
  while (graph.nodes.some(n => n.id === id)) id = kind + '_' + suffix++;
  return id;
}
export function duplicateNode(graph: Graph, id: string, activeIndex: string): Graph {
  const source = graph.nodes.find(n => n.id === id); if (!source) return graph;
  const copyId = uniqueNodeId(graph, source.type); const parameters = structuredClone(source.parameters);
  if (source.type === 'index_ref' && !parameters.index_id) parameters.index_id = activeIndex;
  const base = graph.layout[id] ?? { x: 0, y: 0 };
  return { ...graph, nodes: [...graph.nodes.map(n => n.id === id && n.type === 'index_ref' ? { ...n, parameters: { ...parameters } } : n), { ...source, id: copyId, parameters }],
    edges: [...graph.edges, ...graph.edges.filter(e => e.target === id).map(e => ({ ...e, target: copyId }))],
    layout: { ...graph.layout, [copyId]: { x: base.x + 70, y: base.y + 260 } } };
}
export const PASS_THROUGH_KINDS = new Set(['mmr', 'rerank', 'rewrite', 'multi_query', 'hyde']);
const NODE_ID_PATTERN = /^[a-zA-Z0-9_-]{1,80}$/;
const PASS_THROUGH_PORTS: Record<string, { inputs: Record<string, string>; outputs: Record<string, string> }> = {
  rewrite: { inputs: { query: 'Query' }, outputs: { query: 'Query' } },
  multi_query: { inputs: { query: 'Query' }, outputs: { query: 'Query' } },
  hyde: { inputs: { query: 'Query' }, outputs: { query: 'Query' } },
  mmr: { inputs: { evidence: 'Evidence[]' }, outputs: { evidence: 'Evidence[]' } },
  rerank: { inputs: { query: 'Query', evidence: 'Evidence[]' }, outputs: { evidence: 'Evidence[]' } },
};

export function removeNode(graph: Graph, id: string): Graph {
  const layout = { ...graph.layout }; delete layout[id];
  return { ...graph, result_node: graph.result_node === id ? undefined : graph.result_node,
    nodes: graph.nodes.filter(n => n.id !== id), edges: graph.edges.filter(e => e.source !== id && e.target !== id), layout };
}

export function removeNodeWithAutoSplice(graph: Graph, nodeId: string, definitions?: NodeDefinition[]): Graph {
  const target = graph.nodes.find(n => n.id === nodeId);
  if (!target) return graph;
  if (!PASS_THROUGH_KINDS.has(target.type)) return removeNode(graph, nodeId);

  const byId = new Map(graph.nodes.map(n => [n.id, n]));
  const defByType = new Map((definitions ?? []).map(d => [d.type, d]));
    const targetBase = defByType.get(target.type) ?? PASS_THROUGH_PORTS[target.type];
    const targetPorts = targetBase ? effectiveNodeDefinition(targetBase, target.parameters) : undefined;
  const incoming = graph.edges.filter(e => e.target === nodeId);
  const outgoing = graph.edges.filter(e => e.source === nodeId);
  const baseEdges = graph.edges.filter(e => e.source !== nodeId && e.target !== nodeId);
  const occupiedTargets = new Set(baseEdges.map(e => `${e.target}\0${e.target_port}`));
  const spliced: GraphEdge[] = [];

  for (const outEdge of outgoing) {
    const outType = targetPorts?.outputs[outEdge.source_port];
    const match =
      incoming.find(inEdge => inEdge.target_port === outEdge.source_port && (!outType || targetPorts?.inputs[inEdge.target_port] === outType)) ??
      (outType ? incoming.find(inEdge => targetPorts?.inputs[inEdge.target_port] === outType) : undefined);
    if (!match || match.source === outEdge.target) continue;

    const srcNode = byId.get(match.source);
    const dstNode = byId.get(outEdge.target);
    const srcBase = srcNode ? defByType.get(srcNode.type) : undefined;
    const dstBase = dstNode ? defByType.get(dstNode.type) : undefined;
    const srcType = srcNode && srcBase ? effectiveNodeDefinition(srcBase, srcNode.parameters).outputs[match.source_port] : undefined;
    const dstType = dstNode && dstBase ? effectiveNodeDefinition(dstBase, dstNode.parameters).inputs[outEdge.target_port] : undefined;
    if (srcType && dstType && !compatiblePortTypes(srcType, dstType)) continue;

    const targetKey = `${outEdge.target}\0${outEdge.target_port}`;
    if (occupiedTargets.has(targetKey)) continue;
    occupiedTargets.add(targetKey);
    spliced.push({
      source: match.source,
      source_port: match.source_port,
      target: outEdge.target,
      target_port: outEdge.target_port,
    });
  }

  const layout = { ...graph.layout };
  delete layout[nodeId];
  return {
    ...graph,
    result_node: graph.result_node === nodeId ? undefined : graph.result_node,
    nodes: graph.nodes.filter(n => n.id !== nodeId),
    edges: [...baseEdges, ...spliced],
    layout,
  };
}

export function isValidNodeId(id: string): boolean {
  return NODE_ID_PATTERN.test(id);
}

export function renameNodeId(graph: Graph, oldId: string, newId: string, locale: Locale = 'en'): Graph {
  const it = locale === 'it';
  if (!isValidNodeId(newId)) {
    throw new Error(
      it
        ? 'ID nodo non valido: usa 1-80 caratteri tra lettere, numeri, "_" e "-".'
        : 'Invalid node ID: use 1-80 characters (letters, digits, "_", and "-").',
    );
  }
  if (oldId === newId) return graph;
  if (!graph.nodes.some(n => n.id === oldId)) return graph;
  if (graph.nodes.some(n => n.id === newId)) {
    throw new Error(
      it ? `Esiste già un nodo con ID "${newId}".` : `A node with ID "${newId}" already exists.`,
    );
  }

  const layout = { ...graph.layout };
  if (layout[oldId]) {
    layout[newId] = { ...layout[oldId] };
    delete layout[oldId];
  }

  return {
    ...graph,
    result_node: graph.result_node === oldId ? newId : graph.result_node,
    nodes: graph.nodes.map(n => (n.id === oldId ? { ...n, id: newId } : n)),
    edges: graph.edges.map(e => ({
      ...e,
      source: e.source === oldId ? newId : e.source,
      target: e.target === oldId ? newId : e.target,
    })),
    layout,
  };
}

function canonicalizeValue(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonicalizeValue);
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>;
    const sorted: Record<string, unknown> = {};
    for (const key of Object.keys(record).sort()) {
      if (record[key] !== undefined) sorted[key] = canonicalizeValue(record[key]);
    }
    return sorted;
  }
  return value;
}

export function graphSemanticSignature(graph: Graph): string {
  const normalized = normalizeGraph(graph);
  const nodes = [...normalized.nodes]
    .sort((a, b) => a.id.localeCompare(b.id))
    .map(n => ({
      id: n.id,
      type: n.type,
      library_revision_id: n.library_revision_id ?? undefined,
      parameters: canonicalizeValue(n.parameters ?? {}),
    }));
  const edges = [...normalized.edges]
    .map(e => ({ source: e.source, source_port: e.source_port, target: e.target, target_port: e.target_port }))
    .sort((a, b) =>
      a.source.localeCompare(b.source) ||
      a.source_port.localeCompare(b.source_port) ||
      a.target.localeCompare(b.target) ||
      a.target_port.localeCompare(b.target_port),
    );
  return JSON.stringify({
    schema_version: normalized.schema_version,
    kind: normalized.kind,
    result_node: normalized.result_node || null,
    nodes,
    edges,
  });
}

export function graphSignature(graph: Graph): string {
  const normalized = normalizeGraph(graph);
  const layout: Record<string, { x: number; y: number; reverse: boolean }> = {};
  for (const id of Object.keys(normalized.layout ?? {}).sort()) {
    const pos = normalized.layout[id];
    if (pos) {
      layout[id] = {
        x: Math.round((pos.x ?? 0) * 100) / 100,
        y: Math.round((pos.y ?? 0) * 100) / 100,
        reverse: Boolean(pos.reverse),
      };
    }
  }
  return JSON.stringify({
    semantic: graphSemanticSignature(normalized),
    layout,
  });
}

export function isGraphDirty(
  draft: Graph,
  saved: Graph | null,
  options?: { draftName?: string; savedName?: string },
): boolean {
  if (options?.draftName !== undefined && options?.savedName !== undefined && options.draftName !== options.savedName) {
    return true;
  }
  if (!saved) return draft.nodes.length > 0;
  return graphSignature(draft) !== graphSignature(saved);
}
export function normalizeGraph(graph: Graph): Graph {
  const mmr = new Set(graph.nodes.filter(n => n.type === 'mmr').map(n => n.id));
  return { ...graph, edges: graph.edges.filter(e => !(mmr.has(e.target) && e.target_port === 'query')) };
}
export function insertOptional(
  graph: Graph,
  kind: string,
  definition: NodeDefinition,
  locale: Locale = 'en',
): Graph {
  const it = locale === 'it';
  if (graph.nodes.some(n => n.type === kind)) return graph;
  const id = kind;
  const node = { id, type: kind, parameters: { ...definition.defaults } };
  const retrieve = graph.nodes.find(n => ['retrieve', 'graph_retrieve'].includes(n.type));
  const query = graph.nodes.find(n => n.type === 'query');
  const context = graph.nodes.find(n => n.type === 'context');
  if (!retrieve || !query || !context || graph.nodes.filter(n => ['retrieve', 'graph_retrieve'].includes(n.type)).length !== 1 || graph.nodes.filter(n => n.type === 'context').length !== 1) throw new Error(it ? 'Ripristina un template per inserire automaticamente i nodi.' : 'Restore a template to insert nodes automatically.');
  if (kind === 'graph_retrieve') return arranged({ ...graph, nodes: graph.nodes.map(n => n.id === retrieve.id ? { ...n, type: kind, parameters: { ...definition.defaults } } : n) });
  let edges = [...graph.edges];
  if (kind === 'rewrite') {
    const target = graph.nodes.find(n => n.type === 'multi_query') ?? graph.nodes.find(n => n.type === 'hyde') ?? graph.nodes.find(n => n.type === 'graph_agent') ?? retrieve;
    const input = edges.find(e => e.target === target.id && e.target_port === 'query');
    if (!input) throw new Error(it ? 'Collega prima la domanda alla pipeline.' : 'Connect the question to the pipeline first.');
    edges = edges.filter(e => e !== input).map(e => e.source === query.id && e.source_port === 'query' && ['generate', 'rerank'].includes(graph.nodes.find(n => n.id === e.target)?.type ?? '') ? { ...e, source: id } : e);
    edges.push({ ...input, target: id }, { source: id, source_port: 'query', target: target.id, target_port: 'query' });
  } else if (kind === 'graph_agent') {
    if (retrieve.type === 'retrieve') {
      graph = { ...graph, nodes: graph.nodes.map(n => n.id === retrieve.id ? { ...n, type: 'graph_retrieve', parameters: { mode: 'graph', search_mode: 'local', seed_mode: 'lexical', top_k: 10 } } : n) };
    }
    const index = graph.nodes.find(n => n.id === graph.edges.find(e => e.target === retrieve.id && e.target_port === 'index')?.source);
    if (!index) throw new Error(it ? 'Collega un indice a GraphRAG.' : 'Connect an index to GraphRAG.');
    const input = edges.find(e => e.target === retrieve.id && e.target_port === 'query');
    if (!input) throw new Error(it ? 'Collega prima la query di GraphRAG.' : 'Connect the GraphRAG query first.');
    edges = edges.filter(e => e !== input);
    edges.push({ ...input, target: id }, { source: index.id, source_port: 'index', target: id, target_port: 'index' }, { source: id, source_port: 'query', target: retrieve.id, target_port: 'query' }, { source: id, source_port: 'plan', target: retrieve.id, target_port: 'plan' });
  } else if (['multi_query', 'hyde'].includes(kind)) {
    const target = kind === 'multi_query' ? graph.nodes.find(n => n.type === 'hyde') ?? graph.nodes.find(n => n.type === 'graph_agent') ?? retrieve : graph.nodes.find(n => n.type === 'graph_agent') ?? retrieve;
    const input = edges.find(e => e.target === target.id && e.target_port === 'query');
    if (!input) throw new Error(it ? 'Collega prima l’ingresso query del retrieval.' : 'Connect the retrieval query input first.');
    edges = edges.filter(e => e !== input);
    edges.push({ ...input, target: id }, { source: id, source_port: 'query', target: target.id, target_port: 'query' });
  } else {
    const input = edges.find(e => e.target === context.id && e.target_port === 'evidence');
    if (!input) throw new Error(it ? 'Collega prima le evidenze al contesto.' : 'Connect evidence to the context node first.');
    edges = edges.filter(e => e !== input);
    edges.push({ ...input, target: id }, { source: id, source_port: 'evidence', target: context.id, target_port: 'evidence' });
    if (kind === 'rerank') {
      const answer = graph.nodes.find(n => n.type === 'generate');
      const answerQuery = graph.edges.find(e => e.target === answer?.id && e.target_port === 'query');
      edges.push({ source: answerQuery?.source ?? query.id, source_port: answerQuery?.source_port ?? 'query', target: id, target_port: 'query' });
    }
  }
  return arranged({ ...graph, nodes: [...graph.nodes, node], edges });
}

export function removeOptional(graph: Graph, id: string): Graph {
  const node = graph.nodes.find(n => n.id === id);
  if (node?.type === 'graph_retrieve' && graph.nodes.some(n => n.type === 'graph_agent')) return removeOptional(removeOptional(graph, graph.nodes.find(n => n.type === 'graph_agent')!.id), id);
  if (node?.type === 'graph_retrieve') return arranged({ ...graph, nodes: graph.nodes.map(n => n.id === id ? { ...n, type: 'retrieve', parameters: { mode: 'bm25', top_k: 20, candidate_k: 20, rrf_k: 60 } } : n) });
  if (!node || !['rewrite', 'multi_query', 'hyde', 'graph_agent', 'mmr', 'rerank'].includes(node.type)) return graph;
  const port = ['rewrite', 'multi_query', 'hyde', 'graph_agent'].includes(node.type) ? 'query' : 'evidence';
  const input = graph.edges.find(e => e.target === id && e.target_port === port);
  const outputs = graph.edges.filter(e => e.source === id && e.source_port === port);
  const edges = graph.edges.filter(e => e.source !== id && e.target !== id);
  if (input) outputs.forEach(e => edges.push({ ...e, source: input.source, source_port: input.source_port }));
  return arranged({ ...graph, nodes: graph.nodes.filter(n => n.id !== id), edges });
}

export function swapPostprocessors(graph: Graph, selectedId?: string): Graph {
  const pair = graph.edges.find(e => e.source_port === 'evidence' && e.target_port === 'evidence'
    && (!selectedId || e.source === selectedId || e.target === selectedId)
    && ['mmr', 'rerank'].includes(graph.nodes.find(n => n.id === e.source)?.type ?? '')
    && ['mmr', 'rerank'].includes(graph.nodes.find(n => n.id === e.target)?.type ?? '')
    && graph.nodes.find(n => n.id === e.source)?.type !== graph.nodes.find(n => n.id === e.target)?.type);
  if (!pair) return graph;
  const entering = graph.edges.filter(e => e.target === pair.source && e.target_port === 'evidence');
  const leaving = graph.edges.filter(e => e.source === pair.target && e.source_port === 'evidence');
  if (entering.length !== 1 || !leaving.length || graph.edges.filter(e => e.source === pair.source && e.source_port === 'evidence').length !== 1) return graph;
  const replaced = new Set([pair, entering[0], ...leaving]);
  const edges = graph.edges.filter(e => !replaced.has(e));
  edges.push({ ...entering[0], target: pair.target }, { ...pair, source: pair.target, target: pair.source }, ...leaving.map(e => ({ ...e, source: pair.source })));
  return arranged({ ...graph, edges });
}

export function insertQuestionNode(
  graph: Graph,
  definitions: NodeDefinition[],
  fallbackPosition: { x: number; y: number } = { x: 120, y: 120 },
): { graph: Graph; nodeId: string; created: boolean; connectedTargets: string[] } {
  const existing = graph.nodes.find(n => n.type === 'query');
  const created = !existing;
  const nodeId = existing ? existing.id : uniqueNodeId(graph, 'query');
  const queryDef = definitions.find(d => d.type === 'query');
  const parameters = queryDef ? structuredClone(queryDef.defaults) : {};

  const defByType = new Map(definitions.map(d => [d.type, d]));
  const occupiedQueryTargets = new Set(
    graph.edges.filter(e => e.target_port === 'query').map(e => e.target),
  );
  const connectedTargets = graph.nodes
    .filter(n => {
      if (n.id === nodeId || n.type === 'query' || occupiedQueryTargets.has(n.id)) return false;
      const def = defByType.get(n.type);
      if (!def) return false;
      if (effectiveNodeDefinition(def, n.parameters).inputs.query !== 'Query') return false;
      if (n.type === 'python' || n.type === 'http') {
        const bindings = n.parameters.bindings;
        if (!bindings || typeof bindings !== 'object') return false;
        return Object.values(bindings as Record<string, unknown>).some(
          b => Boolean(b && typeof b === 'object' && (b as { port?: unknown }).port === 'query'),
        );
      }
      return true;
    })
    .map(n => n.id);

  const newEdges: GraphEdge[] = connectedTargets.map(target => ({
    source: nodeId,
    source_port: 'query',
    target,
    target_port: 'query',
  }));

  let nextLayout = graph.layout;
  if (created) {
    let anchor: { x: number; y: number } | undefined;
    for (const target of connectedTargets) {
      const pos = graph.layout[target];
      if (!pos) continue;
      if (!anchor || pos.x < anchor.x || (pos.x === anchor.x && pos.y < anchor.y)) {
        anchor = pos;
      }
    }
    const position = anchor
      ? { x: Math.round(anchor.x - 320), y: Math.round(anchor.y) }
      : { x: Math.round(fallbackPosition.x), y: Math.round(fallbackPosition.y) };
    nextLayout = { ...graph.layout, [nodeId]: position };
  }

  const nextGraph: Graph = {
    ...graph,
    nodes: created ? [...graph.nodes, { id: nodeId, type: 'query', parameters }] : graph.nodes,
    edges: newEdges.length ? [...graph.edges, ...newEdges] : graph.edges,
    layout: nextLayout,
  };

  return { graph: nextGraph, nodeId, created, connectedTargets };
}
