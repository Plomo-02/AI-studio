import { describe, expect, it } from 'vitest';
import {
  formatStdioArgs,
  parseEnvJson,
  parseStdioArgs,
  starterArgsFromSchema,
} from '../toolHelpers';

describe('toolHelpers', () => {
  it('parses and formats stdio CLI arguments with quoted tokens', () => {
    const parsed = parseStdioArgs('-m my_server --root "/tmp/my dir" --flag=\'a b\'');
    expect(parsed).toEqual(['-m', 'my_server', '--root', '/tmp/my dir', '--flag=a b']);
    expect(formatStdioArgs(parsed)).toBe('-m my_server --root "/tmp/my dir" "--flag=a b"');
    expect(parseStdioArgs('   ')).toEqual([]);
  });

  it('validates env JSON objects strictly as string maps', () => {
    expect(parseEnvJson('')).toEqual({});
    expect(parseEnvJson('{"API_KEY": "secret", "MODE": "local"}')).toEqual({
      API_KEY: 'secret',
      MODE: 'local',
    });
    expect(() => parseEnvJson('[]')).toThrow();
    expect(() => parseEnvJson('{"BAD=KEY": "1"}')).toThrow();
    expect(() => parseEnvJson('{"NUM": 42}')).toThrow();
  });

  it('scaffolds starter JSON args from Draft 2020-12 schema properties', () => {
    const raw = starterArgsFromSchema({
      type: 'object',
      properties: {
        query: { type: 'string' },
        limit: { type: 'integer', default: 5 },
        strict: { type: 'boolean' },
      },
    });
    expect(JSON.parse(raw)).toEqual({
      query: '',
      limit: 5,
      strict: false,
    });
  });
});
