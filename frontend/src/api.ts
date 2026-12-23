export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export interface ApiRequestOptions {
  method?: HttpMethod;
  body?: unknown;
  signal?: AbortSignal;
  headers?: HeadersInit;
  responseType?: 'json' | 'text';
  fallbackMessage?: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail?: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

function isItalianUi(): boolean {
  return typeof document !== 'undefined' && document.documentElement.lang === 'it';
}

const networkUnreachableMessage = () =>
  isItalianUi()
    ? 'Server locale non raggiungibile. Verifica che il backend sia avviato.'
    : 'Local server unreachable. Check that the backend is running.';

/** Check whether a caught error represents an aborted fetch/timer operation. */
export function isAbortError(error: unknown, signal?: AbortSignal): boolean {
  if (signal?.aborted) return true;
  return error instanceof Error && error.name === 'AbortError';
}

/** Wait up to `ms` milliseconds unless `signal` aborts early. */
export function waitAbortable(ms: number, signal?: AbortSignal): Promise<void> {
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

function formatValidationDetail(items: unknown[]): string {
  const parts = items
    .map(item => {
      if (typeof item === 'string') return item;
      if (!item || typeof item !== 'object') return '';
      const entry = item as { loc?: unknown; msg?: unknown };
      const msg = typeof entry.msg === 'string' ? entry.msg.trim() : '';
      if (!msg) return '';
      if (Array.isArray(entry.loc) && entry.loc.length > 0) {
        const start = ['body', 'query', 'path'].includes(String(entry.loc[0])) ? 1 : 0;
        const field = entry.loc.slice(start).map(String).filter(Boolean).join('.');
        if (field) return `${field}: ${msg}`;
      }
      return msg;
    })
    .filter(Boolean);
  return parts.join(' · ');
}

function formatDetail(detail: unknown): string {
  if (typeof detail === 'string') return detail.trim();
  if (Array.isArray(detail)) return formatValidationDetail(detail);
  if (detail && typeof detail === 'object') {
    const obj = detail as Record<string, unknown>;
    if (typeof obj.message === 'string' && obj.message.trim()) return obj.message.trim();
    if (typeof obj.error === 'string' && obj.error.trim()) return obj.error.trim();
    try {
      return JSON.stringify(detail);
    } catch {
      return '';
    }
  }
  return '';
}

function extractTextFallback(raw: string, status: number, fallbackMessage?: string): string {
  const it = isItalianUi();
  const trimmed = raw.trim();
  if (!trimmed) {
    return (
      fallbackMessage ??
      (it
        ? `Il server non ha completato l’operazione (${status}).`
        : `The server could not complete the request (${status}).`)
    );
  }
  if (trimmed.startsWith('<')) {
    const titleMatch = trimmed.match(/<title[^>]*>([^<]+)<\/title>/i);
    const title = titleMatch?.[1]?.trim();
    return title
      ? `${it ? 'Errore del server' : 'Server error'} (${status}): ${title}`
      : `${it ? 'Errore del server' : 'Server error'} (${status}).`;
  }
  const singleLine = trimmed.replace(/\s+/g, ' ');
  const snippet = singleLine.length > 200 ? `${singleLine.slice(0, 200)}…` : singleLine;
  return `${it ? 'Errore del server' : 'Server error'} (${status}): ${snippet}`;
}

async function readResponseBody(
  response: Response,
): Promise<{ parsed: unknown; raw: string; jsonValid: boolean }> {
  if (typeof response.text === 'function') {
    const raw = await response.text();
    if (!raw.trim()) return { parsed: undefined, raw: '', jsonValid: true };
    try {
      return { parsed: JSON.parse(raw), raw, jsonValid: true };
    } catch {
      return { parsed: undefined, raw, jsonValid: false };
    }
  }
  try {
    const parsed = await response.json();
    return { parsed, raw: '', jsonValid: true };
  } catch {
    return { parsed: undefined, raw: '', jsonValid: false };
  }
}

/** Execute a typed HTTP request against the local FastAPI backend. */
export async function apiRequest<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  const { body, signal, headers, responseType = 'json', fallbackMessage } = options;
  const method: HttpMethod = options.method ?? (body === undefined ? 'GET' : 'POST');
  const init: RequestInit = { method, signal };
  const requestHeaders = new Headers(headers);
  const merged: Record<string, string> = {};
  requestHeaders.forEach((value, key) => {
    merged[key] = value;
  });
  if (!requestHeaders.has('X-UI-Locale')) {
    merged['X-UI-Locale'] = isItalianUi() ? 'it' : 'en';
  }

  if (body instanceof FormData) {
    init.headers = merged;
    init.body = body;
  } else if (body !== undefined) {
    if (!requestHeaders.has('Content-Type')) {
      merged['Content-Type'] = 'application/json';
    }
    init.headers = merged;
    init.body = JSON.stringify(body);
  } else {
    init.headers = merged;
  }

  let response: Response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    if (isAbortError(error, signal)) throw error;
    throw new Error(networkUnreachableMessage());
  }

  const { parsed, raw, jsonValid } = await readResponseBody(response);

  if (!response.ok) {
    const detail = parsed && typeof parsed === 'object' ? (parsed as { detail?: unknown }).detail : undefined;
    const detailMessage = formatDetail(detail);
    const message = detailMessage || extractTextFallback(raw, response.status, fallbackMessage);
    throw new ApiError(message, response.status, detail);
  }

  if (responseType === 'text') {
    return raw as T;
  }
  if (response.status === 204) {
    return undefined as T;
  }
  if (!jsonValid) {
    throw new ApiError(
      isItalianUi()
        ? `Risposta del server non valida (${response.status}).`
        : `Invalid server response (${response.status}).`,
      response.status,
    );
  }
  return parsed as T;
}

export interface ApiClient {
  <T>(path: string, body?: unknown, options?: Omit<ApiRequestOptions, 'body'>): Promise<T>;
  get<T>(path: string, options?: Omit<ApiRequestOptions, 'method' | 'body'>): Promise<T>;
  post<T>(path: string, body?: unknown, options?: Omit<ApiRequestOptions, 'method' | 'body'>): Promise<T>;
  put<T>(path: string, body?: unknown, options?: Omit<ApiRequestOptions, 'method' | 'body'>): Promise<T>;
  patch<T>(path: string, body?: unknown, options?: Omit<ApiRequestOptions, 'method' | 'body'>): Promise<T>;
  delete<T>(path: string, body?: unknown, options?: Omit<ApiRequestOptions, 'method' | 'body'>): Promise<T>;
  text(path: string, options?: Omit<ApiRequestOptions, 'method' | 'responseType'>): Promise<string>;
}

function createApiClient(): ApiClient {
  const client = (<T>(path: string, body?: unknown, options: Omit<ApiRequestOptions, 'body'> = {}) =>
    apiRequest<T>(path, { ...options, body })) as ApiClient;

  client.get = <T>(path: string, options: Omit<ApiRequestOptions, 'method' | 'body'> = {}) =>
    apiRequest<T>(path, { ...options, method: 'GET' });
  client.post = <T>(path: string, body?: unknown, options: Omit<ApiRequestOptions, 'method' | 'body'> = {}) =>
    apiRequest<T>(path, { ...options, method: 'POST', body });
  client.put = <T>(path: string, body?: unknown, options: Omit<ApiRequestOptions, 'method' | 'body'> = {}) =>
    apiRequest<T>(path, { ...options, method: 'PUT', body });
  client.patch = <T>(path: string, body?: unknown, options: Omit<ApiRequestOptions, 'method' | 'body'> = {}) =>
    apiRequest<T>(path, { ...options, method: 'PATCH', body });
  client.delete = <T>(path: string, body?: unknown, options: Omit<ApiRequestOptions, 'method' | 'body'> = {}) =>
    apiRequest<T>(path, { ...options, method: 'DELETE', body });
  client.text = (path: string, options: Omit<ApiRequestOptions, 'method' | 'responseType'> = {}) =>
    apiRequest<string>(path, { ...options, method: 'GET', responseType: 'text' });

  return client;
}

export const api: ApiClient = createApiClient();
