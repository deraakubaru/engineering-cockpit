export const API_BASE: string =
  (import.meta.env.VITE_API_BASE as string | undefined) ?? 'http://127.0.0.1:8765/api/v1';

export const AUTH_TOKEN_KEY = 'cockpit_local_token';

export function getStoredAuthToken(): string | null {
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      return window.sessionStorage.getItem(AUTH_TOKEN_KEY);
    }
  } catch {}
  return null;
}

export function setStoredAuthToken(token: string): void {
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      window.sessionStorage.setItem(AUTH_TOKEN_KEY, token.trim());
      window.dispatchEvent(new CustomEvent('cockpit:auth_changed', { detail: { hasToken: true } }));
    }
  } catch {}
}

export function clearStoredAuthToken(): void {
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      window.sessionStorage.removeItem(AUTH_TOKEN_KEY);
      window.dispatchEvent(new CustomEvent('cockpit:auth_changed', { detail: { hasToken: false } }));
    }
  } catch {}
}

function getAuthHeaders(includeContentType = true): Record<string, string> {
  const headers: Record<string, string> = {};
  if (includeContentType) {
    headers['Content-Type'] = 'application/json';
  }
  const token = getStoredAuthToken();
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
}

function handleAuthFailure(status: number): void {
  if (status === 401 && typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('cockpit:auth_required'));
  }
}

/**
 * Error thrown for non-2xx responses. `message` keeps the historical
 * "API <METHOD> <path> failed: <status>" text; `status` and the parsed FastAPI
 * `detail` (string, object such as {message, error_code, gating_reasons}, or a
 * validation list) are attached for callers that need structured errors.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(method: string, path: string, status: number, detail: unknown) {
    super(`API ${method} ${path} failed: ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

async function failResponse(method: string, path: string, res: Response): Promise<never> {
  handleAuthFailure(res.status);
  let detail: unknown = null;
  try {
    const body = await res.json();
    detail = body && typeof body === 'object' && 'detail' in body ? (body as { detail: unknown }).detail : body;
  } catch {
    detail = null;
  }
  throw new ApiError(method, path, res.status, detail);
}

/** Human-readable text for an ApiError detail (falls back to the error message). */
export function describeApiError(err: unknown): string {
  if (err instanceof ApiError) {
    const d = err.detail as any;
    if (typeof d === 'string' && d) return d;
    if (d && typeof d === 'object' && !Array.isArray(d)) {
      const parts = [d.message, d.error_code ? `(${d.error_code})` : null].filter(Boolean);
      if (parts.length) return parts.join(' ');
    }
    if (Array.isArray(d) && d.length && d[0]?.msg) return d.map((x: any) => x.msg).join('; ');
    return err.message;
  }
  return err instanceof Error ? err.message : String(err ?? 'Unknown error');
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: getAuthHeaders(false),
  });
  if (!res.ok) {
    await failResponse('GET', path, res);
  }
  return res.json();
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: getAuthHeaders(true),
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    await failResponse('POST', path, res);
  }
  return res.json();
}

export async function apiPatch<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'PATCH',
    headers: getAuthHeaders(true),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await failResponse('PATCH', path, res);
  }
  return res.json();
}

/**
 * Server-Sent Events over fetch, so the Bearer token can be sent as a header
 * (the browser EventSource API cannot send headers). Calls onMessage with each
 * `data:` payload until the signal aborts or the stream ends. Rejects on a
 * non-2xx response; a 401 also raises the global re-auth prompt.
 */
export async function apiStream(
  path: string,
  onMessage: (data: string) => void,
  signal: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { ...getAuthHeaders(false), Accept: 'text/event-stream' },
    signal,
  });
  if (!res.ok || !res.body) {
    handleAuthFailure(res.status);
    throw new Error(`API STREAM ${path} failed: ${res.status}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
      let sep = buffer.indexOf('\n\n');
      while (sep !== -1) {
        const event = buffer.slice(0, sep);
        buffer = buffer.slice(sep + 2);
        const data = event
          .split('\n')
          .filter((line) => line.startsWith('data:'))
          .map((line) => line.slice(5).replace(/^ /, ''))
          .join('\n');
        if (data) onMessage(data);
        sep = buffer.indexOf('\n\n');
      }
    }
  } finally {
    reader.releaseLock();
  }
}

export async function apiDelete<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'DELETE',
    headers: getAuthHeaders(false),
  });
  if (!res.ok) {
    await failResponse('DELETE', path, res);
  }
  return res.json();
}
