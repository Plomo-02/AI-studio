import { describe, expect, it } from 'vitest';
import {
  buildExperimentRequest,
  chatCapableProviders,
  chatModelsForProvider,
  isJudgedObjective,
} from '../experimentHelpers';
import type { AIProviderProfile } from '../providerCapabilities';
import type { Graph } from '../graphTypes';

const SAMPLE_GRAPH: Graph = {
  schema_version: 1,
  kind: 'query',
  nodes: [
    { id: 'q', type: 'query', parameters: {} },
    { id: 'retrieve', type: 'retrieve', parameters: { top_k: 5 } },
  ],
  edges: [{ source: 'q', source_port: 'query', target: 'retrieve', target_port: 'query' }],
  layout: {},
};

const PROFILES: AIProviderProfile[] = [
  {
    id: 'ollama-chat',
    name: 'Ollama Chat',
    kind: 'ollama',
    base_url: 'http://127.0.0.1:11434/v1',
    has_api_key: false,
    custom_headers: {},
    has_custom_headers: false,
    timeout_seconds: 60,
    chat_path: '/chat/completions',
    embeddings_path: '/embeddings',
    rerank_path: '/rerank',
    default_temperature: 0,
    default_max_tokens: 768,
    capabilities: { chat: true, embeddings: true, vision: false, rerank: false, late_chunking: false },
    models_cache: [
      {
        id: 'qwen2.5:14b',
        name: 'qwen2.5:14b',
        capabilities: { chat: true, embeddings: false, vision: false, rerank: false, late_chunking: false },
      },
      {
        id: 'nomic-embed-text',
        name: 'nomic-embed-text',
        capabilities: { chat: false, embeddings: true, vision: false, rerank: false, late_chunking: false },
      },
    ],
  },
  {
    id: 'embed-only',
    name: 'Embed Only',
    kind: 'openai_compatible',
    base_url: 'http://127.0.0.1:11435/v1',
    has_api_key: false,
    custom_headers: {},
    has_custom_headers: false,
    timeout_seconds: 60,
    chat_path: '/chat/completions',
    embeddings_path: '/embeddings',
    rerank_path: '/rerank',
    default_temperature: 0,
    default_max_tokens: 768,
    capabilities: { chat: false, embeddings: true, vision: false, rerank: false, late_chunking: false },
    models_cache: [],
  },
];

describe('experimentHelpers', () => {
  it('identifies judged objectives and filters chat-capable judge providers and models', () => {
    expect(isJudgedObjective('faithfulness')).toBe(true);
    expect(isJudgedObjective('answer_relevance')).toBe(true);
    expect(isJudgedObjective('answer_correctness')).toBe(true);
    expect(isJudgedObjective('evidence_recall_at_5')).toBe(false);

    const chatProviders = chatCapableProviders(PROFILES);
    expect(chatProviders.map(p => p.id)).toEqual(['ollama-chat']);
    expect(chatModelsForProvider(chatProviders, 'ollama-chat').map(m => m.id)).toEqual(['qwen2.5:14b']);
    expect(chatModelsForProvider(chatProviders, '', 'ollama-chat').map(m => m.id)).toEqual(['qwen2.5:14b']);
  });

  it('forwards judge_provider_id and trimmed judge_model for judged objectives', () => {
    const payload = buildExperimentRequest({
      name: 'Local judge test',
      graph: SAMPLE_GRAPH,
      indexId: 'a'.repeat(64),
      datasetId: 'b'.repeat(64),
      axes: [{ node_id: 'retrieve', field: 'top_k', values: [3, 5] }],
      objective: 'answer_correctness',
      evaluationK: 5,
      maxVariants: 32,
      maxRuns: 300,
      maxCalls: 100,
      maxTokens: 1000000,
      perQueryCalls: 12,
      validateTest: true,
      judgeProviderId: 'ollama-chat',
      judgeModel: '  qwen2.5:14b  ',
    });

    expect(payload.judge_provider_id).toBe('ollama-chat');
    expect(payload.judge_model).toBe('qwen2.5:14b');
  });

  it('sends null judge overrides when cleared or when objective is retrieval-only', () => {
    const emptyJudged = buildExperimentRequest({
      name: 'Default judge',
      graph: SAMPLE_GRAPH,
      indexId: 'a'.repeat(64),
      datasetId: 'b'.repeat(64),
      axes: [{ node_id: 'retrieve', field: 'top_k', values: [3, 5] }],
      objective: 'faithfulness',
      evaluationK: 5,
      maxVariants: 32,
      maxRuns: 300,
      maxCalls: 100,
      maxTokens: 1000000,
      perQueryCalls: 12,
      validateTest: true,
      judgeProviderId: '',
      judgeModel: '   ',
    });
    expect(emptyJudged.judge_provider_id).toBeNull();
    expect(emptyJudged.judge_model).toBeNull();

    const retrievalOnly = buildExperimentRequest({
      name: 'Retrieval only',
      graph: SAMPLE_GRAPH,
      indexId: 'a'.repeat(64),
      datasetId: 'b'.repeat(64),
      axes: [{ node_id: 'retrieve', field: 'top_k', values: [3, 5] }],
      objective: 'evidence_recall_at_5',
      evaluationK: 5,
      maxVariants: 32,
      maxRuns: 300,
      maxCalls: 100,
      maxTokens: 1000000,
      perQueryCalls: 12,
      validateTest: true,
      judgeProviderId: 'ollama-chat',
      judgeModel: 'qwen2.5:14b',
    });
    expect(retrievalOnly.judge_provider_id).toBeNull();
    expect(retrievalOnly.judge_model).toBeNull();
  });
});
