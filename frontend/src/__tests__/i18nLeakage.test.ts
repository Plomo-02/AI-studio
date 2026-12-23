import { describe, expect, it } from 'vitest';
import { projectLiveEdges } from '../flowProjection';
import { insertOptional, renameNodeId, type Graph, type NodeDefinition } from '../graphTypes';
import { assertJobCompleted, formatJobProgress } from '../jobs';
import { getMemoryLabels } from '../memoryTypes';
import { getObjectives } from '../MetricsGuide';
import { getSectionMetadata } from '../navigation';
import {
  checkLateChunkingCapability,
  checkRerankProviderCapability,
  formatLocalCostSuffix,
  type AIProviderProfile,
} from '../providerCapabilities';
import { computeMetricDeltas, diffRunConfigs } from '../runDiff';
import { activeStrategyLevel, createStrategySession, enterStrategy } from '../strategyNavigation';
import { computeEffectiveAgentTools, parseEnvJson, summarizeAgentBadges } from '../toolHelpers';
import type { Run } from '../types';
import { readStoredLocale, translateText } from '../uiPreferences';

const SAMPLE_OLLAMA: AIProviderProfile = {
  id: 'ollama',
  name: 'Ollama Local',
  kind: 'ollama',
  base_url: 'http://127.0.0.1:11434/v1',
  has_api_key: false,
  custom_headers: {},
  has_custom_headers: false,
  timeout_seconds: 30,
  chat_path: '/chat/completions',
  embeddings_path: '/embeddings',
  rerank_path: '/rerank',
  default_temperature: 0.2,
  default_max_tokens: 1024,
  capabilities: { chat: true, embeddings: true, vision: false, rerank: false, late_chunking: false },
  models_cache: [],
};

const makeRun = (
  runId: string,
  model: string,
  metricsPatch: Partial<Run['metrics']> = {},
): Run => ({
  run_id: runId,
  index_id: null,
  chunk_config: null,
  model,
  upstream_provider: null,
  question: 'What is RAG?',
  status: 'completed',
  answer: null,
  error: null,
  benchmark: null,
  judgment: null,
  trace: [],
  retrieved: [],
  context_citations: [],
  metrics: {
    total_ms: 120,
    retrieval_ms: 20,
    context_ms: 10,
    generation_ms: 90,
    retrieved_chunks: 1,
    retrieved_documents: 1,
    context_chunks: 1,
    context_tokens_e5: 50,
    prompt_tokens: 60,
    completion_tokens: 40,
    total_tokens: 100,
    reasoning_tokens: null,
    cost_usd: 0.001,
    query_cost_usd: 0.001,
    citation_count: 1,
    citation_validity: 1,
    abstained: false,
    quality: {
      available: true,
      evidence_recall_at_5: 0.8,
      complete_evidence: true,
      precision_at_k: 0.5,
      mrr_at_k: 1,
      ndcg_at_k: 0.85,
    },
    ...metricsPatch,
  },
});

describe('UI i18n defaults and localized helper copy', () => {
  it('defaults UI locale to en and translates strings per locale', () => {
    expect(readStoredLocale()).toBe('en');
    expect(translateText('en', 'Impostazioni', 'Settings')).toBe('Settings');
    expect(translateText('it', 'Impostazioni', 'Settings')).toBe('Impostazioni');
  });

  it('serves English metadata, objectives, and memory labels by default', () => {
    const docsMeta = getSectionMetadata('documents', 'en');
    expect(docsMeta.railLabel).toBe('Documents');
    expect(getObjectives('en').answer_correctness).toContain('Correctness');
    expect(getMemoryLabels('en').none).toBe('Disabled');
    expect(getMemoryLabels('it').none).toBe('Disattivata');
  });

  it('localizes provider capability warnings and cost suffix per locale', () => {
    expect(formatLocalCostSuffix('local')).toBe(' (local)');
    expect(formatLocalCostSuffix('local', 'it')).toBe(' (locale)');

    const rerankEn = checkRerankProviderCapability('api_rerank', SAMPLE_OLLAMA, false, 'en');
    expect(rerankEn.warning).toContain('does not support');

    const lateEn = checkLateChunkingCapability('local', SAMPLE_OLLAMA, false, 'en');
    expect(lateEn.warning).toContain('requires the optional .[local-ml]');
  });

  it('localizes runDiff labels in English by default and Italian when requested', () => {
    const runA = makeRun('a', 'gpt-a');
    const runB = makeRun('b', 'gpt-b', {
      total_ms: 90,
      total_tokens: 80,
      query_cost_usd: 0.0005,
    });
    const configEn = diffRunConfigs(runA, runB);
    expect(configEn.topLevel.map(item => item.label)).toContain('LLM model');

    const deltasEn = computeMetricDeltas(runA, runB);
    expect(deltasEn.map(item => item.label)).toContain('Total latency');

    const deltasIt = computeMetricDeltas(runA, runB, 'it');
    expect(deltasIt.map(item => item.label)).toContain('Latenza totale');
  });

  it('defaults getSectionMetadata, jobs, toolHelpers, flowProjection, graphTypes, and strategyNavigation to en', () => {
    expect(getSectionMetadata('documents').railLabel).toBe('Documents');
    expect(getSectionMetadata('documents', 'it').railLabel).toBe('Documenti');

    expect(() =>
      assertJobCompleted({ job_id: 'j1', kind: 'index', status: 'failed' }),
    ).toThrow('Operation did not complete.');
    expect(
      formatJobProgress({
        job_id: 'j1',
        kind: 'chunk',
        status: 'running',
        progress: { phase: 'semantic_chunking', processed: 2, total: 5 },
      }),
    ).toContain('semantic chunking');
    expect(
      formatJobProgress(
        {
          job_id: 'j1',
          kind: 'chunk',
          status: 'running',
          progress: { phase: 'semantic_chunking', processed: 2, total: 5 },
        },
        'it',
      ),
    ).toContain('chunking semantico');

    expect(() => parseEnvJson('[]')).toThrow('Environment variables must be');
    expect(() => parseEnvJson('[]', 'it')).toThrow('Le variabili ambiente');
    const effEn = computeEffectiveAgentTools({
      inline_mcp_connections: [
        { connection_id: 'a'.repeat(32), tools_selection: 'subset', allowed_tools: ['x'], allow_writes: true },
      ],
    });
    expect(effEn.items[0].detail).toContain('1 selected');
    expect(effEn.items[0].detail).toContain('writes enabled');
    expect(summarizeAgentBadges({ skills: [{ skill_id: 's1', mode: 'on_demand' }] })[0].title).toBe(
      '1 attached skill',
    );

    const liveEdges = projectLiveEdges({
      edges: [{ id: 'a.out-b.in', source: 'a', target: 'b', sourceHandle: 'out', targetHandle: 'in' }],
      nodeStates: {
        a: { status: 'completed' },
        b: { status: 'running' },
      },
      running: true,
      displayedRun: null,
      plan: null,
    });
    expect(liveEdges[0].ariaLabel).toContain('Active flow');

    const emptyGraph: Graph = { schema_version: 1, kind: 'query', nodes: [], edges: [], layout: {} };
    expect(() => renameNodeId(emptyGraph, 'a', 'bad id')).toThrow('Invalid node ID');
    expect(() => renameNodeId(emptyGraph, 'a', 'bad id', 'it')).toThrow('ID nodo non valido');
    const dummyDef: NodeDefinition = {
      type: 'rerank',
      label: 'Rerank',
      description: '',
      cost: 'low',
      inputs: {},
      outputs: {},
      defaults: {},
      optional: true,
    };
    expect(() => insertOptional(emptyGraph, 'rerank', dummyDef)).toThrow('Restore a template');

    const emptySession = { levels: [], cachedLevels: {} };
    expect(() => activeStrategyLevel(emptySession)).toThrow('no active level');
    const validSession = createStrategySession(
      { schema_version: 1, kind: 'query', nodes: [{ id: 'q', type: 'query', parameters: {} }], edges: [], layout: {} },
      'q',
      { x: 0, y: 0, zoom: 1 },
    );
    expect(() => enterStrategy(validSession, 'q', { x: 0, y: 0, zoom: 1 })).toThrow(
      'does not support an inner strategy',
    );
  });
});
