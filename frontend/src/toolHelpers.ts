/** Pure helpers for MCP stdio argument/env parsing and Python tool schema scaffolding. */
import type { Locale } from './uiPreferences';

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
export function parseEnvJson(raw: string, locale: Locale = 'en'): Record<string, string> {
  const it = locale === 'it';
  const trimmed = raw.trim();
  if (!trimmed) return {};
  const parsed: unknown = JSON.parse(trimmed);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error(
      it
        ? 'Le variabili ambiente devono essere un oggetto JSON chiave -> valore.'
        : 'Environment variables must be a key -> value JSON object.',
    );
  }
  const result: Record<string, string> = {};
  for (const [key, val] of Object.entries(parsed)) {
    if (!key.trim() || key.includes('=')) {
      throw new Error(
        it
          ? `Nome variabile ambiente non valido: "${key}"`
          : `Invalid environment variable name: "${key}"`,
      );
    }
    if (typeof val !== 'string') {
      throw new Error(
        it
          ? `Il valore della variabile "${key}" deve essere una stringa.`
          : `Value for variable "${key}" must be a string.`,
      );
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

export type InlineSkillMode = 'on_demand' | 'always_on';
export type InlineSkillRef = { skill_id: string; mode: InlineSkillMode };
export type BuiltinToolName = 'search' | 'read_document' | 'calculator';
export type InlineToolsSpec = {
  enabled: BuiltinToolName[];
  custom_endpoint_tools: string[];
  custom_python_tools: string[];
};
export type InlineMCPConnectionRef = {
  connection_id: string;
  tools_selection: 'all' | 'subset';
  allowed_tools: string[];
  allow_writes: boolean;
};

export type ExternalToolNodeSummary = {
  id: string;
  type: 'tools' | 'mcp_tools';
  parameters: Record<string, unknown>;
};

export type ResourceCatalogs = {
  skills?: ReadonlyArray<{ id: string; name: string; description?: string }>;
  endpoints?: ReadonlyArray<{ id: string; name: string; description?: string }>;
  pythonTools?: ReadonlyArray<{ id: string; name: string; description?: string }>;
  mcpConnections?: ReadonlyArray<{ id: string; name: string; transport?: string }>;
};

export type EffectiveMCPConnection = {
  connection_id: string;
  tools_selection: 'all' | 'subset';
  allowed_tools: string[];
  allow_writes: boolean;
  sources: Array<'external' | 'inline'>;
};

export type EffectiveToolItem = {
  key: string;
  name: string;
  kind: 'builtin' | 'endpoint' | 'python' | 'mcp' | 'internal';
  source: 'inline' | 'external' | 'merged' | 'skill';
  detail?: string;
};

export type EffectiveAgentTools = {
  skills: InlineSkillRef[];
  hasLoadSkill: boolean;
  builtin: BuiltinToolName[];
  endpointToolIds: string[];
  pythonToolIds: string[];
  mcpConnections: EffectiveMCPConnection[];
  distinctMcpConnectionIds: string[];
  items: EffectiveToolItem[];
};

export type AgentConfigBadge = {
  kind: 'skill' | 'python' | 'tool' | 'mcp';
  label: string;
  title: string;
};

const VALID_BUILTINS = new Set<BuiltinToolName>(['search', 'read_document', 'calculator']);

export function normalizeInlineSkills(raw: unknown): InlineSkillRef[] {
  if (!Array.isArray(raw)) return [];
  const map = new Map<string, InlineSkillRef>();
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const rec = item as Record<string, unknown>;
    const skill_id = typeof rec.skill_id === 'string' ? rec.skill_id : '';
    if (!skill_id) continue;
    const mode: InlineSkillMode = rec.mode === 'always_on' ? 'always_on' : 'on_demand';
    const existing = map.get(skill_id);
    if (!existing || (existing.mode !== 'always_on' && mode === 'always_on')) {
      map.set(skill_id, { skill_id, mode });
    }
  }
  return [...map.values()];
}

export function normalizeInlineTools(raw: unknown): InlineToolsSpec {
  const rec = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const enabled: BuiltinToolName[] = [];
  if (Array.isArray(rec.enabled)) {
    for (const item of rec.enabled) {
      if (typeof item === 'string' && VALID_BUILTINS.has(item as BuiltinToolName) && !enabled.includes(item as BuiltinToolName)) {
        enabled.push(item as BuiltinToolName);
      }
    }
  }
  const dedupStrings = (val: unknown): string[] => {
    if (!Array.isArray(val)) return [];
    const out: string[] = [];
    for (const item of val) {
      if (typeof item === 'string' && item && !out.includes(item)) out.push(item);
    }
    return out;
  };
  return {
    enabled,
    custom_endpoint_tools: dedupStrings(rec.custom_endpoint_tools),
    custom_python_tools: dedupStrings(rec.custom_python_tools),
  };
}

export function normalizeInlineMcpConnections(raw: unknown): InlineMCPConnectionRef[] {
  if (!Array.isArray(raw)) return [];
  const out: InlineMCPConnectionRef[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const rec = item as Record<string, unknown>;
    const connection_id = typeof rec.connection_id === 'string' ? rec.connection_id : '';
    if (!connection_id) continue;
    const selection: 'all' | 'subset' =
      rec.tools_selection === 'subset' || rec.tools_selection === 'selected' ? 'subset' : 'all';
    const allowed: string[] = [];
    if (Array.isArray(rec.allowed_tools)) {
      for (const t of rec.allowed_tools) {
        if (typeof t === 'string' && t && !allowed.includes(t)) allowed.push(t);
      }
    }
    out.push({
      connection_id,
      tools_selection: selection,
      allowed_tools: allowed,
      allow_writes: Boolean(rec.allow_writes),
    });
  }
  return out;
}

export function collectConnectedToolNodes(
  graph: {
    nodes: ReadonlyArray<{ id: string; type: string; parameters: Record<string, unknown> }>;
    edges: ReadonlyArray<{ source: string; target: string; target_port: string }>;
  },
  agentNodeId: string,
): ExternalToolNodeSummary[] {
  const byId = new Map(graph.nodes.map(n => [n.id, n]));
  const seen = new Set<string>();
  const pending = [agentNodeId];
  while (pending.length > 0) {
    const target = pending.shift()!;
    const ports = target === agentNodeId ? new Set(['tools', 'mcp']) : new Set(['a', 'b']);
    for (const edge of graph.edges) {
      if (edge.target === target && ports.has(edge.target_port) && !seen.has(edge.source) && byId.has(edge.source)) {
        seen.add(edge.source);
        if (byId.get(edge.source)!.type === 'tools_merge') {
          pending.push(edge.source);
        }
      }
    }
  }
  const result: ExternalToolNodeSummary[] = [];
  for (const node of graph.nodes) {
    if (seen.has(node.id) && (node.type === 'tools' || node.type === 'mcp_tools')) {
      result.push({ id: node.id, type: node.type, parameters: node.parameters ?? {} });
    }
  }
  return result;
}

function sourceKind(hasExt: boolean, hasInline: boolean): 'external' | 'inline' | 'merged' {
  if (hasExt && hasInline) return 'merged';
  return hasExt ? 'external' : 'inline';
}

export function computeEffectiveAgentTools(
  agentParameters: Record<string, unknown>,
  connectedExternalNodes: readonly ExternalToolNodeSummary[] = [],
  catalogs: ResourceCatalogs = {},
  locale: Locale = 'en',
): EffectiveAgentTools {
  const it = locale === 'it';
  const skills = normalizeInlineSkills(agentParameters.skills);
  const hasLoadSkill = skills.some(s => s.mode === 'on_demand');
  const inlineTools = normalizeInlineTools(agentParameters.inline_tools);
  const inlineMcp = normalizeInlineMcpConnections(agentParameters.inline_mcp_connections);

  const extBuiltins = new Set<BuiltinToolName>();
  const extEndpoints = new Set<string>();
  const builtinOrder: BuiltinToolName[] = [];
  const endpointOrder: string[] = [];
  const pythonOrder: string[] = [...inlineTools.custom_python_tools];

  const mcpMap = new Map<string, EffectiveMCPConnection>();

  const pushUnique = <T extends string>(arr: T[], val: T) => {
    if (!arr.includes(val)) arr.push(val);
  };

  for (const ext of connectedExternalNodes) {
    if (ext.type === 'tools') {
      const enabled = Array.isArray(ext.parameters.enabled) ? ext.parameters.enabled : [];
      for (const item of enabled) {
        if (typeof item === 'string' && VALID_BUILTINS.has(item as BuiltinToolName)) {
          extBuiltins.add(item as BuiltinToolName);
          pushUnique(builtinOrder, item as BuiltinToolName);
        }
      }
      const custom = Array.isArray(ext.parameters.custom_tools) ? ext.parameters.custom_tools : [];
      for (const id of custom) {
        if (typeof id === 'string' && id) {
          extEndpoints.add(id);
          pushUnique(endpointOrder, id);
        }
      }
    } else if (ext.type === 'mcp_tools') {
      const connId = typeof ext.parameters.connection_id === 'string' ? ext.parameters.connection_id : '';
      if (!connId) continue;
      const selection: 'all' | 'subset' =
        ext.parameters.tools_selection === 'selected' || ext.parameters.tools_selection === 'subset'
          ? 'subset'
          : 'all';
      const allowed = Array.isArray(ext.parameters.allowed_tools)
        ? ext.parameters.allowed_tools.filter((x): x is string => typeof x === 'string' && Boolean(x))
        : [];
      const allowWrites = Boolean(ext.parameters.allow_writes);
      mergeMcpEntry(mcpMap, {
        connection_id: connId,
        tools_selection: selection,
        allowed_tools: allowed,
        allow_writes: allowWrites,
        source: 'external',
      });
    }
  }

  const inlineBuiltinSet = new Set(inlineTools.enabled);
  for (const item of inlineTools.enabled) {
    pushUnique(builtinOrder, item);
  }
  const inlineEndpointSet = new Set(inlineTools.custom_endpoint_tools);
  for (const id of inlineTools.custom_endpoint_tools) {
    pushUnique(endpointOrder, id);
  }
  for (const ref of inlineMcp) {
    mergeMcpEntry(mcpMap, {
      connection_id: ref.connection_id,
      tools_selection: ref.tools_selection,
      allowed_tools: ref.allowed_tools,
      allow_writes: ref.allow_writes,
      source: 'inline',
    });
  }

  const endpointNames = new Map((catalogs.endpoints ?? []).map(e => [e.id, e.name]));
  const pythonNames = new Map((catalogs.pythonTools ?? []).map(p => [p.id, p.name]));
  const mcpNames = new Map((catalogs.mcpConnections ?? []).map(m => [m.id, m]));

  const items: EffectiveToolItem[] = [];
  if (hasLoadSkill) {
    const onDemandCount = skills.filter(s => s.mode === 'on_demand').length;
    items.push({
      key: 'internal:load_skill',
      name: 'load_skill',
      kind: 'internal',
      source: 'skill',
      detail: `${onDemandCount} skill on-demand`,
    });
  }
  for (const b of builtinOrder) {
    items.push({
      key: `builtin:${b}`,
      name: b,
      kind: 'builtin',
      source: sourceKind(extBuiltins.has(b), inlineBuiltinSet.has(b)),
    });
  }
  for (const id of endpointOrder) {
    items.push({
      key: `endpoint:${id}`,
      name: endpointNames.get(id) ?? `endpoint_${id.slice(0, 8)}`,
      kind: 'endpoint',
      source: sourceKind(extEndpoints.has(id), inlineEndpointSet.has(id)),
      detail: 'HTTP POST',
    });
  }
  for (const id of pythonOrder) {
    items.push({
      key: `python:${id}`,
      name: pythonNames.get(id) ?? `python_${id.slice(0, 8)}`,
      kind: 'python',
      source: 'inline',
      detail: 'Python -I',
    });
  }
  const mcpConnections = [...mcpMap.values()];
  for (const mcp of mcpConnections) {
    const meta = mcpNames.get(mcp.connection_id);
    const transportLabel = meta?.transport === 'stdio' ? 'stdio' : 'HTTP';
    const scopeLabel =
      mcp.tools_selection === 'subset'
        ? it
          ? `${mcp.allowed_tools.length} selezionati`
          : `${mcp.allowed_tools.length} selected`
        : it
          ? 'tutti i tool'
          : 'all tools';
    const writeSuffix = mcp.allow_writes
      ? it
        ? ' · scritture attive'
        : ' · writes enabled'
      : it
        ? ' · sola lettura'
        : ' · read-only';
    items.push({
      key: `mcp:${mcp.connection_id}`,
      name: meta?.name ?? `MCP ${mcp.connection_id.slice(0, 8)}`,
      kind: 'mcp',
      source: sourceKind(mcp.sources.includes('external'), mcp.sources.includes('inline')),
      detail: `${transportLabel} · ${scopeLabel}${writeSuffix}`,
    });
  }

  return {
    skills,
    hasLoadSkill,
    builtin: builtinOrder,
    endpointToolIds: endpointOrder,
    pythonToolIds: pythonOrder,
    mcpConnections,
    distinctMcpConnectionIds: mcpConnections.map(m => m.connection_id),
    items,
  };
}

function mergeMcpEntry(
  map: Map<string, EffectiveMCPConnection>,
  entry: {
    connection_id: string;
    tools_selection: 'all' | 'subset';
    allowed_tools: string[];
    allow_writes: boolean;
    source: 'external' | 'inline';
  },
) {
  const existing = map.get(entry.connection_id);
  if (!existing) {
    map.set(entry.connection_id, {
      connection_id: entry.connection_id,
      tools_selection: entry.tools_selection,
      allowed_tools: [...new Set(entry.allowed_tools)],
      allow_writes: entry.allow_writes,
      sources: [entry.source],
    });
    return;
  }
  const sources = existing.sources.includes(entry.source)
    ? existing.sources
    : [...existing.sources, entry.source];
  const mergedSelection: 'all' | 'subset' =
    existing.tools_selection === 'all' || entry.tools_selection === 'all' ? 'all' : 'subset';
  const mergedAllowed =
    mergedSelection === 'all'
      ? []
      : [...new Set([...existing.allowed_tools, ...entry.allowed_tools])];
  map.set(entry.connection_id, {
    connection_id: entry.connection_id,
    tools_selection: mergedSelection,
    allowed_tools: mergedAllowed,
    allow_writes: existing.allow_writes || entry.allow_writes,
    sources,
  });
}

export function summarizeAgentBadges(
  agentParameters: Record<string, unknown>,
  connectedExternalNodes: readonly ExternalToolNodeSummary[] = [],
  locale: Locale = 'en',
): AgentConfigBadge[] {
  const it = locale === 'it';
  const effective = computeEffectiveAgentTools(agentParameters, connectedExternalNodes, {}, locale);
  const badges: AgentConfigBadge[] = [];
  if (effective.skills.length > 0) {
    badges.push({
      kind: 'skill',
      label: `${effective.skills.length} skill`,
      title:
        effective.skills.length === 1
          ? it
            ? '1 skill collegata'
            : '1 attached skill'
          : it
            ? `${effective.skills.length} skill collegate`
            : `${effective.skills.length} attached skills`,
    });
  }
  if (effective.pythonToolIds.length > 0) {
    badges.push({
      kind: 'python',
      label: `${effective.pythonToolIds.length} py`,
      title:
        effective.pythonToolIds.length === 1
          ? it
            ? '1 script Python custom'
            : '1 custom Python script'
          : it
            ? `${effective.pythonToolIds.length} script Python custom`
            : `${effective.pythonToolIds.length} custom Python scripts`,
    });
  }
  const toolsCount = effective.builtin.length + effective.endpointToolIds.length;
  if (toolsCount > 0) {
    badges.push({
      kind: 'tool',
      label: `${toolsCount} tool`,
      title:
        toolsCount === 1
          ? it
            ? '1 strumento integrato o HTTP'
            : '1 built-in or HTTP tool'
          : it
            ? `${toolsCount} strumenti integrati o HTTP`
            : `${toolsCount} built-in or HTTP tools`,
    });
  }
  if (effective.distinctMcpConnectionIds.length > 0) {
    badges.push({
      kind: 'mcp',
      label: `${effective.distinctMcpConnectionIds.length} MCP`,
      title:
        effective.distinctMcpConnectionIds.length === 1
          ? '1 MCP server'
          : it
            ? `${effective.distinctMcpConnectionIds.length} server MCP`
            : `${effective.distinctMcpConnectionIds.length} MCP servers`,
    });
  }
  return badges;
}
