export class ApiError extends Error {
  constructor(public readonly code: string, public readonly status: number, message: string, public readonly method: string = 'GET') { super(message); this.name = 'ApiError'; }
}
export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  if (!path.startsWith('/') || path.startsWith('//')) throw new Error('API paths must be relative');
  let response: Response;
  try { response = await fetch('/api/v1' + path, { ...init, cache: 'no-store' }); }
  catch { throw new ApiError('network_unavailable', 0, 'Unable to reach the local application', init.method ?? 'GET'); }
  if (!response.ok) {
    let envelope: unknown;
    try { envelope = await response.json(); } catch { /* Non-JSON upstream errors use a safe fallback. */ }
    if (envelope && typeof envelope === 'object' && 'error' in envelope) {
      const error = envelope.error;
      if (error && typeof error === 'object' && 'code' in error && 'message' in error && typeof error.code === 'string' && typeof error.message === 'string') throw new ApiError(error.code, response.status, error.message, init.method ?? 'GET');
    }
    throw new ApiError('request_failed', response.status, 'The request could not be completed', init.method ?? 'GET');
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}
