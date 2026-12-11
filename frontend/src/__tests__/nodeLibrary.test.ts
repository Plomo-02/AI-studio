import { afterEach, describe, expect, it, vi } from 'vitest';
import { loadNodeDefinition, listNodeDefinitions, saveNodeDefinition } from '../nodeLibrary';

afterEach(() => vi.unstubAllGlobals());

describe('saved node definitions', () => {
  it('uses the workspace library API for search, save, and revision load', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify([{ id: 'rev-a', name: 'Ricerca', node_type: 'agent', created_at: 'now' }]), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ id: 'rev-a' }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ id: 'rev-a', node_type: 'agent', parameters: { model: 'm' } }), { status: 200 }));
    vi.stubGlobal('fetch', fetch);

    const matches = await listNodeDefinitions('legal');
    const saved = await saveNodeDefinition('Ricerca', 'agent', { model: 'm' });
    const loaded = await loadNodeDefinition('rev-a');

    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      '/api/node-library?search=legal', '/api/node-library', '/api/node-library/rev-a',
    ]);
    expect(JSON.parse(String(fetch.mock.calls[1][1]?.body))).toEqual({ name: 'Ricerca', node_type: 'agent', parameters: { model: 'm' } });
    expect(matches[0].id).toBe('rev-a');
    expect(saved.id).toBe('rev-a');
    expect(loaded.parameters).toEqual({ model: 'm' });
  });

  it('loads workspace palette entries without a search filter and forwards cancellation', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response('[]', { status: 200 }));
    vi.stubGlobal('fetch', fetch);
    const controller = new AbortController();

    await listNodeDefinitions('', controller.signal);

    expect(fetch.mock.calls[0][0]).toBe('/api/node-library');
    expect(fetch.mock.calls[0][1]?.signal).toBe(controller.signal);
  });
});
