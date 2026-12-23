import { api, ApiError, waitAbortable } from './api';
import type { Locale } from './uiPreferences';

const JOB_PHASE_LABELS: Record<string, Record<Locale, string>> = {
  chunking: { en: 'chunking', it: 'chunking' },
  semantic_chunking: { en: 'semantic chunking', it: 'chunking semantico' },
  embedding: { en: 'embedding', it: 'embedding' },
  parsing: { en: 'parsing', it: 'parsing' },
  planned: { en: 'planned', it: 'pianificato' },
  queued: { en: 'queued', it: 'in coda' },
  communities: { en: 'communities', it: 'comunità' },
  working: { en: 'working', it: 'in elaborazione' },
};

export type AsyncJobStatus = 'running' | 'completed' | 'cancelled' | 'failed' | 'interrupted';

export interface AsyncJob<T = unknown> {
  job_id: string;
  kind: string;
  status: AsyncJobStatus;
  created_at?: string;
  updated_at?: string;
  finished_at?: string | null;
  progress?: Record<string, unknown>;
  result?: T | null;
  error?: string | null;
  status_code?: number | null;
}

export interface JobPollOptions<T> {
  onUpdate?: (job: AsyncJob<T>) => void;
  signal?: AbortSignal;
  intervalMs?: number;
}

export function withBackgroundQuery(path: string): string {
  if (/[?&]background=true\b/.test(path)) return path;
  return `${path}${path.includes('?') ? '&' : '?'}background=true`;
}

export async function pollJob<T = unknown>(
  initialJob: AsyncJob<T>,
  options: JobPollOptions<T> = {},
): Promise<AsyncJob<T>> {
  const { onUpdate, signal, intervalMs = 450 } = options;
  let current = initialJob;
  onUpdate?.(current);

  while (current.status === 'running') {
    await waitAbortable(intervalMs, signal);
    current = await api.get<AsyncJob<T>>(`/api/jobs/${current.job_id}`, { signal });
    onUpdate?.(current);
  }

  return current;
}

export async function startAndPollJob<T = unknown>(
  path: string,
  body: unknown = {},
  options: JobPollOptions<T> = {},
): Promise<AsyncJob<T>> {
  const started = await api.post<AsyncJob<T>>(withBackgroundQuery(path), body, {
    signal: options.signal,
  });
  return pollJob(started, options);
}

export async function cancelJob(
  jobId: string,
): Promise<{ job_id: string; cancel_requested: boolean; status: string }> {
  return api.post<{ job_id: string; cancel_requested: boolean; status: string }>(
    `/api/jobs/${jobId}/cancel`,
    {},
  );
}

export function assertJobCompleted<T>(
  job: AsyncJob<T>,
  fallback = 'Operation did not complete.',
): T {
  if (job.status === 'completed') {
    return job.result as T;
  }
  throw new ApiError(job.error || fallback, job.status_code ?? 422);
}

export function formatJobProgress(job: AsyncJob | null, locale: Locale = 'en'): string {
  if (!job) return '';
  const progress = job.progress ?? {};
  const parts: string[] = [];
  if (typeof progress.phase === 'string' && progress.phase) {
    parts.push(JOB_PHASE_LABELS[progress.phase]?.[locale] ?? progress.phase);
  }
  const done =
    typeof progress.processed === 'number'
      ? progress.processed
      : typeof progress.completed === 'number'
        ? progress.completed
        : null;
  const total = typeof progress.total === 'number' ? progress.total : null;
  if (done != null && total != null && total > 0) {
    parts.push(`${done}/${total}`);
  }
  if (typeof progress.current_file === 'string' && progress.current_file) {
    parts.push(progress.current_file);
  }
  return parts.join(' · ') || job.status;
}
