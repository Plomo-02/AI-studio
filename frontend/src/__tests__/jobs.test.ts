import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cancelJob, formatJobProgress, pollJob, startAndPollJob, withBackgroundQuery, type AsyncJob } from '../jobs';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('async jobs helper', () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('appends background=true query parameter without duplicating', () => {
    expect(withBackgroundQuery('/api/semantic-index')).toBe('/api/semantic-index?background=true');
    expect(withBackgroundQuery('/api/imports/abc/parse?foo=1')).toBe('/api/imports/abc/parse?foo=1&background=true');
    expect(withBackgroundQuery('/api/semantic-index?background=true')).toBe('/api/semantic-index?background=true');
  });

  it('starts a background job, polls until completed, and emits updates', async () => {
    const updates: AsyncJob<{ ready: boolean }>[] = [];
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({ job_id: 'a'.repeat(32), kind: 'semantic_index', status: 'running', progress: { phase: 'embedding', completed: 0, total: 10 } }, 202),
      )
      .mockResolvedValueOnce(
        jsonResponse({ job_id: 'a'.repeat(32), kind: 'semantic_index', status: 'running', progress: { phase: 'embedding', completed: 5, total: 10 } }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          job_id: 'a'.repeat(32),
          kind: 'semantic_index',
          status: 'completed',
          progress: { phase: 'embedding', completed: 10, total: 10 },
          result: { ready: true },
        }),
      );

    const terminal = await startAndPollJob<{ ready: boolean }>('/api/semantic-index', {}, {
      intervalMs: 1,
      onUpdate: job => updates.push(job),
    });

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      '/api/semantic-index?background=true',
      expect.objectContaining({ method: 'POST' }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      `/api/jobs/${'a'.repeat(32)}`,
      expect.objectContaining({ method: 'GET' }),
    );
    expect(terminal.status).toBe('completed');
    expect(terminal.result).toEqual({ ready: true });
    expect(updates.map(u => u.progress?.completed)).toEqual([0, 5, 10]);
  });

  it('returns cancelled jobs cleanly and supports cooperative cancel calls', async () => {
    const jobId = 'b'.repeat(32);
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ job_id: jobId, cancel_requested: true, status: 'running' }))
      .mockResolvedValueOnce(jsonResponse({ job_id: jobId, kind: 'parse', status: 'cancelled', error: 'Operazione annullata' }));

    await expect(cancelJob(jobId)).resolves.toMatchObject({ job_id: jobId, cancel_requested: true });
    expect(fetchMock).toHaveBeenNthCalledWith(1, `/api/jobs/${jobId}/cancel`, expect.objectContaining({ method: 'POST' }));

    const result = await pollJob({ job_id: jobId, kind: 'parse', status: 'running' }, { intervalMs: 1 });
    expect(result.status).toBe('cancelled');
  });

  it('formats job progress summaries cleanly', () => {
    expect(formatJobProgress({
      job_id: 'c'.repeat(32),
      kind: 'parse',
      status: 'running',
      progress: { phase: 'parsing', processed: 2, total: 5, current_file: 'manual.pdf' },
    })).toBe('parsing · 2/5 · manual.pdf');

    expect(formatJobProgress({
      job_id: 'd'.repeat(32),
      kind: 'semantic_index',
      status: 'running',
      progress: { phase: 'embedding', completed: 12, total: 40 },
    })).toBe('embedding · 12/40');
  });
});
