import type { PickerItem } from './SearchablePicker';
import type { Locale } from './uiPreferences';

export type ProviderKind = 'openrouter' | 'ollama' | 'openai_compatible';
export type ProviderCapabilityKey = 'chat' | 'embeddings' | 'vision' | 'rerank' | 'late_chunking';
export type ProviderCapabilities = Record<ProviderCapabilityKey, boolean>;

export type DiscoveredModel = {
  id: string;
  name: string;
  capabilities: ProviderCapabilities;
  context_length?: number | null;
};

export type AIProviderProfile = {
  id: string;
  name: string;
  kind: ProviderKind;
  base_url: string;
  has_api_key: boolean;
  custom_headers: Record<string, string>;
  has_custom_headers: boolean;
  timeout_seconds: number;
  chat_path: string;
  embeddings_path: string;
  rerank_path: string;
  default_temperature: number;
  default_max_tokens: number;
  capabilities: ProviderCapabilities;
  models_cache: DiscoveredModel[];
  builtin?: boolean;
};

export type RoleDefaults = {
  generation_provider_id: string | null;
  generation_model: string | null;
  embedding_provider_id: string | null;
  embedding_model: string | null;
  vision_provider_id: string | null;
  vision_model: string | null;
  rerank_provider_id: string | null;
  rerank_model: string | null;
};

export type WorkspaceAISettings = {
  reasoning: 'false' | 'default' | 'true';
  max_output_tokens: number | null;
  max_total_tokens: number;
  openrouter_providers: string;
  embedding_dimensions: number | null;
  embedding_multimodal_mode: 'text' | 'image' | 'joint';
  embedding_query_template: string | null;
  embedding_send_dimensions: boolean;
  embedding_max_calls?: number | null;
  embedding_max_tokens?: number | null;
};

export const DEFAULT_WORKSPACE_AI_SETTINGS: WorkspaceAISettings = {
  reasoning: 'false',
  max_output_tokens: null,
  max_total_tokens: 40000,
  openrouter_providers: '',
  embedding_dimensions: null,
  embedding_multimodal_mode: 'text',
  embedding_query_template: null,
  embedding_send_dimensions: false,
  embedding_max_calls: null,
  embedding_max_tokens: null,
};

export const CAPABILITY_LABELS: Record<ProviderCapabilityKey, string> = {
  chat: 'Chat',
  embeddings: 'Embedding',
  vision: 'Vision',
  rerank: 'Rerank',
  late_chunking: 'Late Chunking',
};

export const PROVIDER_KIND_LABELS: Record<ProviderKind, string> = {
  openrouter: 'OpenRouter',
  ollama: 'Ollama',
  openai_compatible: 'OpenAI-compatible',
};

const OPENROUTER_ONLY_KEYS = [
  'provider',
  'reasoning',
  'plugins',
  'allow_fallbacks',
  'require_parameters',
  'transforms',
  'route',
  'models',
] as const;

/** Resolve the effective AI provider profile from node override -> role default -> OpenRouter. */
export function resolveEffectiveProvider(
  nodeProviderId: string | null | undefined,
  roleDefaultProviderId: string | null | undefined,
  profiles: readonly AIProviderProfile[],
): AIProviderProfile | undefined {
  const targetId = nodeProviderId || roleDefaultProviderId || 'openrouter';
  return profiles.find(p => p.id === targetId) ?? profiles.find(p => p.id === 'openrouter');
}

/** Return only discovered models declaring the requested capability. */
export function filterModelsByCapability(
  models: readonly DiscoveredModel[],
  capability: ProviderCapabilityKey,
): DiscoveredModel[] {
  return models.filter(model => Boolean(model.capabilities?.[capability]));
}

/** Return only provider profiles declaring the requested capability. */
export function filterProfilesByCapability(
  profiles: readonly AIProviderProfile[],
  capability: ProviderCapabilityKey,
): AIProviderProfile[] {
  return profiles.filter(profile => Boolean(profile.capabilities?.[capability]));
}

/** Strip OpenRouter-specific request fields for non-OpenRouter HTTP dialects. */
export function buildDialectPayload(
  kind: ProviderKind,
  payload: Record<string, unknown>,
): Record<string, unknown> {
  if (kind === 'openrouter') {
    return { ...payload };
  }
  const cleaned: Record<string, unknown> = { ...payload };
  for (const key of OPENROUTER_ONLY_KEYS) {
    delete cleaned[key];
  }
  return cleaned;
}

/** Convert provider profiles into SearchablePicker items, optionally marking missing capability as disabled. */
export function providerToPickerItems(
  profiles: readonly AIProviderProfile[],
  requiredCapability?: ProviderCapabilityKey,
): PickerItem[] {
  return profiles.map(profile => {
    const activeCaps = (Object.keys(CAPABILITY_LABELS) as ProviderCapabilityKey[])
      .filter(cap => profile.capabilities?.[cap])
      .map(cap => CAPABILITY_LABELS[cap]);
    const supportsRequired = requiredCapability ? Boolean(profile.capabilities?.[requiredCapability]) : true;
    return {
      id: profile.id,
      label: profile.name,
      category: profile.kind,
      categoryLabel: PROVIDER_KIND_LABELS[profile.kind],
      badge: PROVIDER_KIND_LABELS[profile.kind],
      badgeTone: profile.kind === 'openrouter' ? 'default' : profile.kind === 'ollama' ? 'green' : 'purple',
      description: profile.base_url,
      meta: activeCaps.length > 0 ? activeCaps.join(' · ') : 'No active capabilities',
      keywords: [profile.kind, profile.base_url, ...activeCaps],
      disabled: !supportsRequired,
    };
  });
}

/** Convert discovered models into SearchablePicker items with capability badges. */
export function discoveredModelsToPickerItems(
  models: readonly DiscoveredModel[],
  filterCapability?: ProviderCapabilityKey,
): PickerItem[] {
  const source = filterCapability ? filterModelsByCapability(models, filterCapability) : models;
  return source.map(model => {
    const caps = model.capabilities;
    const primary: ProviderCapabilityKey = caps.embeddings
      ? 'embeddings'
      : caps.rerank
        ? 'rerank'
        : caps.vision
          ? 'vision'
          : caps.late_chunking
            ? 'late_chunking'
            : 'chat';
    const allCaps = (Object.keys(CAPABILITY_LABELS) as ProviderCapabilityKey[])
      .filter(cap => caps[cap])
      .map(cap => CAPABILITY_LABELS[cap]);
    return {
      id: model.id,
      label: model.name || model.id,
      category: primary,
      categoryLabel: CAPABILITY_LABELS[primary],
      badge: CAPABILITY_LABELS[primary],
      badgeTone:
        primary === 'embeddings'
          ? 'purple'
          : primary === 'vision'
            ? 'green'
            : primary === 'rerank'
              ? 'orange'
              : 'default',
      meta: [
        allCaps.join(' · '),
        model.context_length ? `${model.context_length.toLocaleString('en-US')} ctx` : null,
      ]
        .filter(Boolean)
        .join(' · '),
      keywords: [model.id, ...allCaps],
    };
  });
}

/** Return the local-zero-cost suffix when cost_source === 'local'. */
export function formatLocalCostSuffix(costSource?: string | null, locale: Locale = 'en'): string {
  if (costSource !== 'local') return '';
  return locale === 'it' ? ' (locale)' : ' (local)';
}

export type RerankMode = 'api_rerank' | 'llm_rerank' | 'cross_encoder_local';
export type LateChunkingMode = 'off' | 'http' | 'local';

export type RerankCapabilityCheck = {
  compatible: boolean;
  warning: string | null;
  alternatives: string[];
};

/** Check whether a selected AI provider profile supports the requested reranking mode. */
export function checkRerankProviderCapability(
  mode: RerankMode,
  profile: AIProviderProfile | undefined,
  localMlAvailable = false,
  locale: Locale = 'en',
): RerankCapabilityCheck {
  const it = locale === 'it';
  if (mode === 'cross_encoder_local') {
    if (localMlAvailable) {
      return { compatible: true, warning: null, alternatives: [] };
    }
    return {
      compatible: false,
      warning: it
        ? 'La modalità cross_encoder_local richiede il pacchetto opzionale .[local-ml]. In alternativa usa api_rerank, llm_rerank o il nodo mmr.'
        : 'cross_encoder_local mode requires the optional .[local-ml] extra. Alternatively use api_rerank, llm_rerank, or the mmr node.',
      alternatives: ['api_rerank', 'llm_rerank', 'mmr'],
    };
  }
  if (!profile) {
    return { compatible: true, warning: null, alternatives: [] };
  }
  if (mode === 'api_rerank' && !profile.capabilities?.rerank) {
    return {
      compatible: false,
      warning: it
        ? `Il profilo «${profile.name}» non supporta l'endpoint /rerank. Usa la modalità locale llm_rerank oppure il nodo mmr.`
        : `Profile "${profile.name}" does not support the /rerank endpoint. Use llm_rerank mode or the mmr node instead.`,
      alternatives: ['llm_rerank', 'mmr'],
    };
  }
  if (mode === 'llm_rerank' && !profile.capabilities?.chat) {
    return {
      compatible: false,
      warning: it
        ? `Il profilo «${profile.name}» non supporta la capacità Chat richiesta da llm_rerank. Seleziona un profilo chat oppure usa il nodo mmr.`
        : `Profile "${profile.name}" does not support Chat required by llm_rerank. Select a chat profile or use the mmr node.`,
      alternatives: ['mmr'],
    };
  }
  return { compatible: true, warning: null, alternatives: [] };
}

/** Check whether workspace embedding profile or optional local-ml extra supports Late Chunking. */
export function checkLateChunkingCapability(
  mode: LateChunkingMode,
  profile: AIProviderProfile | undefined,
  localMlAvailable = false,
  locale: Locale = 'en',
): RerankCapabilityCheck {
  const it = locale === 'it';
  if (mode === 'off') {
    return { compatible: true, warning: null, alternatives: [] };
  }
  if (mode === 'local') {
    if (localMlAvailable) {
      return { compatible: true, warning: null, alternatives: [] };
    }
    return {
      compatible: false,
      warning: it
        ? 'La modalità Late Chunking locale richiede il pacchetto opzionale .[local-ml] (transformers + torch). Imposta off oppure usa un profilo HTTP con late_chunking.'
        : 'Local Late Chunking requires the optional .[local-ml] extra (transformers + torch). Set off or use an HTTP profile with late_chunking.',
      alternatives: ['off', 'http'],
    };
  }
  if (!profile) {
    return { compatible: true, warning: null, alternatives: [] };
  }
  if (!profile.capabilities?.embeddings || !profile.capabilities?.late_chunking) {
    return {
      compatible: false,
      warning: it
        ? `Il profilo embedding «${profile.name}» non supporta late_chunking=true. Imposta off, scegli un profilo TEI/Jina compatibile oppure usa local (.[local-ml]).`
        : `Embedding profile "${profile.name}" does not support late_chunking=true. Set off, pick a TEI/Jina profile, or use local (.[local-ml]).`,
      alternatives: ['off', 'local'],
    };
  }
  return { compatible: true, warning: null, alternatives: [] };
}
