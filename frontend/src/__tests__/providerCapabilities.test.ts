import { describe, expect, it } from 'vitest';
import {
  buildDialectPayload,
  checkLateChunkingCapability,
  checkRerankProviderCapability,
  filterModelsByCapability,
  filterProfilesByCapability,
  formatLocalCostSuffix,
  providerToPickerItems,
  resolveEffectiveProvider,
  type AIProviderProfile,
  type DiscoveredModel,
} from '../providerCapabilities';

const OPENROUTER: AIProviderProfile = {
  id: 'openrouter',
  name: 'OpenRouter',
  kind: 'openrouter',
  base_url: 'https://openrouter.ai/api/v1',
  has_api_key: true,
  custom_headers: {},
  has_custom_headers: false,
  timeout_seconds: 60,
  chat_path: '/chat/completions',
  embeddings_path: '/embeddings',
  rerank_path: '/rerank',
  default_temperature: 0,
  default_max_tokens: 768,
  capabilities: {
    chat: true,
    embeddings: true,
    vision: true,
    rerank: true,
    late_chunking: false,
  },
  models_cache: [],
  builtin: true,
};

const OLLAMA: AIProviderProfile = {
  id: 'ollama-local',
  name: 'Ollama Locale',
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
  default_max_tokens: 1024,
  capabilities: {
    chat: true,
    embeddings: true,
    vision: true,
    rerank: false,
    late_chunking: false,
  },
  models_cache: [
    {
      id: 'llama3.2',
      name: 'llama3.2',
      capabilities: { chat: true, embeddings: false, vision: false, rerank: false, late_chunking: false },
    },
    {
      id: 'llava:13b',
      name: 'llava:13b',
      capabilities: { chat: true, embeddings: false, vision: true, rerank: false, late_chunking: false },
    },
    {
      id: 'nomic-embed-text',
      name: 'nomic-embed-text',
      capabilities: { chat: false, embeddings: true, vision: false, rerank: false, late_chunking: false },
    },
  ],
};

describe('providerCapabilities', () => {
  it('resolves effective provider in precedence: node override -> role default -> openrouter', () => {
    const profiles = [OPENROUTER, OLLAMA];
    expect(resolveEffectiveProvider('ollama-local', 'openrouter', profiles)?.id).toBe('ollama-local');
    expect(resolveEffectiveProvider(null, 'ollama-local', profiles)?.id).toBe('ollama-local');
    expect(resolveEffectiveProvider(null, null, profiles)?.id).toBe('openrouter');
  });

  it('filters profiles and discovered models by capability', () => {
    const profiles = [OPENROUTER, OLLAMA];
    expect(filterProfilesByCapability(profiles, 'rerank').map(p => p.id)).toEqual(['openrouter']);
    expect(filterProfilesByCapability(profiles, 'vision').map(p => p.id)).toEqual([
      'openrouter',
      'ollama-local',
    ]);

    const models: DiscoveredModel[] = OLLAMA.models_cache;
    expect(filterModelsByCapability(models, 'vision').map(m => m.id)).toEqual(['llava:13b']);
    expect(filterModelsByCapability(models, 'embeddings').map(m => m.id)).toEqual(['nomic-embed-text']);
  });

  it('builds dialect payloads stripping OpenRouter-only extensions for local providers', () => {
    const raw = {
      model: 'llama3.2',
      messages: [{ role: 'user', content: 'ciao' }],
      provider: { allow_fallbacks: false },
      reasoning: { enabled: false },
      plugins: [{ id: 'file-parser' }],
      allow_fallbacks: false,
    };

    const forOpenRouter = buildDialectPayload('openrouter', raw);
    expect(forOpenRouter).toHaveProperty('provider');
    expect(forOpenRouter).toHaveProperty('reasoning');
    expect(forOpenRouter).toHaveProperty('plugins');

    for (const kind of ['ollama', 'openai_compatible'] as const) {
      const cleaned = buildDialectPayload(kind, raw);
      expect(cleaned.model).toBe('llama3.2');
      expect(cleaned).not.toHaveProperty('provider');
      expect(cleaned).not.toHaveProperty('reasoning');
      expect(cleaned).not.toHaveProperty('plugins');
      expect(cleaned).not.toHaveProperty('allow_fallbacks');
    }
  });

  it('formats picker items with capability metadata and local zero-cost label', () => {
    const items = providerToPickerItems([OPENROUTER, OLLAMA], 'rerank');
    expect(items).toHaveLength(2);
    expect(items[1].disabled).toBe(true);
    expect(formatLocalCostSuffix('local')).toBe(' (local)');
    expect(formatLocalCostSuffix('local', 'it')).toBe(' (locale)');
    expect(formatLocalCostSuffix('openrouter_usage')).toBe('');
  });

  it('validates rerank mode compatibility against profile capabilities and suggests local alternatives', () => {
    const apiOnOllama = checkRerankProviderCapability('api_rerank', OLLAMA);
    expect(apiOnOllama.compatible).toBe(false);
    expect(apiOnOllama.warning).toContain('llm_rerank');
    expect(apiOnOllama.warning).toContain('mmr');
    expect(apiOnOllama.alternatives).toEqual(['llm_rerank', 'mmr']);

    const llmOnOllama = checkRerankProviderCapability('llm_rerank', OLLAMA);
    expect(llmOnOllama.compatible).toBe(true);
    expect(llmOnOllama.warning).toBeNull();

    const apiOnOpenRouter = checkRerankProviderCapability('api_rerank', OPENROUTER);
    expect(apiOnOpenRouter.compatible).toBe(true);
    expect(apiOnOpenRouter.warning).toBeNull();

    const embedOnly: AIProviderProfile = {
      ...OLLAMA,
      id: 'embed-only',
      name: 'Embed Only',
      capabilities: { chat: false, embeddings: true, vision: false, rerank: false, late_chunking: false },
    };
    const llmOnEmbedOnly = checkRerankProviderCapability('llm_rerank', embedOnly);
    expect(llmOnEmbedOnly.compatible).toBe(false);
    expect(llmOnEmbedOnly.warning).toContain('mmr');

    const crossEncoder = checkRerankProviderCapability('cross_encoder_local', OLLAMA);
    expect(crossEncoder.compatible).toBe(false);
    expect(crossEncoder.warning).toContain('local-ml');

    const crossEncoderReady = checkRerankProviderCapability('cross_encoder_local', OLLAMA, true);
    expect(crossEncoderReady.compatible).toBe(true);
    expect(crossEncoderReady.warning).toBeNull();
  });

  it('checks late chunking profile compatibility and local-ml availability', () => {
    expect(checkLateChunkingCapability('off', OLLAMA).compatible).toBe(true);

    const unsupportedHttp = checkLateChunkingCapability('http', OLLAMA);
    expect(unsupportedHttp.compatible).toBe(false);
    expect(unsupportedHttp.warning).toContain('late_chunking');

    const jinaProfile: AIProviderProfile = {
      ...OLLAMA,
      id: 'tei-late',
      name: 'TEI Late',
      capabilities: { chat: false, embeddings: true, vision: false, rerank: false, late_chunking: true },
    };
    expect(checkLateChunkingCapability('http', jinaProfile).compatible).toBe(true);

    expect(checkLateChunkingCapability('local', OLLAMA, false).compatible).toBe(false);
    expect(checkLateChunkingCapability('local', OLLAMA, true).compatible).toBe(true);
  });
});
