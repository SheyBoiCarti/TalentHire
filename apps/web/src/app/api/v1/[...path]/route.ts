import { proxy } from '@/lib/proxy';
export const runtime = 'nodejs';
async function handler(request: Request, context: { params: Promise<{ path: string[] }> }) {
  // Only server.mjs sees raw headers before Next synthesizes forwarding metadata.
  if (!process.env.TV_INGRESS_TOKEN || request.headers.get('x-tv-ingress') !== process.env.TV_INGRESS_TOKEN) {
    return Response.json({ error: { code: 'request_forbidden', message: 'Request is not allowed' } }, { status: 403 });
  }
  const headers = new Headers(request.headers);
  const hasBody = headers.get('x-tv-has-body') === '1';
  headers.delete('x-tv-ingress');
  headers.delete('x-tv-has-body');
  for (const name of ['x-forwarded-host', 'x-forwarded-port', 'x-forwarded-proto', 'x-forwarded-for']) headers.delete(name);
  const init: RequestInit & { duplex?: 'half' } = { method: request.method, headers, signal: request.signal };
  if (!['GET', 'HEAD'].includes(request.method) && hasBody && request.body) { init.body = request.body; init.duplex = 'half'; }
  const { path } = await context.params;
  return proxy(new Request(request.url, init), path);
}
export { handler as GET, handler as HEAD, handler as POST, handler as PUT, handler as PATCH, handler as DELETE };
