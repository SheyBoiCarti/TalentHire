export class ApiError extends Error {
  constructor(
    public readonly code: string,
    public readonly status: number,
    message: string,
    public readonly method: string = 'GET',
    public readonly details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}
async function execute(path: string, init: RequestInit = {}): Promise<Response> {
  if (!path.startsWith('/') || path.startsWith('//')) throw new Error('API paths must be relative');
  let response: Response;
  try { response = await fetch('/api/v1' + path, { ...init, cache: 'no-store' }); }
  catch { throw new ApiError('network_unavailable', 0, 'Unable to reach the local application', init.method ?? 'GET'); }
  if (!response.ok) {
    let envelope: unknown;
    try { envelope = await response.json(); } catch { /* Non-JSON upstream errors use a safe fallback. */ }
    if (envelope && typeof envelope === 'object' && 'error' in envelope) {
      const error = (envelope as Record<string, unknown>).error;
      if (error && typeof error === 'object' && 'code' in error && 'message' in error && typeof (error as Record<string, unknown>).code === 'string' && typeof (error as Record<string, unknown>).message === 'string') {
        const errObj = error as Record<string, unknown>;
        const details = (errObj.details && typeof errObj.details === 'object') ? (errObj.details as Record<string, unknown>) : undefined;
        throw new ApiError(errObj.code as string, response.status, errObj.message as string, init.method ?? 'GET', details);
      }
    }
    throw new ApiError('request_failed', response.status, 'The request could not be completed', init.method ?? 'GET');
  }
  return response;
}

/**
 * Executes an HTTP request expecting no response body (such as 204 No Content).
 */
export async function requestVoid(path: string, init: RequestInit = {}): Promise<void> {
  await execute(path, init);
}

/**
 * Executes an HTTP request expecting a JSON response body of type T.
 *
 * Callers expecting a non-empty payload should provide the type argument T.
 * For endpoints returning 204 No Content, use `requestVoid()` instead.
 */
export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await execute(path, init);
  return response.status === 204 ? (undefined as unknown as T) : (response.json() as Promise<T>);
}

/** Follow the server's opaque cursors before publishing a complete list. */
export async function requestAll<T extends { id: string }>(path: string, signal: AbortSignal): Promise<T[]> {
  const items = new Map<string, T>();
  const seenCursors = new Set<string>();
  let cursor: string | null = null;
  do {
    const url: string = cursor ? `${path}?cursor=${encodeURIComponent(cursor)}` : path;
    const page: { items: T[]; next_cursor?: string | null } = await request(url, { signal });
    for (const item of page.items) {
      if (!items.has(item.id)) items.set(item.id, item);
    }
    cursor = page.next_cursor ?? null;
    if (cursor && seenCursors.has(cursor)) {
      throw new ApiError('invalid_cursor', 0, 'Pagination did not advance');
    }
    if (cursor) seenCursors.add(cursor);
  } while (cursor);
  return Array.from(items.values());
}
