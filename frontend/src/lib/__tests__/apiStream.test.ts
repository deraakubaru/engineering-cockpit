import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiStream, AUTH_TOKEN_KEY } from '../api';

function sseResponse(chunks: string[], status = 200): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const c of chunks) controller.enqueue(encoder.encode(c));
      controller.close();
    },
  });
  return new Response(body, { status, headers: { 'Content-Type': 'text/event-stream' } });
}

describe('apiStream (fetch-based SSE)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  it('sends the Bearer token and parses events split across chunks', async () => {
    window.sessionStorage.setItem(AUTH_TOKEN_KEY, 'tok-123');
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(sseResponse(['data: {"a":1}\n\nda', 'ta: {"b":2}\r\n\r\n', ': ping\n\n']));

    const got: string[] = [];
    await apiStream('/stream/logs?source_id=x', (d) => got.push(d), new AbortController().signal);

    expect(got).toEqual(['{"a":1}', '{"b":2}']);
    const init = fetchSpy.mock.calls[0][1] as RequestInit;
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer tok-123');
  });

  it('rejects and raises the re-auth prompt on 401', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(sseResponse([], 401));
    const onAuth = vi.fn();
    window.addEventListener('cockpit:auth_required', onAuth);

    await expect(
      apiStream('/stream/logs?source_id=x', () => {}, new AbortController().signal),
    ).rejects.toThrow('401');
    expect(onAuth).toHaveBeenCalledTimes(1);
    window.removeEventListener('cockpit:auth_required', onAuth);
  });
});
