import { describe, expect, it } from 'vitest';
import { buildTechnicalExportRequest } from '../TechnicalExport';
import type { Graph } from '../graphTypes';

const sampleGraph: Graph = {
  schema_version: 1,
  kind: 'query',
  nodes: [
    { id: 'q', type: 'query', parameters: {} },
    { id: 'a', type: 'agent', parameters: {} },
  ],
  edges: [{ source: 'q', source_port: 'query', target: 'a', target_port: 'query' }],
  layout: {},
};

describe('buildTechnicalExportRequest', () => {
  it('sends null index_id in draft mode and omits run_id when includeLastRun is false', () => {
    expect(
      buildTechnicalExportRequest({
        graph: sampleGraph,
        indexId: '',
        name: 'Bozza',
        conversationId: '',
        runId: 'a'.repeat(32),
        generate: true,
        maxCalls: 12,
        maxTokens: 100000,
        includeLastRun: false,
      }),
    ).toEqual({
      graph: sampleGraph,
      index_id: null,
      name: 'Bozza',
      conversation_id: null,
      generate: true,
      max_api_calls: 12,
      max_estimated_tokens: 100000,
      include_last_run: false,
      run_id: null,
      locale: 'it',
    });
  });

  it('forwards run_id when includeLastRun is true and respects explicit locale', () => {
    const runId = 'b'.repeat(32);
    expect(
      buildTechnicalExportRequest({
        graph: sampleGraph,
        indexId: 'c'.repeat(64),
        name: 'Con run',
        conversationId: 'd'.repeat(32),
        runId,
        generate: false,
        maxCalls: 8,
        maxTokens: 50000,
        includeLastRun: true,
        locale: 'en',
      }),
    ).toMatchObject({
      index_id: 'c'.repeat(64),
      conversation_id: 'd'.repeat(32),
      include_last_run: true,
      run_id: runId,
      locale: 'en',
    });
  });
});
