// Raw ingress runs before Next adds forwarding headers to IncomingMessage.
import { createServer } from 'node:http';
import { randomBytes } from 'node:crypto';
import next from 'next';
const port = Number(process.env.PORT ?? 3000);
process.env.TV_INGRESS_TOKEN = randomBytes(32).toString('hex');
const app = next({ dev: process.env.NODE_ENV !== 'production', hostname: '0.0.0.0', port });
await app.prepare();
const handler = app.getRequestHandler();
const guarded = new Set(['host', 'origin', 'content-type', 'content-length', 'transfer-encoding', 'sec-fetch-site', 'sec-fetch-mode', 'sec-fetch-dest', 'sec-fetch-user']);
function validRawPath(target) {
  // Do not URL-parse request input: WHATWG/Next normalize traversal before routing.
  const pathname = (target ?? '').split('?', 1)[0];
  if (!pathname.startsWith('/') || /[\\#\u0000-\u001f\u007f]/.test(pathname)) return false;
  const segments = pathname.slice(1).split('/');
  return segments.every((segment, index) => {
    if (!segment) return index === segments.length - 1; // Root/trailing slash only.
    let decoded;
    try { decoded = decodeURIComponent(segment); } catch { return false; }
    return decoded !== '.' && decoded !== '..' && !/[/%\\\u0000-\u001f\u007f]/.test(decoded);
  });
}
const server = createServer((req, res) => {
  if (!validRawPath(req.url)) {
    res.writeHead(400, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ error: { code: 'invalid_path', message: 'Invalid request path' } }));
    return;
  }
  const origins = ['http://localhost:3000', 'http://127.0.0.1:3000'];
  if (process.env.APP_ENV === 'test') origins.push('http://web:3000');
  const seen = new Set();
  let forbidden = !origins.some(origin => new URL(origin).host === req.headers.host) ||
    (req.headers.origin !== undefined && !origins.includes(req.headers.origin));
  for (let index = 0; index < req.rawHeaders.length; index += 2) {
    const name = req.rawHeaders[index].toLowerCase();
    if (/^(forwarded|x-forwarded-|x-tv-)/.test(name) || (guarded.has(name) && seen.has(name))) forbidden = true;
    seen.add(name);
  }
  if (forbidden) {
    res.writeHead(403, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ error: { code: 'request_forbidden', message: 'Request is not allowed' } }));
    return;
  }
  req.headers['x-tv-ingress'] = process.env.TV_INGRESS_TOKEN;
  req.headers['x-tv-has-body'] = (Number(req.headers['content-length'] ?? 0) > 0 || req.headers['transfer-encoding']) ? '1' : '0';
  handler(req, res);
});
server.listen(port, '0.0.0.0', () => console.log(`TalentVector listening on port ${port}`));
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => { server.close(); app.close().finally(() => process.exit(0)); });
