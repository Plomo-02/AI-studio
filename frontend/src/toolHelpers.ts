/** Pure helpers for MCP stdio argument/env parsing and Python tool schema scaffolding. */

/** Split a shell-style argument string into an array of CLI arguments, honoring quotes. */
export function parseStdioArgs(raw: string): string[] {
  const tokens: string[] = [];
  let current = '';
  let quote: '"' | "'" | null = null;
  let escaping = false;

  for (const ch of raw.trim()) {
    if (escaping) {
      current += ch;
      escaping = false;
      continue;
    }
    if (ch === '\\' && quote !== "'") {
      escaping = true;
      continue;
    }
    if (quote) {
      if (ch === quote) {
        quote = null;
      } else {
        current += ch;
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (/\s/.test(ch)) {
      if (current.length > 0) {
        tokens.push(current);
        current = '';
      }
      continue;
    }
    current += ch;
  }
  if (escaping) {
    current += '\\';
  }
  if (current.length > 0) {
    tokens.push(current);
  }
  return tokens;
}

/** Format an array of CLI arguments back into a readable single-line string. */
export function formatStdioArgs(args: readonly string[] | undefined): string {
  if (!args || args.length === 0) return '';
  return args
    .map(arg => (/[\s"'\\]/.test(arg) ? JSON.stringify(arg) : arg))
    .join(' ');
}

/** Parse and validate an env JSON object mapping string keys to string values. */
export function parseEnvJson(raw: string): Record<string, string> {
  const trimmed = raw.trim();
  if (!trimmed) return {};
  const parsed: unknown = JSON.parse(trimmed);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('Le variabili ambiente devono essere un oggetto JSON chiave -> valore.');
  }
  const result: Record<string, string> = {};
  for (const [key, val] of Object.entries(parsed)) {
    if (!key.trim() || key.includes('=')) {
      throw new Error(`Nome variabile ambiente non valido: "${key}"`);
    }
    if (typeof val !== 'string') {
      throw new Error(`Il valore della variabile "${key}" deve essere una stringa.`);
    }
    result[key.trim()] = val;
  }
  return result;
}

/** Generate a starter JSON arguments object from a JSON Schema object definition. */
export function starterArgsFromSchema(schema: Record<string, unknown> | undefined): string {
  const properties = schema?.properties;
  if (!properties || typeof properties !== 'object' || Array.isArray(properties)) {
    return '{}';
  }
  const sample: Record<string, unknown> = {};
  for (const [key, def] of Object.entries(properties)) {
    if (!def || typeof def !== 'object') {
      sample[key] = '';
      continue;
    }
    const prop = def as Record<string, unknown>;
    if ('default' in prop) {
      sample[key] = prop.default;
      continue;
    }
    switch (prop.type) {
      case 'number':
      case 'integer':
        sample[key] = 0;
        break;
      case 'boolean':
        sample[key] = false;
        break;
      case 'array':
        sample[key] = [];
        break;
      case 'object':
        sample[key] = {};
        break;
      default:
        sample[key] = '';
    }
  }
  return JSON.stringify(sample, null, 2);
}
