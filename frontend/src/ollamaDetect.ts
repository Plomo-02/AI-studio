import { api } from './api';
import type { AIProviderProfile, RoleDefaults } from './providerCapabilities';
import type { Locale } from './uiPreferences';

export type DetectOllamaResult = {
  detected: boolean;
  models_count: number;
  profile: AIProviderProfile;
  roles: RoleDefaults;
  source: string;
};

/** Probe local Ollama on 127.0.0.1:11434, create/refresh its profile, and assign missing default roles. */
export async function detectLocalOllama(locale: Locale = 'en'): Promise<DetectOllamaResult> {
  return api<DetectOllamaResult>('/api/providers/detect-ollama', { locale });
}
