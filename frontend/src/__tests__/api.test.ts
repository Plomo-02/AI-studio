import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError, apiRequest, setUnauthorizedHandler } from '../api';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('api client', () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
    setUnauthorizedHandler(null);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    setUnauthorizedHandler(null);
  });

  it('supports GET, POST, PUT, PATCH, DELETE, FormData, text, and AbortSignal', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ ok: 'get' }))
      .mockResolvedValueOnce(jsonResponse({ ok: 'post' }))
      .mockResolvedValueOnce(jsonResponse({ ok: 'put' }))
      .mockResolvedValueOnce(jsonResponse({ ok: 'patch' }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(jsonResponse({ uploaded: 2 }))
      .mockResolvedValueOnce(new Response('line1\nline2\n', { status: 200 }));

    const controller = new AbortController();

    await expect(api.get<{ ok: string }>('/api/status', { signal: controller.signal })).resolves.toEqual({ ok: 'get' });
    expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/status', expect.objectContaining({
      method: 'GET',
      signal: controller.signal,
    }));

    await expect(api.post<{ ok: string }>('/api/query', { question: 'ciao' })).resolves.toEqual({ ok: 'post' });
    expect(fetchMock).toHaveBeenNthCalledWith(2, '/api/query', expect.objectContaining({
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: 'ciao' }),
    }));

    await expect(api.put<{ ok: string }>('/api/graphs/1', { name: 'v2' })).resolves.toEqual({ ok: 'put' });
    expect(fetchMock).toHaveBeenNthCalledWith(3, '/api/graphs/1', expect.objectContaining({
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: 'v2' }),
    }));

    await expect(api.patch<{ ok: string }>('/api/graphs/1', { name: 'v3' })).resolves.toEqual({ ok: 'patch' });
    expect(fetchMock).toHaveBeenNthCalledWith(4, '/api/graphs/1', expect.objectContaining({
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: 'v3' }),
    }));

    await expect(api.delete<void>('/api/graphs/1')).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenNthCalledWith(5, '/api/graphs/1', expect.objectContaining({
      method: 'DELETE',
    }));

    const form = new FormData();
    form.append('files', new Blob(['hello']), 'doc.md');
    await expect(api<{ uploaded: number }>('/api/documents/upload', form)).resolves.toEqual({ uploaded: 2 });
    const uploadInit = fetchMock.mock.calls[5][1];
    expect(uploadInit?.method).toBe('POST');
    expect(uploadInit?.body).toBe(form);
    expect(new Headers(uploadInit?.headers).has('Content-Type')).toBe(false);

    await expect(api.text('/api/executions/abc/logs')).resolves.toBe('line1\nline2\n');
    expect(fetchMock).toHaveBeenNthCalledWith(7, '/api/executions/abc/logs', expect.objectContaining({
      method: 'GET',
    }));

    expect(apiRequest).toBeTypeOf('function');
    expect(ApiError).toBeTypeOf('function');
  });

  it('normalizes FastAPI string, 422 array, object details, non-JSON 5xx responses, and network errors', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ detail: 'Indice non trovato' }, 404))
      .mockResolvedValueOnce(jsonResponse({
        detail: [
          { loc: ['body', 'top_k'], msg: 'Input should be greater than or equal to 1' },
          { loc: ['body', 'items', 0, 'name'], msg: 'Field required' },
          { msg: 'Invalid payload' },
        ],
      }, 422))
      .mockResolvedValueOnce(jsonResponse({ detail: { code: 'QUOTA_EXCEEDED', message: 'Limite giornaliero raggiunto' } }, 429))
      .mockResolvedValueOnce(new Response('<html><head><title>502 Bad Gateway</title></head><body>nginx</body></html>', {
        status: 502,
        headers: { 'Content-Type': 'text/html' },
      }))
      .mockResolvedValueOnce(new Response('Internal upstream timeout', { status: 504 }))
      .mockResolvedValueOnce(new Response('', { status: 500 }))
      .mockRejectedValueOnce(new TypeError('Failed to fetch'));

    await expect(api.get('/api/indexes/missing')).rejects.toMatchObject({
      name: 'ApiError',
      status: 404,
      message: 'Indice non trovato',
    });

    await expect(api.post('/api/query', { top_k: 0 })).rejects.toMatchObject({
      status: 422,
      message: 'top_k: Input should be greater than or equal to 1 · items.0.name: Field required · Invalid payload',
    });

    await expect(api.post('/api/query', { question: 'test' })).rejects.toMatchObject({
      status: 429,
      message: 'Limite giornaliero raggiunto',
    });

    await expect(api.get('/api/status')).rejects.toMatchObject({
      status: 502,
      message: 'Errore del server (502): 502 Bad Gateway',
    });

    await expect(api.get('/api/status')).rejects.toMatchObject({
      status: 504,
      message: 'Errore del server (504): Internal upstream timeout',
    });

    await expect(api.get('/api/status')).rejects.toMatchObject({
      status: 500,
      message: 'Il server non ha completato l’operazione (500).',
    });

    await expect(api.get('/api/status')).rejects.toThrow(
      'Server locale non raggiungibile. Verifica che il backend sia avviato.',
    );
  });

  it('rethrows AbortError without rewriting it as a network outage', async () => {
    const abortError = new DOMException('Aborted', 'AbortError');
    fetchMock.mockRejectedValueOnce(abortError);
    const controller = new AbortController();
    controller.abort();

    await expect(api.get('/api/status', { signal: controller.signal })).rejects.toBe(abortError);
  });

  it('invokes unauthorizedHandler on 401 for protected routes but skips login/register or handleUnauthorized: false', async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);

    fetchMock
      .mockResolvedValueOnce(jsonResponse({ detail: 'Password non valida' }, 401))
      .mockResolvedValueOnce(jsonResponse({ detail: 'Non autorizzato' }, 401))
      .mockResolvedValueOnce(jsonResponse({ detail: 'Accedi al tuo account' }, 401));

    await expect(api.post('/api/auth/login', { username: 'a', password: 'wrong' })).rejects.toMatchObject({
      status: 401,
      message: 'Password non valida',
    });
    expect(onUnauthorized).not.toHaveBeenCalled();

    await expect(api.get('/api/status', { handleUnauthorized: false })).rejects.toMatchObject({
      status: 401,
      message: 'Non autorizzato',
    });
    expect(onUnauthorized).not.toHaveBeenCalled();

    await expect(api.get('/api/graphs')).rejects.toMatchObject({
      status: 401,
      message: 'Accedi al tuo account',
    });
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it('rejects cleanly when an ok JSON endpoint returns malformed non-JSON payload', async () => {
    fetchMock.mockResolvedValueOnce(new Response('not json {', { status: 200 }));

    await expect(api.get('/api/status')).rejects.toMatchObject({
      status: 200,
      message: 'Risposta del server non valida (200).',
    });
  });
});
