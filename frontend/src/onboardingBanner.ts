import type { WorkspaceSection } from './navigation';
import { userStorage } from './userStorage';

export const ONBOARDING_DISMISSED_STORAGE_KEY = 'raglab.onboarding.dismissed_reason';

export type OnboardingReason = 'missing-both' | 'missing-index' | 'missing-provider';

export function resolveOnboardingReason({
  section,
  hasIndex,
  llmConfigured,
}: {
  section: WorkspaceSection;
  hasIndex: boolean;
  llmConfigured: boolean;
}): OnboardingReason | null {
  const missingIndexOnLanding = !hasIndex && !['documents', 'settings', 'knowledge'].includes(section);
  const missingProvider = !llmConfigured && section !== 'settings';
  if (missingIndexOnLanding && missingProvider) return 'missing-both';
  if (missingIndexOnLanding) return 'missing-index';
  if (missingProvider) return 'missing-provider';
  return null;
}

function getDefaultStorage(): Pick<Storage, 'getItem' | 'setItem'> | null {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return null;
    return userStorage;
  } catch {
    return null;
  }
}

export function isOnboardingDismissed(
  reason: OnboardingReason,
  storage: Pick<Storage, 'getItem'> | null = getDefaultStorage(),
): boolean {
  if (!storage) return false;
  try {
    return storage.getItem(ONBOARDING_DISMISSED_STORAGE_KEY) === reason;
  } catch {
    return false;
  }
}

export function dismissOnboarding(
  reason: OnboardingReason,
  storage: Pick<Storage, 'setItem'> | null = getDefaultStorage(),
): void {
  if (!storage) return;
  try {
    storage.setItem(ONBOARDING_DISMISSED_STORAGE_KEY, reason);
  } catch {
    // Ignore storage failures in restricted browser environments.
  }
}
