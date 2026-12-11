import { describe, expect, it } from 'vitest';
import { parseRepeatInitialState } from '../RepeatNodeFields';

describe('repeat initial state', () => {
  it('accepts a JSON object and rejects non-object or invalid JSON', () => {
    expect(parseRepeatInitialState('{"draft":"first"}')).toEqual({ draft: 'first' });
    expect(() => parseRepeatInitialState('[]')).toThrow('JSON object');
    expect(() => parseRepeatInitialState('{')).toThrow();
  });
});
