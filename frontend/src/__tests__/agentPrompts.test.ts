import { describe, expect, it } from 'vitest';
import type { Graph } from '../graphTypes';
import {
  AGENT_CONTEXT_KEYS,
  collectAgentPromptVariables,
  extractPromptVariables,
  findUnconnectedPromptVariables,
  insertPromptVariable,
  resolveContextInputs,
} from '../agentPrompts';

describe('agentPrompts', () => {
  const sampleGraph: Graph = {
    schema_version: 1,
    kind: 'query',
    nodes: [
      { id: 'q', type: 'query', parameters: {} },
      { id: 'ret', type: 'retrieve', parameters: {} },
      {
        id: 'upstream_agent',
        type: 'agent',
        parameters: {
          output_fields: [
            { name: 'score', type: 'Integer' },
            { name: 'approved', type: 'Boolean' },
          ],
        },
      },
      { id: 'target_agent', type: 'react_agent', parameters: {} },
    ],
    edges: [
      { source: 'q', source_port: 'query', target: 'target_agent', target_port: 'query' },
      { source: 'ret', source_port: 'evidence', target: 'target_agent', target_port: 'evidence' },
      { source: 'upstream_agent', source_port: 'data', target: 'target_agent', target_port: 'data' },
    ],
    layout: {},
  };

  it('collects connected and unconnected variables including upstream data fields', () => {
    const vars = collectAgentPromptVariables(sampleGraph, 'target_agent', 'react_agent', false);

    const byToken = Object.fromEntries(vars.map(v => [v.token, v]));
    expect(byToken.question).toMatchObject({ connected: true, sourceNodeId: 'q' });
    expect(byToken.sources).toMatchObject({ connected: true, sourceNodeId: 'ret' });
    expect(byToken.data).toMatchObject({ connected: true, sourceNodeId: 'upstream_agent' });
    expect(byToken['data.score']).toMatchObject({
      connected: true,
      sourceNodeId: 'upstream_agent',
      fieldType: 'Integer',
    });
    expect(byToken['data.approved']).toMatchObject({
      connected: true,
      sourceNodeId: 'upstream_agent',
      fieldType: 'Boolean',
    });
    expect(byToken.previous.connected).toBe(false);
    expect(byToken.conversation_memory.connected).toBe(false);
    expect(byToken.review_feedback.connected).toBe(false);
  });

  it('detects loop review_feedback, memory, and python/http output_schema properties', () => {
    const graphWithPy: Graph = {
      schema_version: 1,
      kind: 'query',
      nodes: [
        {
          id: 'py1',
          type: 'python',
          parameters: { output_schema: { type: 'object', properties: { total: { type: 'number' } } } },
        },
        { id: 'loop1', type: 'agent_loop', parameters: {} },
      ],
      edges: [{ source: 'py1', source_port: 'data', target: 'loop1', target_port: 'data' }],
      layout: {},
    };

    const vars = collectAgentPromptVariables(graphWithPy, 'loop1', 'agent_loop', true);
    const byToken = Object.fromEntries(vars.map(v => [v.token, v]));
    expect(byToken.conversation_memory.connected).toBe(true);
    expect(byToken.review_feedback.connected).toBe(true);
    expect(byToken['data.total']).toMatchObject({
      connected: true,
      sourceNodeId: 'py1',
      fieldType: 'number',
    });
  });

  it('extracts variables and flags unconnected placeholders in user prompt templates', () => {
    const vars = collectAgentPromptVariables(sampleGraph, 'target_agent', 'react_agent', false);
    const tpl = 'Usa {{question}}, {{data.score}}, {{data.missing}}, {{previous}} e {{question}}';
    expect(extractPromptVariables(tpl)).toEqual(['question', 'data.score', 'data.missing', 'previous']);
    expect(findUnconnectedPromptVariables(tpl, vars)).toEqual(['data.missing', 'previous']);
  });

  it('inserts variables at the current caret selection cleanly', () => {
    expect(insertPromptVariable('Analizza  qui', 'question', 9, 9)).toEqual({
      value: 'Analizza {{question}} qui',
      cursor: 21,
    });
    expect(insertPromptVariable('Ciao', 'sources')).toEqual({
      value: 'Ciao {{sources}}',
      cursor: 16,
    });
  });

  it('resolves context_inputs defaulting to all 6 keys when null or empty', () => {
    expect(resolveContextInputs(null)).toEqual([...AGENT_CONTEXT_KEYS]);
    expect(resolveContextInputs(undefined)).toEqual([...AGENT_CONTEXT_KEYS]);
    expect(resolveContextInputs(['question', 'invalid_key', 'sources', 'question'])).toEqual([
      'question',
      'sources',
    ]);
    expect(resolveContextInputs([])).toEqual([]);
  });
});
