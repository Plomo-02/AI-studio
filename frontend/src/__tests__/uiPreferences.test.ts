import { describe, expect, it } from 'vitest';
import { readStorage, readStoredLocale, readStoredTheme, translateText, writeStorage } from '../uiPreferences';

describe('uiPreferences', () => {
  it('translates between Italian and English cleanly', () => {
    expect(translateText('it', 'Ciao', 'Hello')).toBe('Ciao');
    expect(translateText('en', 'Ciao', 'Hello')).toBe('Hello');
  });

  it('safely falls back when window/localStorage are unavailable or unset', () => {
    expect(readStorage('missing.key')).toBeNull();
    expect(() => writeStorage('missing.key', 'value')).not.toThrow();
    expect(readStoredTheme()).toBe('light');
    expect(readStoredLocale()).toBe('en');
  });
});
