import { describe, expect, it } from 'vitest';
import { translateText } from '../uiPreferences';

describe('uiPreferences', () => {
  it('translates between Italian and English cleanly', () => {
    expect(translateText('it', 'Ciao', 'Hello')).toBe('Ciao');
    expect(translateText('en', 'Ciao', 'Hello')).toBe('Hello');
  });
});
