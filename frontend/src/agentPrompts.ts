import type { Graph, GraphNode } from './graphTypes';

export const AGENT_CONTEXT_KEYS = [
  'question',
  'previous',
  'data',
  'sources',
  'conversation_memory',
  'review_feedback',
] as const;

export type AgentContextKey = (typeof AGENT_CONTEXT_KEYS)[number];

export interface AvailablePromptVariable {
  token: string;
  key: AgentContextKey;
  connected: boolean;
  sourceNodeId?: string;
  fieldType?: string;
}

const TEMPLATE_VAR_RE = /\{\{\s*([A-Za-z][A-Za-z0-9_.]*)\s*\}\}/g;
const KNOWN_KEY_SET = new Set<string>(AGENT_CONTEXT_KEYS);

function collectUpstreamDataFields(
  upstream: GraphNode | undefined,
  sourcePort: string,
): Array<{ name: string; fieldType?: string }> {
  if (!upstream) return [];
  const params = (upstream.parameters ?? {}) as Record<string, unknown>;
  if (sourcePort === 'data' && Array.isArray(params.output_fields)) {
    return params.output_fields
      .filter((item): item is { name: string; type?: string } => Boolean(item && typeof item === 'object' && typeof (item as { name?: unknown }).name === 'string'))
      .map(item => ({ name: item.name, fieldType: typeof item.type === 'string' ? item.type : undefined }));
  }
  const schema = params.output_schema;
  if (schema && typeof schema === 'object' && !Array.isArray(schema)) {
    const props = (schema as { properties?: unknown }).properties;
    if (props && typeof props === 'object' && !Array.isArray(props)) {
      return Object.entries(props as Record<string, unknown>).map(([name, def]) => ({
        name,
        fieldType:
          def && typeof def === 'object' && typeof (def as { type?: unknown }).type === 'string'
            ? String((def as { type: string }).type)
            : undefined,
      }));
    }
  }
  return [];
}

export function collectAgentPromptVariables(
  graph: Graph | undefined,
  nodeId: string | undefined,
  kind: string,
  hasMemory: boolean,
): AvailablePromptVariable[] {
  const edges = graph && nodeId ? graph.edges.filter(e => e.target === nodeId) : [];
  const nodeById = new Map((graph?.nodes ?? []).map(n => [n.id, n]));

  const queryEdge = edges.find(e => e.target_port === 'query');
  const previousEdge = edges.find(e => e.target_port === 'previous');
  const dataEdges = edges.filter(e => e.target_port === 'data');
  const sourceEdge = edges.find(e => e.target_port === 'evidence' || e.target_port === 'index');

  const selfNode = nodeId ? nodeById.get(nodeId) : undefined;
  const inlineTools = (selfNode?.parameters?.inline_tools as { enabled?: unknown } | undefined)?.enabled;
  const hasInlineSearch = Array.isArray(inlineTools) && inlineTools.includes('search');
  const sourcesConnected = Boolean(sourceEdge) || kind === 'self_rag' || hasInlineSearch;

  const result: AvailablePromptVariable[] = [
    { token: 'question', key: 'question', connected: Boolean(queryEdge), sourceNodeId: queryEdge?.source },
    { token: 'previous', key: 'previous', connected: Boolean(previousEdge), sourceNodeId: previousEdge?.source },
    { token: 'data', key: 'data', connected: dataEdges.length > 0, sourceNodeId: dataEdges[0]?.source },
  ];

  const seenDataFields = new Set<string>();
  for (const edge of dataEdges) {
    const fields = collectUpstreamDataFields(nodeById.get(edge.source), edge.source_port);
    for (const field of fields) {
      if (!field.name || seenDataFields.has(field.name)) continue;
      seenDataFields.add(field.name);
      result.push({
        token: `data.${field.name}`,
        key: 'data',
        connected: true,
        sourceNodeId: edge.source,
        fieldType: field.fieldType,
      });
    }
  }

  result.push(
    { token: 'sources', key: 'sources', connected: sourcesConnected, sourceNodeId: sourceEdge?.source },
    { token: 'conversation_memory', key: 'conversation_memory', connected: hasMemory },
    { token: 'review_feedback', key: 'review_feedback', connected: kind === 'agent_loop' },
  );

  return result;
}

export function extractPromptVariables(template: string): string[] {
  const seen = new Set<string>();
  const ordered: string[] = [];
  for (const match of template.matchAll(TEMPLATE_VAR_RE)) {
    const token = match[1];
    if (token && !seen.has(token)) {
      seen.add(token);
      ordered.push(token);
    }
  }
  return ordered;
}

export function findUnconnectedPromptVariables(
  template: string,
  variables: AvailablePromptVariable[],
): string[] {
  const byToken = new Map(variables.map(v => [v.token, v]));
  const dataSubfields = variables.filter(v => v.token.startsWith('data.'));
  const dataVar = byToken.get('data');

  return extractPromptVariables(template).filter(token => {
    const exact = byToken.get(token);
    if (exact) return !exact.connected;

    if (token.startsWith('data.')) {
      if (!dataVar?.connected) return true;
      const topField = `data.${token.split('.')[1] ?? ''}`;
      if (byToken.has(topField)) return false;
      return dataSubfields.length > 0;
    }

    return false;
  });
}

export function insertPromptVariable(
  current: string,
  token: string,
  selectionStart?: number | null,
  selectionEnd?: number | null,
): { value: string; cursor: number } {
  const start = selectionStart ?? current.length;
  const end = selectionEnd ?? start;
  const before = current.slice(0, start);
  const after = current.slice(end);
  const needsLeadingSpace = before.length > 0 && !/\s$/.test(before);
  const insertion = `${needsLeadingSpace ? ' ' : ''}{{${token}}}`;
  const value = `${before}${insertion}${after}`;
  return {
    value,
    cursor: before.length + insertion.length,
  };
}

export function resolveContextInputs(raw: unknown): AgentContextKey[] {
  if (!Array.isArray(raw)) return [...AGENT_CONTEXT_KEYS];
  const unique: AgentContextKey[] = [];
  for (const item of raw) {
    if (typeof item === 'string' && KNOWN_KEY_SET.has(item) && !unique.includes(item as AgentContextKey)) {
      unique.push(item as AgentContextKey);
    }
  }
  return unique;
}
