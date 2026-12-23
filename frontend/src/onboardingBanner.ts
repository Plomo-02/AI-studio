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

function readDismissedSet(storage: Pick<Storage, 'getItem'>): Set<string> {
  try {
    const raw = storage.getItem(ONBOARDING_DISMISSED_STORAGE_KEY);
    if (!raw) return new Set();
    if (raw.startsWith('[')) {
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? new Set(parsed.map(String)) : new Set();
    }
    return new Set([raw]);
  } catch {
    return new Set();
  }
}

export function isOnboardingDismissed(
  reason: OnboardingReason,
  storage: Pick<Storage, 'getItem'> | null = getDefaultStorage(),
): boolean {
  if (!storage) return false;
  const dismissed = readDismissedSet(storage);
  if (dismissed.has(reason)) return true;
  if (dismissed.has('missing-both')) {
    return reason === 'missing-index' || reason === 'missing-provider';
  }
  return false;
}

export function dismissOnboarding(
  reason: OnboardingReason,
  storage: Pick<Storage, 'getItem' | 'setItem'> | null = getDefaultStorage(),
): void {
  if (!storage) return;
  try {
    const dismissed = readDismissedSet(storage);
    dismissed.add(reason);
    storage.setItem(ONBOARDING_DISMISSED_STORAGE_KEY, JSON.stringify([...dismissed]));
  } catch {
    // Ignore storage failures in restricted browser environments.
  }
}
