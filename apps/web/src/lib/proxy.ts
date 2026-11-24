/** Raw streaming transport. Incoming request bodies are never consumed here. */
const fetchHeaders = ['sec-fetch-site', 'sec-fetch-mode', 'sec-fetch-dest', 'sec-fetch-user'];
const mutations = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
const uploadPath = /^\/api\/v1\/vacancies\/[^/%\\]+\/(?:uploads|uploads\/[^/%\\]+\/\d+\/replacement|applications\/[^/%\\]+\/cv)$/;
function error(status: number, code: string, message: string): Response {
  return Response.json({ error: { code, message } }, { status });
}
export function validateBoundary(request: Request): Response | null {
  const origins = ['http://localhost:3000', 'http://127.0.0.1:3000'];
  if (process.env.APP_ENV === 'test') origins.push('http://web:3000');
  const headers = request.headers;
  const host = headers.get('host'); const origin = headers.get('origin');
  const metadata = fetchHeaders.some(name => headers.has(name));
  const site = headers.get('sec-fetch-site');
  if (!host || !origins.some(value => new URL(value).host === host) ||
      (origin !== null && !origins.includes(origin)) ||
      (site !== null && !['same-origin', 'same-site', 'none'].includes(site)) ||
      (mutations.has(request.method) && metadata && origin === null) ||
      [...headers.keys()].some(name => /^(forwarded|x-forwarded-|x-tv-)/i.test(name))) {
    return error(403, 'request_forbidden', 'Request is not allowed');
  }
  if (mutations.has(request.method) && request.body !== null) {
    const contentType = headers.get('content-type') ?? '';
    const mediaType = contentType.split(';', 1)[0].trim().toLowerCase();
    const upload = request.method === 'POST' && uploadPath.test(new URL(request.url).pathname);
    if (mediaType !== 'application/json' && !(upload && mediaType === 'multipart/form-data' && /;\s*boundary=(?:"[^"\r\n]+"|[^;\s]+)(?:;|$)/i.test(contentType))) {
      return error(415, 'unsupported_media_type', 'A JSON body or vacancy multipart upload is required');
    }
  }
  return null;
}
export async function proxy(request: Request, path: string[]): Promise<Response> {
  const forbidden = validateBoundary(request);
  if (forbidden) return forbidden;
  if (!path.length || path.some(segment => !segment || segment === '.' || segment === '..' || /[/%\\\u0000-\u001f\u007f]/.test(segment))) {
    return error(400, 'invalid_path', 'Invalid API path');
  }
  // This is server configuration, never derived from the request or its headers.
  let internal: URL;
  try { internal = new URL(process.env.API_INTERNAL_URL ?? 'http://api:8000'); }
  catch { return error(502, 'upstream_unavailable', 'The API is temporarily unavailable'); }
  if (!['http:', 'https:'].includes(internal.protocol) || internal.username || internal.password || internal.pathname !== '/' || internal.search || internal.hash) {
    return error(502, 'upstream_unavailable', 'The API is temporarily unavailable');
  }
  const target = internal.origin + '/api/v1/' + path.map(encodeURIComponent).join('/') + new URL(request.url).search;
  const headers = new Headers();
  for (const name of ['content-type', 'accept', 'range']) {
    const value = request.headers.get(name); if (value !== null) headers.set(name, value);
  }
  headers.set('x-tv-original-host', request.headers.get('host')!);
  const origin = request.headers.get('origin'); if (origin !== null) headers.set('x-tv-original-origin', origin);
  for (const name of fetchHeaders) {
    const value = request.headers.get(name); if (value !== null) headers.set('x-tv-original-' + name, value);
  }
  const timeoutSignal = AbortSignal.timeout(60_000);
  const signal = request.signal ? AbortSignal.any([request.signal, timeoutSignal]) : timeoutSignal;
  const init: RequestInit & { duplex?: 'half' } = { method: request.method, headers, redirect: 'manual', cache: 'no-store', signal };
  if (!['GET', 'HEAD'].includes(request.method) && request.body) { init.body = request.body; init.duplex = 'half'; }
  try {
    const upstream = await fetch(target, init);
    const responseHeaders = new Headers();
    for (const name of ['content-type', 'content-disposition', 'accept-ranges', 'content-range', 'etag']) {
      const value = upstream.headers.get(name); if (value !== null) responseHeaders.set(name, value);
    }
    const hasNoBody = [204, 205, 304].includes(upstream.status) || request.method === 'HEAD';
    return new Response(hasNoBody ? null : upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return error(502, 'upstream_unavailable', 'The API is temporarily unavailable');
  }
}
