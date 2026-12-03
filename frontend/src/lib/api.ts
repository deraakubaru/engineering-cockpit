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

export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: getAuthHeaders(false),
  });
  if (!res.ok) {
    handleAuthFailure(res.status);
    throw new Error(`API GET ${path} failed: ${res.status}`);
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
    handleAuthFailure(res.status);
    throw new Error(`API POST ${path} failed: ${res.status}`);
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
    handleAuthFailure(res.status);
    throw new Error(`API PATCH ${path} failed: ${res.status}`);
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
    handleAuthFailure(res.status);
    throw new Error(`API DELETE ${path} failed: ${res.status}`);
  }
  return res.json();
}
