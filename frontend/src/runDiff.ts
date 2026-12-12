import type { GraphEdge, GraphNode } from './graphTypes';
import type { Hit, Run } from './types';
import type { Locale } from './uiPreferences';

export type TopLevelDiff = {
  key: string;
  label: string;
  valueA: unknown;
  valueB: unknown;
};

export type NodeParamChange = {
  key: string;
  valueA: unknown;
  valueB: unknown;
};

export type NodeParamDiff = {
  nodeId: string;
  typeA: string;
  typeB: string;
  typeChanged: boolean;
  params: NodeParamChange[];
};

export type RunConfigDiff = {
  topLevel: TopLevelDiff[];
  addedNodes: GraphNode[];
  removedNodes: GraphNode[];
  modifiedNodes: NodeParamDiff[];
  addedEdges: GraphEdge[];
  removedEdges: GraphEdge[];
  hasChanges: boolean;
};

export type ChunkComparisonEntry = {
  chunkId: string;
  status: 'shared' | 'only_a' | 'only_b';
  hitA: Hit | null;
  hitB: Hit | null;
  rankA: number | null;
  rankB: number | null;
  scoreDelta: number | null;
  rankDelta: number | null;
};

export type RunChunksDiff = {
  shared: ChunkComparisonEntry[];
  onlyA: ChunkComparisonEntry[];
  onlyB: ChunkComparisonEntry[];
  sharedIds: string[];
  onlyAIds: string[];
  onlyBIds: string[];
  entriesById: Record<string, ChunkComparisonEntry>;
};

export type MetricDirection = 'higher_better' | 'lower_better' | 'neutral';

export type MetricDeltaKey =
  | 'duration_ms'
  | 'total_tokens'
  | 'cost_reported_usd'
  | 'recall_at_5'
  | 'precision_at_5'
  | 'mrr'
  | 'ndcg_at_5'
  | 'context_evidence_coverage'
  | 'citation_validity'
  | 'faithfulness'
  | 'answer_relevance'
  | 'answer_correctness';

export type MetricDelta = {
  key: MetricDeltaKey;
  label: string;
  unit: 'ms' | 'tokens' | 'usd' | 'percent' | 'score';
  direction: MetricDirection;
  valueA: number | null;
  valueB: number | null;
  delta: number | null;
  relativeDelta: number | null;
  improved: boolean | null;
};

function canonicalize(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map(canonicalize);
  }
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>;
    const sorted: Record<string, unknown> = {};
    for (const key of Object.keys(record).sort()) {
      if (record[key] !== undefined) {
        sorted[key] = canonicalize(record[key]);
      }
    }
    return sorted;
  }
  return value;
}

function deepEqual(a: unknown, b: unknown): boolean {
  return JSON.stringify(canonicalize(a)) === JSON.stringify(canonicalize(b));
}

function edgeKey(edge: GraphEdge): string {
  return `${edge.source}:${edge.source_port}->${edge.target}:${edge.target_port}`;
}

function cleanFloatDelta(a: number, b: number): number {
  const raw = Number((b - a).toFixed(10));
  return raw === 0 ? 0 : raw;
}

/**
 * Extract top-level configuration and Flowgraph node/edge/parameter diffs between Run A and Run B.
 */
export function diffRunConfigs(runA: Run, runB: Run, locale: Locale = 'en'): RunConfigDiff {
  const it = locale === 'it';
  const topLevelCandidates: { key: string; label: string; valueA: unknown; valueB: unknown }[] = [
    { key: 'index_id', label: it ? 'Indice' : 'Index', valueA: runA.index_id ?? null, valueB: runB.index_id ?? null },
    { key: 'graph_hash', label: it ? 'Hash Flowgraph' : 'Flowgraph hash', valueA: runA.graph_hash ?? null, valueB: runB.graph_hash ?? null },
    {
      key: 'retrieval.mode',
      label: it ? 'Modalità retrieval' : 'Retrieval mode',
      valueA: runA.retrieval?.mode ?? null,
      valueB: runB.retrieval?.mode ?? null,
    },
    {
      key: 'retrieval.knowledge_graph_id',
      label: it ? 'Grafo GraphRAG' : 'GraphRAG graph',
      valueA: runA.retrieval?.knowledge_graph_id ?? null,
      valueB: runB.retrieval?.knowledge_graph_id ?? null,
    },
    {
      key: 'retrieval.embedding_config.model',
      label: it ? 'Modello embedding' : 'Embedding model',
      valueA: runA.retrieval?.embedding_config?.model ?? null,
      valueB: runB.retrieval?.embedding_config?.model ?? null,
    },
    { key: 'model', label: it ? 'Modello LLM' : 'LLM model', valueA: runA.model ?? null, valueB: runB.model ?? null },
    {
      key: 'generation_enabled',
      label: it ? 'Generazione abilitata' : 'Generation enabled',
      valueA: runA.generation_enabled ?? null,
      valueB: runB.generation_enabled ?? null,
    },
    {
      key: 'chunk_config',
      label: it ? 'Strategia chunking' : 'Chunking strategy',
      valueA: runA.chunk_config ?? null,
      valueB: runB.chunk_config ?? null,
    },
    {
      key: 'graph.result_node',
      label: it ? 'Nodo risultato' : 'Result node',
      valueA: runA.graph?.result_node ?? null,
      valueB: runB.graph?.result_node ?? null,
    },
  ];

  const topLevel: TopLevelDiff[] = topLevelCandidates.filter(
    item => !deepEqual(item.valueA, item.valueB),
  );

  const nodesA = runA.graph?.nodes ?? [];
  const nodesB = runB.graph?.nodes ?? [];
  const mapA = new Map(nodesA.map(n => [n.id, n]));
  const mapB = new Map(nodesB.map(n => [n.id, n]));

  const addedNodes = nodesB
    .filter(n => !mapA.has(n.id))
    .sort((a, b) => a.id.localeCompare(b.id));
  const removedNodes = nodesA
    .filter(n => !mapB.has(n.id))
    .sort((a, b) => a.id.localeCompare(b.id));

  const modifiedNodes: NodeParamDiff[] = [];
  for (const nodeA of [...nodesA].sort((a, b) => a.id.localeCompare(b.id))) {
    const nodeB = mapB.get(nodeA.id);
    if (!nodeB) continue;
    const typeChanged = nodeA.type !== nodeB.type;
    const paramsA = nodeA.parameters ?? {};
    const paramsB = nodeB.parameters ?? {};
    const paramKeys = Array.from(new Set([...Object.keys(paramsA), ...Object.keys(paramsB)])).sort();
    const params: NodeParamChange[] = [];
    for (const key of paramKeys) {
      if (!deepEqual(paramsA[key], paramsB[key])) {
        params.push({ key, valueA: paramsA[key], valueB: paramsB[key] });
      }
    }
    if (typeChanged || params.length > 0) {
      modifiedNodes.push({
        nodeId: nodeA.id,
        typeA: nodeA.type,
        typeB: nodeB.type,
        typeChanged,
        params,
      });
    }
  }

  const edgesA = runA.graph?.edges ?? [];
  const edgesB = runB.graph?.edges ?? [];
  const edgeKeysA = new Set(edgesA.map(edgeKey));
  const edgeKeysB = new Set(edgesB.map(edgeKey));

  const addedEdges = edgesB
    .filter(e => !edgeKeysA.has(edgeKey(e)))
    .sort((a, b) => edgeKey(a).localeCompare(edgeKey(b)));
  const removedEdges = edgesA
    .filter(e => !edgeKeysB.has(edgeKey(e)))
    .sort((a, b) => edgeKey(a).localeCompare(edgeKey(b)));

  const hasChanges =
    topLevel.length > 0 ||
    addedNodes.length > 0 ||
    removedNodes.length > 0 ||
    modifiedNodes.length > 0 ||
    addedEdges.length > 0 ||
    removedEdges.length > 0;

  return {
    topLevel,
    addedNodes,
    removedNodes,
    modifiedNodes,
    addedEdges,
    removedEdges,
    hasChanges,
  };
}

/**
 * Classify retrieved chunks from Run A and Run B into shared, A-only, and B-only entries.
 */
export function diffRunChunks(runA: Run, runB: Run): RunChunksDiff {
  const hitsA = runA.retrieved ?? [];
  const hitsB = runB.retrieved ?? [];
  const byIdA = new Map<string, { hit: Hit; rank: number }>();
  const byIdB = new Map<string, { hit: Hit; rank: number }>();

  hitsA.forEach((hit, idx) => {
    if (!byIdA.has(hit.chunk.id)) {
      byIdA.set(hit.chunk.id, { hit, rank: idx + 1 });
    }
  });
  hitsB.forEach((hit, idx) => {
    if (!byIdB.has(hit.chunk.id)) {
      byIdB.set(hit.chunk.id, { hit, rank: idx + 1 });
    }
  });

  const shared: ChunkComparisonEntry[] = [];
  const onlyA: ChunkComparisonEntry[] = [];
  const onlyB: ChunkComparisonEntry[] = [];
  const entriesById: Record<string, ChunkComparisonEntry> = {};

  for (const [chunkId, itemA] of byIdA.entries()) {
    const itemB = byIdB.get(chunkId);
    if (itemB) {
      const entry: ChunkComparisonEntry = {
        chunkId,
        status: 'shared',
        hitA: itemA.hit,
        hitB: itemB.hit,
        rankA: itemA.rank,
        rankB: itemB.rank,
        scoreDelta: cleanFloatDelta(itemA.hit.score, itemB.hit.score),
        rankDelta: itemA.rank - itemB.rank,
      };
      shared.push(entry);
      entriesById[chunkId] = entry;
    } else {
      const entry: ChunkComparisonEntry = {
        chunkId,
        status: 'only_a',
        hitA: itemA.hit,
        hitB: null,
        rankA: itemA.rank,
        rankB: null,
        scoreDelta: null,
        rankDelta: null,
      };
      onlyA.push(entry);
      entriesById[chunkId] = entry;
    }
  }

  for (const [chunkId, itemB] of byIdB.entries()) {
    if (byIdA.has(chunkId)) continue;
    const entry: ChunkComparisonEntry = {
      chunkId,
      status: 'only_b',
      hitA: null,
      hitB: itemB.hit,
      rankA: null,
      rankB: itemB.rank,
      scoreDelta: null,
      rankDelta: null,
    };
    onlyB.push(entry);
    entriesById[chunkId] = entry;
  }

  return {
    shared,
    onlyA,
    onlyB,
    sharedIds: shared.map(e => e.chunkId),
    onlyAIds: onlyA.map(e => e.chunkId),
    onlyBIds: onlyB.map(e => e.chunkId),
    entriesById,
  };
}

function finiteOrNull(value: number | null | undefined): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function judgmentScore(run: Run, key: 'faithfulness' | 'answer_relevance' | 'answer_correctness'): number | null {
  if (run.judgment?.status !== 'completed' || !run.judgment.grades) return null;
  return finiteOrNull(run.judgment.grades[key]?.score);
}

/**
 * Compute numeric deltas (Run B - Run A) for latency, tokens, cost, retrieval quality, and judgment scores.
 */
export function computeMetricDeltas(runA: Run, runB: Run, locale: Locale = 'en'): MetricDelta[] {
  const it = locale === 'it';
  const specs: {
    key: MetricDeltaKey;
    label: string;
    unit: MetricDelta['unit'];
    direction: MetricDirection;
    extract: (run: Run) => number | null;
  }[] = [
    {
      key: 'duration_ms',
      label: it ? 'Latenza totale' : 'Total latency',
      unit: 'ms',
      direction: 'lower_better',
      extract: r => finiteOrNull(r.metrics?.total_ms),
    },
    {
      key: 'total_tokens',
      label: it ? 'Token totali' : 'Total tokens',
      unit: 'tokens',
      direction: 'lower_better',
      extract: r => finiteOrNull(r.metrics?.total_tokens ?? r.metrics?.api_total_tokens),
    },
    {
      key: 'cost_reported_usd',
      label: it ? 'Costo riportato' : 'Reported cost',
      unit: 'usd',
      direction: 'lower_better',
      extract: r =>
        finiteOrNull(r.metrics?.query_cost_usd ?? r.pipeline?.cost_reported_usd ?? r.metrics?.cost_usd),
    },
    {
      key: 'recall_at_5',
      label: 'Evidence Recall@5',
      unit: 'percent',
      direction: 'higher_better',
      extract: r => finiteOrNull(r.metrics?.quality?.evidence_recall_at_5),
    },
    {
      key: 'precision_at_5',
      label: 'Precision@k',
      unit: 'percent',
      direction: 'higher_better',
      extract: r => finiteOrNull(r.metrics?.quality?.precision_at_k),
    },
    {
      key: 'mrr',
      label: 'MRR@k',
      unit: 'score',
      direction: 'higher_better',
      extract: r => finiteOrNull(r.metrics?.quality?.mrr_at_k),
    },
    {
      key: 'ndcg_at_5',
      label: 'nDCG@k',
      unit: 'score',
      direction: 'higher_better',
      extract: r => finiteOrNull(r.metrics?.quality?.ndcg_at_k),
    },
    {
      key: 'context_evidence_coverage',
      label: it ? 'Evidenze nel contesto' : 'Evidence in context',
      unit: 'percent',
      direction: 'higher_better',
      extract: r => finiteOrNull(r.metrics?.context_evidence_recall),
    },
    {
      key: 'citation_validity',
      label: it ? 'Validità citazioni' : 'Citation validity',
      unit: 'percent',
      direction: 'higher_better',
      extract: r => finiteOrNull(r.metrics?.citation_validity),
    },
    {
      key: 'faithfulness',
      label: it ? 'Faithfulness (giudizio)' : 'Faithfulness (judge)',
      unit: 'score',
      direction: 'higher_better',
      extract: r => judgmentScore(r, 'faithfulness'),
    },
    {
      key: 'answer_relevance',
      label: it ? 'Pertinenza (giudizio)' : 'Answer relevance (judge)',
      unit: 'score',
      direction: 'higher_better',
      extract: r => judgmentScore(r, 'answer_relevance'),
    },
    {
      key: 'answer_correctness',
      label: it ? 'Correttezza (giudizio)' : 'Correctness (judge)',
      unit: 'score',
      direction: 'higher_better',
      extract: r => judgmentScore(r, 'answer_correctness'),
    },
  ];

  const results: MetricDelta[] = [];
  for (const spec of specs) {
    const valueA = spec.extract(runA);
    const valueB = spec.extract(runB);
    if (valueA === null && valueB === null) continue;

    const delta = valueA !== null && valueB !== null ? cleanFloatDelta(valueA, valueB) : null;
    const relativeDelta =
      delta !== null && valueA !== null && valueA !== 0 ? cleanFloatDelta(0, delta / valueA) : null;

    let improved: boolean | null = null;
    if (delta !== null && delta !== 0 && spec.direction !== 'neutral') {
      improved = spec.direction === 'higher_better' ? delta > 0 : delta < 0;
    }

    results.push({
      key: spec.key,
      label: spec.label,
      unit: spec.unit,
      direction: spec.direction,
      valueA,
      valueB,
      delta,
      relativeDelta,
      improved,
    });
  }
  return results;
}
