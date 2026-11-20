import { afterEach, describe, expect, test, vi } from 'vitest';
import { ApiError, request, requestVoid } from '../../src/lib/api';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('api client', () => {
  test('rejects non-relative paths', async () => {
    await expect(request('http://evil.com/health')).rejects.toThrow('API paths must be relative');
    await expect(request('//evil.com/health')).rejects.toThrow('API paths must be relative');
    await expect(requestVoid('health')).rejects.toThrow('API paths must be relative');
  });

  test('request returns parsed JSON payload on 200 OK', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ status: 'healthy' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      }),
    );
    const data = await request<{ status: string }>('/health');
    expect(data).toEqual({ status: 'healthy' });
  });

  test('request returns undefined on 204 No Content', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(null, {
        status: 204,
      }),
    );
    const data = await request<void>('/items/1');
    expect(data).toBeUndefined();
  });

  test('requestVoid resolves void on 204 No Content', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(null, {
        status: 204,
      }),
    );
    const result = await requestVoid('/items/1', { method: 'DELETE' });
    expect(result).toBeUndefined();
  });

  test('requestVoid resolves void on 200 OK', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      }),
    );
    const result = await requestVoid('/items/1', { method: 'POST' });
    expect(result).toBeUndefined();
  });

  test('unwraps API error envelope with details', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: 'validation_error',
            message: 'Invalid input provided',
            details: { field: 'name' },
          },
        }),
        {
          status: 422,
          headers: { 'content-type': 'application/json' },
        },
      ),
    );
    const errPromise = request('/submit', { method: 'POST' });
    await expect(errPromise).rejects.toBeInstanceOf(ApiError);
    await expect(errPromise).rejects.toMatchObject({
      name: 'ApiError',
      code: 'validation_error',
      status: 422,
      message: 'Invalid input provided',
      method: 'POST',
      details: { field: 'name' },
    });
  });

  test('falls back to safe generic ApiError when envelope is not standard', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response('Internal Server Error', {
        status: 500,
        headers: { 'content-type': 'text/plain' },
      }),
    );
    await expect(requestVoid('/failing')).rejects.toMatchObject({
      name: 'ApiError',
      code: 'request_failed',
      status: 500,
      message: 'The request could not be completed',
      method: 'GET',
    });
  });

  test('throws network_unavailable on network failure', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(new TypeError('Failed to fetch'));
    await expect(request('/health')).rejects.toMatchObject({
      name: 'ApiError',
      code: 'network_unavailable',
      status: 0,
      message: 'Unable to reach the local application',
      method: 'GET',
    });
  });
});
