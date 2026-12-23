import { api } from './api';
import type { AIProviderProfile, RoleDefaults } from './providerCapabilities';
import type { Locale } from './uiPreferences';

export type DetectOllamaResult = {
  detected: boolean;
  models_count: number;
  profile: AIProviderProfile;
  roles: RoleDefaults;
  source: string;
  base_url?: string;
  assigned_roles?: string[];
  missing_embedding_model?: boolean;
};

/** Probe local Ollama on 127.0.0.1:11434, create/refresh its profile, and assign missing default roles. */
export async function detectLocalOllama(locale: Locale = 'en'): Promise<DetectOllamaResult> {
  return api<DetectOllamaResult>('/api/providers/detect-ollama', { locale });
}

/** Probe local vLLM (127.0.0.1:8000/8001/8080/8002 or custom baseUrl), refresh its profile, and assign missing roles. */
export async function detectLocalVllm(
  locale: Locale = 'en',
  baseUrl?: string,
): Promise<DetectOllamaResult> {
  const payload = baseUrl?.trim() ? { locale, base_url: baseUrl.trim() } : { locale };
  return api<DetectOllamaResult>('/api/providers/detect-vllm', payload);
}
