import { apiRequest } from './api';

export type NodeDefinitionSummary = {
  id: string;
  definition_id: string;
  name: string;
  node_type: string;
  created_at: string;
};

export type SavedNodeDefinition = NodeDefinitionSummary & {
  parameters: Record<string, unknown>;
};

export function listNodeDefinitions(search = '', signal?: AbortSignal): Promise<NodeDefinitionSummary[]> {
  const query = search.trim() ? `?search=${encodeURIComponent(search.trim())}` : '';
  return apiRequest(`/api/node-library${query}`, { signal });
}

export function saveNodeDefinition(
  name: string,
  nodeType: string,
  parameters: Record<string, unknown>,
  sourceRevisionId?: string,
): Promise<SavedNodeDefinition> {
  return apiRequest('/api/node-library', {
    body: {
      name,
      node_type: nodeType,
      parameters,
      ...(sourceRevisionId ? { source_revision_id: sourceRevisionId } : {}),
    },
  });
}

export function loadNodeDefinition(id: string, signal?: AbortSignal): Promise<SavedNodeDefinition> {
  return apiRequest(`/api/node-library/${encodeURIComponent(id)}`, { signal });
}

export function listNodeRevisions(
  definitionId: string,
  signal?: AbortSignal,
): Promise<NodeDefinitionSummary[]> {
  return apiRequest(`/api/node-library/${encodeURIComponent(definitionId)}/revisions`, { signal });
}
