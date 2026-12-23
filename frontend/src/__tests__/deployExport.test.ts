import { describe, expect, it } from 'vitest';
import {
  buildDockerDeployPayload,
  buildPythonDeployPayload,
  slugifyDeployName,
} from '../DeployExportModal';
import type { Graph } from '../graphTypes';

const sampleGraph: Graph = {
  schema_version: 1,
  kind: 'query',
  nodes: [
    { id: 'q', type: 'query', parameters: {} },
    { id: 'g', type: 'generate', parameters: {} },
  ],
  edges: [{ source: 'q', source_port: 'query', target: 'g', target_port: 'query' }],
  layout: {},
};

describe('DeployExportModal helpers', () => {
  it('slugifies service names cleanly for Docker Compose', () => {
    expect(slugifyDeployName('My RAG Agent v1!')).toBe('my-rag-agent-v1');
    expect(slugifyDeployName('   ***   ')).toBe('ai-studio-agent');
    expect(slugifyDeployName('Contratti Legali / Italia 2026')).toBe('contratti-legali-italia-2026');
  });

  it('builds docker deploy payload with clamped port and corpus/ingest toggles', () => {
    expect(
      buildDockerDeployPayload({
        graph: sampleGraph,
        indexId: 'a'.repeat(64),
        name: 'Assistente Contratti',
        serviceName: 'contratti-api',
        port: 9090,
        includeCorpus: true,
        enableIngest: false,
        locale: 'it',
      }),
    ).toEqual({
      graph: sampleGraph,
      index_id: 'a'.repeat(64),
      name: 'Assistente Contratti',
      service_name: 'contratti-api',
      port: 9090,
      include_corpus: true,
      enable_ingest: false,
      include_tokenizer: true,
      locale: 'it',
    });

    expect(
      buildDockerDeployPayload({
        graph: sampleGraph,
        name: 'Clamped',
        serviceName: '',
        port: 80,
        includeCorpus: false,
        enableIngest: true,
        locale: 'en',
      }),
    ).toMatchObject({
      index_id: null,
      service_name: 'clamped',
      port: 1024,
      include_corpus: false,
      enable_ingest: true,
      locale: 'en',
    });
  });

  it('builds standalone python deploy payload', () => {
    expect(
      buildPythonDeployPayload({
        graph: sampleGraph,
        indexId: null,
        name: 'Python Agent',
        serviceName: 'py-agent',
        port: 8080,
        enableIngest: true,
        locale: 'en',
      }),
    ).toEqual({
      graph: sampleGraph,
      index_id: null,
      name: 'Python Agent',
      service_name: 'py-agent',
      port: 8080,
      enable_ingest: true,
      locale: 'en',
    });
  });
});
