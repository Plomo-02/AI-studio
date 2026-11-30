export type GraphNode = { id: string; type: string; parameters: Record<string, unknown> };
export type GraphEdge = { source: string; source_port: string; target: string; target_port: string };
export type Graph = { schema_version: 1; kind: 'query'; result_node?: string; nodes: GraphNode[]; edges: GraphEdge[]; layout: Record<string, { x: number; y: number; reverse?: boolean }> };
export type NodeDefinition = { type: string; label: string; description: string; cost: string; category?: string; category_label?: string; inputs: Record<string, string>; outputs: Record<string, string>; defaults: Record<string, unknown>; optional: boolean; optional_inputs?: string[] };
export type GraphPlan = { valid: boolean; graph_hash: string; order: string[]; index_refs?: Record<string, string>; requires_dense_index: boolean; requires_llm?: boolean; dense_ready: boolean; knowledge_ready: boolean; knowledge_vectors_ready: boolean; knowledge_graph_id: string | null; max_search_queries: number; max_api_calls_estimate: number; can_run: boolean; warnings: string[]; cache_note: string };
export type GraphVersion = { id: string; name: string; created_at: string };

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
export function removeNode(graph: Graph, id: string): Graph {
  const layout = { ...graph.layout }; delete layout[id];
  return { ...graph, result_node: graph.result_node === id ? undefined : graph.result_node,
    nodes: graph.nodes.filter(n => n.id !== id), edges: graph.edges.filter(e => e.source !== id && e.target !== id), layout };
}
export function normalizeGraph(graph: Graph): Graph {
  const mmr = new Set(graph.nodes.filter(n => n.type === 'mmr').map(n => n.id));
  return { ...graph, edges: graph.edges.filter(e => !(mmr.has(e.target) && e.target_port === 'query')) };
}
export function insertOptional(graph: Graph, kind: string, definition: NodeDefinition): Graph {
  if (graph.nodes.some(n => n.type === kind)) return graph;
  const id = kind;
  const node = { id, type: kind, parameters: { ...definition.defaults } };
  const retrieve = graph.nodes.find(n => ['retrieve', 'graph_retrieve'].includes(n.type));
  const query = graph.nodes.find(n => n.type === 'query');
  const context = graph.nodes.find(n => n.type === 'context');
  if (!retrieve || !query || !context || graph.nodes.filter(n => ['retrieve', 'graph_retrieve'].includes(n.type)).length !== 1 || graph.nodes.filter(n => n.type === 'context').length !== 1) throw new Error('Ripristina un template per inserire automaticamente i nodi.');
  if (kind === 'graph_retrieve') return arranged({ ...graph, nodes: graph.nodes.map(n => n.id === retrieve.id ? { ...n, type: kind, parameters: { ...definition.defaults } } : n) });
  let edges = [...graph.edges];
  if (kind === 'rewrite') {
    const target = graph.nodes.find(n => n.type === 'multi_query') ?? graph.nodes.find(n => n.type === 'hyde') ?? graph.nodes.find(n => n.type === 'graph_agent') ?? retrieve;
    const input = edges.find(e => e.target === target.id && e.target_port === 'query');
    if (!input) throw new Error('Collega prima la domanda alla pipeline.');
    edges = edges.filter(e => e !== input).map(e => e.source === query.id && e.source_port === 'query' && ['generate', 'rerank'].includes(graph.nodes.find(n => n.id === e.target)?.type ?? '') ? { ...e, source: id } : e);
    edges.push({ ...input, target: id }, { source: id, source_port: 'query', target: target.id, target_port: 'query' });
  } else if (kind === 'graph_agent') {
    if (retrieve.type === 'retrieve') {
      graph = { ...graph, nodes: graph.nodes.map(n => n.id === retrieve.id ? { ...n, type: 'graph_retrieve', parameters: { mode: 'graph', search_mode: 'local', seed_mode: 'lexical', top_k: 10 } } : n) };
    }
    const index = graph.nodes.find(n => n.id === graph.edges.find(e => e.target === retrieve.id && e.target_port === 'index')?.source);
    if (!index) throw new Error('Collega un indice a GraphRAG.');
    const input = edges.find(e => e.target === retrieve.id && e.target_port === 'query');
    if (!input) throw new Error('Collega prima la query di GraphRAG.');
    edges = edges.filter(e => e !== input);
    edges.push({ ...input, target: id }, { source: index.id, source_port: 'index', target: id, target_port: 'index' }, { source: id, source_port: 'query', target: retrieve.id, target_port: 'query' }, { source: id, source_port: 'plan', target: retrieve.id, target_port: 'plan' });
  } else if (['multi_query', 'hyde'].includes(kind)) {
    const target = kind === 'multi_query' ? graph.nodes.find(n => n.type === 'hyde') ?? graph.nodes.find(n => n.type === 'graph_agent') ?? retrieve : graph.nodes.find(n => n.type === 'graph_agent') ?? retrieve;
    const input = edges.find(e => e.target === target.id && e.target_port === 'query');
    if (!input) throw new Error('Collega prima l’ingresso query del retrieval.');
    edges = edges.filter(e => e !== input);
    edges.push({ ...input, target: id }, { source: id, source_port: 'query', target: target.id, target_port: 'query' });
  } else {
    const input = edges.find(e => e.target === context.id && e.target_port === 'evidence');
    if (!input) throw new Error('Collega prima le evidenze al contesto.');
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
