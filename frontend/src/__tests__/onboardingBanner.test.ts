import { describe, expect, it } from 'vitest';
import {
  ONBOARDING_DISMISSED_STORAGE_KEY,
  dismissOnboarding,
  isOnboardingDismissed,
  resolveOnboardingReason,
} from '../onboardingBanner';

function createMemoryStorage() {
  const store = new Map<string, string>();
  return {
    store,
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      store.set(key, value);
    },
  };
}

describe('onboardingBanner', () => {
  it('resolves the active onboarding reason based on section, index, and provider status', () => {
    expect(resolveOnboardingReason({ section: 'graphs', hasIndex: false, llmConfigured: false })).toBe('missing-both');
    expect(resolveOnboardingReason({ section: 'graphs', hasIndex: false, llmConfigured: true })).toBe('missing-index');
    expect(resolveOnboardingReason({ section: 'graphs', hasIndex: true, llmConfigured: false })).toBe('missing-provider');
    expect(resolveOnboardingReason({ section: 'graphs', hasIndex: true, llmConfigured: true })).toBeNull();

    expect(resolveOnboardingReason({ section: 'documents', hasIndex: false, llmConfigured: false })).toBe('missing-provider');
    expect(resolveOnboardingReason({ section: 'documents', hasIndex: false, llmConfigured: true })).toBeNull();
    expect(resolveOnboardingReason({ section: 'knowledge', hasIndex: false, llmConfigured: true })).toBeNull();
    expect(resolveOnboardingReason({ section: 'settings', hasIndex: false, llmConfigured: false })).toBeNull();
  });

  it('persists a set of dismissed reasons and avoids whack-a-mole loops when missing-both is dismissed', () => {
    const storage = createMemoryStorage();
    expect(isOnboardingDismissed('missing-both', storage)).toBe(false);

    dismissOnboarding('missing-both', storage);
    expect(JSON.parse(storage.store.get(ONBOARDING_DISMISSED_STORAGE_KEY) ?? '[]')).toContain('missing-both');
    expect(isOnboardingDismissed('missing-both', storage)).toBe(true);
    expect(isOnboardingDismissed('missing-provider', storage)).toBe(true);
    expect(isOnboardingDismissed('missing-index', storage)).toBe(true);

    const storage2 = createMemoryStorage();
    dismissOnboarding('missing-provider', storage2);
    expect(isOnboardingDismissed('missing-provider', storage2)).toBe(true);
    expect(isOnboardingDismissed('missing-index', storage2)).toBe(false);
    dismissOnboarding('missing-index', storage2);
    expect(isOnboardingDismissed('missing-provider', storage2)).toBe(true);
    expect(isOnboardingDismissed('missing-index', storage2)).toBe(true);
  });

  it('falls back safely when storage is unavailable or throws', () => {
    const throwingStorage = {
      getItem: () => {
        throw new Error('blocked');
      },
      setItem: () => {
        throw new Error('blocked');
      },
    };
    expect(isOnboardingDismissed('missing-index', throwingStorage)).toBe(false);
    expect(() => dismissOnboarding('missing-index', throwingStorage)).not.toThrow();
    expect(isOnboardingDismissed('missing-index')).toBe(false);
    expect(() => dismissOnboarding('missing-index')).not.toThrow();
  });
});
