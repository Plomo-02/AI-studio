import { api, ApiError } from './api';
import type { LiveEvent } from './LiveTrace';
import type { Run } from './types';
import { userStorage } from './userStorage';

export const ACTIVE_EXECUTION_STORAGE_KEY = 'ragstudio.active-execution.v1';

export type ExecutionPollUpdate = {
  id: string;
  status: string;
  events: LiveEvent[];
  result: Run | null;
  error: string | null;
};

export interface ExecutionPollOptions {
  initialCursor?: number;
  intervalMs?: number;
  maxTransientRetries?: number;
  baseBackoffMs?: number;
  maxBackoffMs?: number;
  signal?: AbortSignal;
  onEvents?: (events: LiveEvent[]) => void;
  onTransientError?: (attempt: number, error: Error) => void;
  onRecovered?: () => void;
}

export function saveActiveExecution(executionId: string): void {
  try {
    userStorage.setItem(ACTIVE_EXECUTION_STORAGE_KEY, executionId);
  } catch {
    /* Storage quota or privacy mode fallback. */
  }
}

export function loadActiveExecution(): string | null {
  try {
    const raw = userStorage.getItem(ACTIVE_EXECUTION_STORAGE_KEY);
    return raw && raw.trim() ? raw.trim() : null;
  } catch {
    return null;
  }
}

export function clearActiveExecution(): void {
  try {
    userStorage.removeItem(ACTIVE_EXECUTION_STORAGE_KEY);
  } catch {
    /* Ignore storage errors during cleanup. */
  }
}

function waitAbortable(ms: number, signal?: AbortSignal): Promise<void> {
  if (signal?.aborted) {
    return Promise.reject(new DOMException('Aborted', 'AbortError'));
  }
  return new Promise((resolve, reject) => {
    const timer = globalThis.setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      globalThis.clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

function isAbortError(error: unknown, signal?: AbortSignal): boolean {
  if (signal?.aborted) return true;
  return error instanceof Error && error.name === 'AbortError';
}

function isTransientPollError(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true;
  return error.status >= 500 || error.status === 408 || error.status === 429;
}

/** Poll a live execution until terminal status with AbortSignal cleanup and bounded exponential backoff. */
export async function pollExecution(
  executionId: string,
  options: ExecutionPollOptions = {},
): Promise<ExecutionPollUpdate> {
  const {
    initialCursor = 0,
    intervalMs = 350,
    maxTransientRetries = 5,
    baseBackoffMs = 400,
    maxBackoffMs = 4000,
    signal,
    onEvents,
    onTransientError,
    onRecovered,
  } = options;

  let cursor = initialCursor;
  let consecutiveErrors = 0;

  while (true) {
    if (signal?.aborted) {
      throw new DOMException('Aborted', 'AbortError');
    }

    let update: ExecutionPollUpdate;
    try {
      update = await api.get<ExecutionPollUpdate>(
        `/api/executions/${encodeURIComponent(executionId)}?after=${cursor}`,
        { signal },
      );
      if (consecutiveErrors > 0) {
        consecutiveErrors = 0;
        onRecovered?.();
      }
    } catch (error) {
      if (isAbortError(error, signal)) {
        throw error;
      }
      if (error instanceof ApiError && (error.status === 404 || error.status === 401)) {
        clearActiveExecution();
        throw error;
      }
      if (!isTransientPollError(error) || consecutiveErrors >= maxTransientRetries) {
        throw error;
      }
      consecutiveErrors += 1;
      onTransientError?.(consecutiveErrors, error as Error);
      const backoff = Math.min(maxBackoffMs, baseBackoffMs * 2 ** (consecutiveErrors - 1));
      await waitAbortable(backoff, signal);
      continue;
    }

    if (update.events.length > 0) {
      cursor += update.events.length;
      onEvents?.(update.events);
    }

    if (update.status !== 'running') {
      clearActiveExecution();
      return update;
    }

    await waitAbortable(intervalMs, signal);
  }
}

/** Resolve an active execution ID from userStorage or the backend /api/executions/active endpoint. */
export async function findActiveExecutionId(signal?: AbortSignal): Promise<string | null> {
  const saved = loadActiveExecution();
  if (saved) {
    try {
      await api.get<ExecutionPollUpdate>(`/api/executions/${encodeURIComponent(saved)}?after=0`, { signal });
      return saved;
    } catch (error) {
      if (isAbortError(error, signal)) throw error;
      if (error instanceof ApiError && error.status === 404) {
        clearActiveExecution();
      } else {
        throw error;
      }
    }
  }

  const active = await api.get<{ active_id: string | null }>('/api/executions/active', { signal });
  if (active.active_id) {
    saveActiveExecution(active.active_id);
    return active.active_id;
  }
  return null;
}
