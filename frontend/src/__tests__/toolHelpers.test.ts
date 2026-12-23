import { describe, expect, it } from 'vitest';
import {
  collectConnectedToolNodes,
  computeEffectiveAgentTools,
  formatStdioArgs,
  parseEnvJson,
  parseStdioArgs,
  starterArgsFromSchema,
  summarizeAgentBadges,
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

  it('collects connected external tool nodes through tools_merge and deduplicates effective agent tools', () => {
    const graph = {
      nodes: [
        { id: 'q', type: 'query', parameters: {} },
        { id: 't1', type: 'tools', parameters: { enabled: ['calculator', 'search'], custom_tools: ['ep1'] } },
        {
          id: 'm1',
          type: 'mcp_tools',
          parameters: { connection_id: 'mcp1', tools_selection: 'all', allow_writes: false },
        },
        { id: 'tm', type: 'tools_merge', parameters: {} },
        {
          id: 'ag',
          type: 'react_agent',
          parameters: {
            skills: [
              { skill_id: 'sk1', mode: 'on_demand' },
              { skill_id: 'sk2', mode: 'always_on' },
              { skill_id: 'sk1', mode: 'always_on' },
            ],
            inline_tools: {
              enabled: ['calculator', 'read_document'],
              custom_endpoint_tools: ['ep1', 'ep2'],
              custom_python_tools: ['py1'],
            },
            inline_mcp_connections: [
              { connection_id: 'mcp1', tools_selection: 'all', allowed_tools: [], allow_writes: false },
              { connection_id: 'mcp2', tools_selection: 'subset', allowed_tools: ['query_db'], allow_writes: true },
            ],
          },
        },
      ],
      edges: [
        { source: 'q', target: 'ag', target_port: 'query' },
        { source: 't1', target: 'tm', target_port: 'a' },
        { source: 'm1', target: 'tm', target_port: 'b' },
        { source: 'tm', target: 'ag', target_port: 'tools' },
      ],
    };

    const external = collectConnectedToolNodes(graph, 'ag');
    expect(external.map(n => n.id)).toEqual(['t1', 'm1']);

    const effective = computeEffectiveAgentTools(graph.nodes[4].parameters, external, {
      skills: [
        { id: 'sk1', name: 'audit-skill' },
        { id: 'sk2', name: 'style-skill' },
      ],
      endpoints: [
        { id: 'ep1', name: 'shared_ep' },
        { id: 'ep2', name: 'inline_ep' },
      ],
      pythonTools: [{ id: 'py1', name: 'py_calc' }],
      mcpConnections: [
        { id: 'mcp1', name: 'Local Stdio', transport: 'stdio' },
        { id: 'mcp2', name: 'Remote HTTP', transport: 'http' },
      ],
    });

    expect(effective.skills).toEqual([
      { skill_id: 'sk1', mode: 'always_on' },
      { skill_id: 'sk2', mode: 'always_on' },
    ]);
    expect(effective.hasLoadSkill).toBe(false);
    expect(effective.builtin).toEqual(['calculator', 'search', 'read_document']);
    expect(effective.endpointToolIds).toEqual(['ep1', 'ep2']);
    expect(effective.pythonToolIds).toEqual(['py1']);
    expect(effective.distinctMcpConnectionIds).toEqual(['mcp1', 'mcp2']);
    expect(effective.mcpConnections).toHaveLength(2);
    expect(effective.mcpConnections[0].sources).toEqual(['external', 'inline']);
    expect(effective.items.find(i => i.name === 'calculator')?.source).toBe('merged');
    expect(effective.items.find(i => i.name === 'shared_ep')?.source).toBe('merged');
    expect(effective.items.find(i => i.name === 'py_calc')?.source).toBe('inline');

    const badges = summarizeAgentBadges(graph.nodes[4].parameters, external);
    expect(badges.map(b => b.label)).toEqual(['2 skill', '1 py', '5 tool', '2 MCP']);
  });

  it('adds internal load_skill when at least one on_demand skill is attached', () => {
    const effective = computeEffectiveAgentTools(
      {
        skills: [{ skill_id: 'sk_od', mode: 'on_demand' }],
      },
      [],
      { skills: [{ id: 'sk_od', name: 'checklist' }] },
    );
    expect(effective.hasLoadSkill).toBe(true);
    expect(effective.items[0]).toMatchObject({
      name: 'load_skill',
      kind: 'internal',
      source: 'skill',
    });
    expect(summarizeAgentBadges({ skills: [{ skill_id: 'sk_od', mode: 'on_demand' }] })).toEqual([
      { kind: 'skill', label: '1 skill', title: '1 attached skill' },
    ]);
    expect(summarizeAgentBadges({ skills: [{ skill_id: 'sk_od', mode: 'on_demand' }] }, [], 'it')).toEqual([
      { kind: 'skill', label: '1 skill', title: '1 skill collegata' },
    ]);
  });
});
