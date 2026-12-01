import { describe, expect, it } from 'vitest';
import {
  ADVISOR_BETA_STORAGE_KEY,
  isAdvisorBetaEnabled,
  parseSectionFromHash,
  sanitizeSection,
  sectionToHash,
  setAdvisorBetaEnabled,
} from '../navigation';

describe('navigation helpers', () => {
  it('maps each section to its canonical hash', () => {
    expect(sectionToHash('graphs')).toBe('#/flowgraph');
    expect(sectionToHash('documents')).toBe('#/documents');
    expect(sectionToHash('playground')).toBe('#/playground');
    expect(sectionToHash('knowledge')).toBe('#/knowledge');
    expect(sectionToHash('golden')).toBe('#/golden');
    expect(sectionToHash('settings')).toBe('#/settings');
    expect(sectionToHash('advisor', true)).toBe('#/advisor');
  });

  it('guards advisor hash when beta toggle is disabled', () => {
    expect(sectionToHash('advisor', false)).toBe('#/flowgraph');
    expect(sanitizeSection('advisor', false)).toBe('graphs');
    expect(sanitizeSection('advisor', true)).toBe('advisor');
  });

  it('parses valid hashes and falls back to flowgraph on invalid or empty hashes', () => {
    expect(parseSectionFromHash('#/flowgraph')).toBe('graphs');
    expect(parseSectionFromHash('#/documents')).toBe('documents');
    expect(parseSectionFromHash('#/playground')).toBe('playground');
    expect(parseSectionFromHash('#/knowledge')).toBe('knowledge');
    expect(parseSectionFromHash('#/golden')).toBe('golden');
    expect(parseSectionFromHash('#/settings')).toBe('settings');
    expect(parseSectionFromHash('#/SETTINGS/')).toBe('settings');
    expect(parseSectionFromHash('documents')).toBe('documents');
    expect(parseSectionFromHash('')).toBe('graphs');
    expect(parseSectionFromHash('#/')).toBe('graphs');
    expect(parseSectionFromHash('#/non-existent')).toBe('graphs');
  });

  it('blocks #/advisor hash unless advisorEnabled is true', () => {
    expect(parseSectionFromHash('#/advisor')).toBe('graphs');
    expect(parseSectionFromHash('#/advisor', { advisorEnabled: false })).toBe('graphs');
    expect(parseSectionFromHash('#/advisor', { advisorEnabled: true })).toBe('advisor');
  });

  it('reads and writes advisor beta preference via storage', () => {
    const store = new Map<string, string>();
    const storage = {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => {
        store.set(key, value);
      },
    };

    expect(isAdvisorBetaEnabled(storage)).toBe(false);
    setAdvisorBetaEnabled(true, storage);
    expect(store.get(ADVISOR_BETA_STORAGE_KEY)).toBe('true');
    expect(isAdvisorBetaEnabled(storage)).toBe(true);
    setAdvisorBetaEnabled(false, storage);
    expect(isAdvisorBetaEnabled(storage)).toBe(false);
  });
});
