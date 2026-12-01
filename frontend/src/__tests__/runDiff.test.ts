import { describe, expect, it } from 'vitest';
import { computeMetricDeltas, diffRunChunks, diffRunConfigs } from '../runDiff';
import type { Hit, Run } from '../types';

function makeHit(id: string, score: number, docId = 'doc-1', start = 0, end = 20): Hit {
  return {
    score,
    chunk: {
      id,
      text: `Chunk text ${id}`,
      token_count: 10,
      metadata: { name: `documents/${docId}.md` },
      source: { document_id: docId, start, end },
      section: 'Intro',
      page: 1,
    },
  };
}

function makeRun(overrides: Partial<Run> = {}): Run {
  return {
    run_id: 'run-default',
    question: 'How does authentication work?',
    status: 'completed',
    index_id: 'idx-1',
    graph_hash: 'hash-1',
    generation_enabled: true,
    model: 'openai/gpt-4.1-mini',
    upstream_provider: 'OpenAI',
    chunk_config: { strategy: 'fixed_token', max_tokens: 256, overlap: 32 } as Run['chunk_config'],
    retrieval: { mode: 'bm25', score_type: 'bm25' },
    answer: { text: 'Answer', abstained: false, citations: [] },
    error: null,
    retrieved: [],
    context_citations: [],
    trace: [],
    benchmark: null,
    judgment: null,
    graph: {
      schema_version: 1,
      kind: 'query',
      result_node: 'generate',
      nodes: [
        { id: 'query', type: 'query', parameters: {} },
        { id: 'retrieve', type: 'retrieve', parameters: { mode: 'bm25', top_k: 5 } },
        { id: 'generate', type: 'generate', parameters: { temperature: 0.2, model: 'openai/gpt-4.1-mini' } },
      ],
      edges: [
        { source: 'query', source_port: 'query', target: 'retrieve', target_port: 'query' },
        { source: 'retrieve', source_port: 'evidence', target: 'generate', target_port: 'context' },
      ],
      layout: {},
    },
    metrics: {
      total_ms: 1200,
      retrieval_ms: 100,
      context_ms: 20,
      generation_ms: 1080,
      retrieved_chunks: 0,
      retrieved_documents: 0,
      context_chunks: 0,
      context_tokens_e5: 0,
      context_evidence_recall: null,
      prompt_tokens: 100,
      completion_tokens: 50,
      total_tokens: 150,
      reasoning_tokens: null,
      cost_usd: 0.0005,
      query_cost_usd: 0.0005,
      cost_partial: false,
      citation_count: 0,
      citation_validity: null,
      abstained: false,
      quality: {
        available: false,
        evidence_recall_at_5: null,
        complete_evidence: null,
        precision_at_k: null,
        mrr_at_k: null,
        ndcg_at_k: null,
      },
    },
    ...overrides,
  };
}

describe('runDiff', () => {
  it('diffRunConfigs detects added/removed nodes, modified params, edges, and top-level config diffs', () => {
    const runA = makeRun({
      run_id: 'run-a',
      index_id: 'idx-1',
      model: 'openai/gpt-4.1-mini',
      retrieval: { mode: 'bm25', score_type: 'bm25' },
    });
    const runB = makeRun({
      run_id: 'run-b',
      index_id: 'idx-2',
      graph_hash: 'hash-2',
      model: 'anthropic/claude-3.5-sonnet',
      retrieval: { mode: 'hybrid', score_type: 'rrf' },
      graph: {
        schema_version: 1,
        kind: 'query',
        result_node: 'generate',
        nodes: [
          { id: 'query', type: 'query', parameters: {} },
          { id: 'retrieve', type: 'retrieve', parameters: { mode: 'hybrid', top_k: 10 } },
          { id: 'rerank', type: 'rerank', parameters: { top_n: 5 } },
          { id: 'generate', type: 'generate', parameters: { temperature: 0.2, model: 'anthropic/claude-3.5-sonnet' } },
        ],
        edges: [
          { source: 'query', source_port: 'query', target: 'retrieve', target_port: 'query' },
          { source: 'retrieve', source_port: 'evidence', target: 'rerank', target_port: 'evidence' },
          { source: 'rerank', source_port: 'evidence', target: 'generate', target_port: 'context' },
        ],
        layout: {},
      },
    });

    const diff = diffRunConfigs(runA, runB);
    expect(diff.hasChanges).toBe(true);
    expect(diff.addedNodes.map(n => n.id)).toEqual(['rerank']);
    expect(diff.removedNodes).toEqual([]);
    expect(diff.modifiedNodes).toEqual([
      {
        nodeId: 'generate',
        typeA: 'generate',
        typeB: 'generate',
        typeChanged: false,
        params: [{ key: 'model', valueA: 'openai/gpt-4.1-mini', valueB: 'anthropic/claude-3.5-sonnet' }],
      },
      {
        nodeId: 'retrieve',
        typeA: 'retrieve',
        typeB: 'retrieve',
        typeChanged: false,
        params: [
          { key: 'mode', valueA: 'bm25', valueB: 'hybrid' },
          { key: 'top_k', valueA: 5, valueB: 10 },
        ],
      },
    ]);
    expect(diff.addedEdges).toHaveLength(2);
    expect(diff.removedEdges).toHaveLength(1);
    expect(diff.topLevel.map(item => item.key)).toEqual(
      expect.arrayContaining(['index_id', 'graph_hash', 'retrieval.mode', 'model']),
    );
  });

  it('diffRunConfigs treats identical configs and object key permutations as unchanged', () => {
    const runA = makeRun({
      graph: {
        schema_version: 1,
        kind: 'query',
        result_node: 'generate',
        nodes: [{ id: 'retrieve', type: 'retrieve', parameters: { nested: { a: 1, b: 2 }, top_k: 5 } }],
        edges: [],
        layout: {},
      },
    });
    const runB = makeRun({
      graph: {
        schema_version: 1,
        kind: 'query',
        result_node: 'generate',
        nodes: [{ id: 'retrieve', type: 'retrieve', parameters: { top_k: 5, nested: { b: 2, a: 1 } } }],
        edges: [],
        layout: {},
      },
    });
    const diff = diffRunConfigs(runA, runB);
    expect(diff.hasChanges).toBe(false);
    expect(diff.modifiedNodes).toEqual([]);
    expect(diff.topLevel).toEqual([]);
  });

  it('diffRunChunks classifies retrieved chunks into shared, onlyA, and onlyB with rank and score deltas', () => {
    const runA = makeRun({
      retrieved: [makeHit('c1', 0.9), makeHit('c2', 0.7), makeHit('c3', 0.5)],
    });
    const runB = makeRun({
      retrieved: [makeHit('c2', 0.85), makeHit('c4', 0.8), makeHit('c1', 0.6)],
    });

    const chunks = diffRunChunks(runA, runB);
    expect(chunks.sharedIds).toEqual(['c1', 'c2']);
    expect(chunks.onlyAIds).toEqual(['c3']);
    expect(chunks.onlyBIds).toEqual(['c4']);

    const c1 = chunks.entriesById['c1'];
    expect(c1.status).toBe('shared');
    expect(c1.rankA).toBe(1);
    expect(c1.rankB).toBe(3);
    expect(c1.rankDelta).toBe(-2);
    expect(c1.scoreDelta).toBeCloseTo(-0.3, 6);

    const c2 = chunks.entriesById['c2'];
    expect(c2.rankA).toBe(2);
    expect(c2.rankB).toBe(1);
    expect(c2.rankDelta).toBe(1);
    expect(c2.scoreDelta).toBeCloseTo(0.15, 6);
  });

  it('computeMetricDeltas computes latency, token, cost, retrieval quality, and judgment deltas when present', () => {
    const runA = makeRun({
      metrics: {
        ...makeRun().metrics,
        total_ms: 1500,
        total_tokens: 400,
        query_cost_usd: 0.001,
        context_evidence_recall: 0.5,
        citation_validity: 0.8,
        quality: {
          available: true,
          evidence_recall_at_5: 0.6,
          complete_evidence: false,
          precision_at_k: 0.4,
          mrr_at_k: 0.5,
          ndcg_at_k: 0.55,
          k: 5,
        },
      },
      judgment: {
        status: 'completed',
        model: 'judge',
        duration_ms: 200,
        reference_available: true,
        grades: {
          faithfulness: { score: 0.5, explanation: 'ok' },
          answer_relevance: { score: 1.0, explanation: 'good' },
          answer_correctness: { score: 0.5, explanation: 'partial' },
        },
      },
    });
    const runB = makeRun({
      metrics: {
        ...makeRun().metrics,
        total_ms: 1000,
        total_tokens: 550,
        query_cost_usd: 0.0014,
        context_evidence_recall: 0.9,
        citation_validity: 1.0,
        quality: {
          available: true,
          evidence_recall_at_5: 1.0,
          complete_evidence: true,
          precision_at_k: 0.8,
          mrr_at_k: 1.0,
          ndcg_at_k: 0.92,
          k: 5,
        },
      },
      judgment: {
        status: 'completed',
        model: 'judge',
        duration_ms: 210,
        reference_available: true,
        grades: {
          faithfulness: { score: 1.0, explanation: 'supported' },
          answer_relevance: { score: 1.0, explanation: 'good' },
          answer_correctness: { score: 1.0, explanation: 'exact' },
        },
      },
    });

    const deltas = computeMetricDeltas(runA, runB);
    const byKey = Object.fromEntries(deltas.map(d => [d.key, d]));

    expect(byKey.duration_ms.delta).toBe(-500);
    expect(byKey.duration_ms.improved).toBe(true);
    expect(byKey.total_tokens.delta).toBe(150);
    expect(byKey.total_tokens.improved).toBe(false);
    expect(byKey.cost_reported_usd.delta).toBeCloseTo(0.0004, 8);
    expect(byKey.cost_reported_usd.improved).toBe(false);
    expect(byKey.recall_at_5.delta).toBeCloseTo(0.4, 6);
    expect(byKey.recall_at_5.improved).toBe(true);
    expect(byKey.precision_at_5.delta).toBeCloseTo(0.4, 6);
    expect(byKey.mrr.delta).toBeCloseTo(0.5, 6);
    expect(byKey.ndcg_at_5.delta).toBeCloseTo(0.37, 6);
    expect(byKey.context_evidence_coverage.delta).toBeCloseTo(0.4, 6);
    expect(byKey.faithfulness.delta).toBeCloseTo(0.5, 6);
    expect(byKey.answer_relevance.delta).toBe(0);
    expect(byKey.answer_relevance.improved).toBeNull();
    expect(byKey.answer_correctness.delta).toBeCloseTo(0.5, 6);
  });

  it('computeMetricDeltas handles partial/missing metrics gracefully without NaN', () => {
    const runA = makeRun({
      metrics: {
        ...makeRun().metrics,
        total_ms: 800,
        total_tokens: null,
        cost_usd: null,
        query_cost_usd: null,
      },
    });
    const runB = makeRun({
      metrics: {
        ...makeRun().metrics,
        total_ms: 900,
        total_tokens: 120,
        cost_usd: 0.0002,
        query_cost_usd: 0.0002,
      },
    });

    const deltas = computeMetricDeltas(runA, runB);
    const byKey = Object.fromEntries(deltas.map(d => [d.key, d]));
    expect(byKey.duration_ms.delta).toBe(100);
    expect(byKey.total_tokens.valueA).toBeNull();
    expect(byKey.total_tokens.valueB).toBe(120);
    expect(byKey.total_tokens.delta).toBeNull();
    expect(byKey.cost_reported_usd.delta).toBeNull();
    expect(byKey.recall_at_5).toBeUndefined();
    expect(byKey.faithfulness).toBeUndefined();
  });
});
