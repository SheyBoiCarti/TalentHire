import { createServer, type Server } from 'node:http';
import { createHash } from 'node:crypto';
import { afterAll, beforeAll, afterEach, expect, test, vi } from 'vitest';
import { proxy, validateBoundary } from '../../src/lib/proxy';

let server: Server;
let url: string;
let calls = 0;
let received: { bytes: number; hash: string; headers: Record<string, string | string[] | undefined>; method?: string; url?: string };
const binary = new Uint8Array([0, 255, 128, 13, 10, 42]);
beforeAll(async () => {
  server = createServer(async (req, res) => {
    calls++;
    const hash = createHash('sha256'); let bytes = 0;
    for await (const chunk of req) { bytes += chunk.length; hash.update(chunk); }
    received = { bytes, hash: hash.digest('hex'), headers: req.headers, method: req.method, url: req.url };
    res.writeHead(206, { 'content-type': 'application/octet-stream', 'content-disposition': 'attachment; filename="synthetic.bin"', 'content-range': 'bytes 0-5/6', 'accept-ranges': 'bytes', etag: '"synthetic"', 'set-cookie': 'secret=x', location: 'https://evil.test', 'x-private': 'no' });
    res.end(binary);
  });
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
  const address = server.address();
  if (!address || typeof address === 'string') throw Error('No address');
  url = `http://127.0.0.1:${address.port}`;
  vi.stubEnv('API_INTERNAL_URL', url);
});
afterAll(async () => { server.closeAllConnections(); await new Promise<void>(resolve => server.close(() => resolve())); vi.unstubAllEnvs(); });
afterEach(() => vi.restoreAllMocks());
function request(method = 'POST', headers: Record<string, string> = {}, body?: BodyInit, path = '/vacancies') {
  return new Request('http://localhost:3000/api/v1' + path + '?limit=2', { method, headers: { host: 'localhost:3000', ...headers }, ...(body !== undefined ? { body, duplex: 'half' } : {}) } as RequestInit);
}

test.each([
  { origin: 'https://evil.test' }, { host: 'evil.test:3000' }, { host: 'localhost' }, { host: 'localhost:3000.evil.test' },
  { 'sec-fetch-site': 'cross-site' }, { 'sec-fetch-mode': 'cors' }, { 'sec-fetch-dest': 'empty' },
  { forwarded: 'host=localhost:3000' }, { 'x-forwarded-host': 'localhost:3000' }, { 'x-tv-original-host': 'localhost:3000' },
] as Record<string, string>[])('rejects unsafe boundary before fetch: %j', async headers => {
  const spy = vi.spyOn(globalThis, 'fetch'); const before = calls;
  const response = await proxy(request('POST', { 'content-type': 'application/json', ...headers }, '{}'), ['vacancies']);
  expect(response.status).toBe(403); expect(spy).not.toHaveBeenCalled(); expect(calls).toBe(before);
});
test('hostile multipart upload never reaches upstream', async () => {
  const before = calls; const spy = vi.spyOn(globalThis, 'fetch');
  const response = await proxy(request('POST', { origin: 'https://evil.test', 'content-type': 'multipart/form-data; boundary=synthetic' }, 'unsafe', '/vacancies/synthetic/uploads'), ['vacancies','synthetic','uploads']);
  expect(response.status).toBe(403); expect(calls).toBe(before); expect(spy).not.toHaveBeenCalled();
});
test.each(['', '.', '..', 'a/b', 'a\\b', '%2f', '%2e%2e', '%252f', 'https://evil.test'])('rejects unsafe path %s', async segment => {
  const spy = vi.spyOn(globalThis, 'fetch');
  expect((await proxy(request('GET'), [segment])).status).toBe(400); expect(spy).not.toHaveBeenCalled();
});
test('preserves irregular multipart bytes, boundary and streamed binary response', async () => {
  const bytes = Buffer.concat([Buffer.from('--synthetic-boundary\r\nContent-Disposition: form-data; name="files"; filename="sample.pdf"\r\nContent-Type: application/pdf\r\n\r\n'), Buffer.from([0,255,128,10]), Buffer.from('\r\n--synthetic-boundary--\r\n')]);
  let offset = 0;
  const stream = new ReadableStream({ pull(controller) { if (offset === bytes.length) return controller.close(); const end = Math.min(offset + (offset % 17) + 1, bytes.length); controller.enqueue(bytes.subarray(offset, end)); offset = end; } });
  const contentType = 'multipart/form-data; boundary=synthetic-boundary';
  const response = await proxy(request('POST', { origin: 'http://localhost:3000', 'content-type': contentType, 'sec-fetch-site': 'same-origin', 'sec-fetch-mode': 'cors', 'sec-fetch-dest': 'empty', accept: '*/*', range: 'bytes=0-5', authorization: 'discard' }, stream, '/vacancies/synthetic/uploads'), ['vacancies','synthetic','uploads']);
  expect(received.bytes).toBe(bytes.length); expect(received.hash).toBe(createHash('sha256').update(bytes).digest('hex')); expect(received.headers['content-type']).toBe(contentType);
  expect(received.headers['x-tv-original-host']).toBe('localhost:3000'); expect(received.headers['x-tv-original-origin']).toBe('http://localhost:3000'); expect(received.headers['x-tv-original-sec-fetch-site']).toBe('same-origin'); expect(received.headers['x-tv-original-sec-fetch-mode']).toBe('cors'); expect(received.headers['x-tv-original-sec-fetch-dest']).toBe('empty');
  expect(received.headers.authorization).toBeUndefined(); expect(received.headers.origin).toBeUndefined(); expect(received.headers['content-length']).toBeUndefined(); expect(received.url).toBe('/api/v1/vacancies/synthetic/uploads?limit=2');
  expect(response.status).toBe(206); expect(new Uint8Array(await response.arrayBuffer())).toEqual(binary); expect(response.headers.get('content-disposition')).toContain('synthetic.bin'); expect(response.headers.get('content-range')).toBe('bytes 0-5/6'); expect(response.headers.get('set-cookie')).toBeNull(); expect(response.headers.get('location')).toBeNull();
});
test('streams the complete 201 MiB upload budget without body readers', async () => {
  const chunk = new Uint8Array(64 * 1024).fill(173); const size = 201 * 1024 * 1024; let sent = 0;
  const stream = new ReadableStream({ pull(controller) { if (sent === size) return controller.close(); controller.enqueue(chunk); sent += chunk.length; } });
  const req = request('POST', { 'content-type': 'multipart/form-data; boundary=budget' }, stream, '/vacancies/synthetic/uploads');
  const readArray = vi.spyOn(req, 'arrayBuffer'); const readForm = vi.spyOn(req, 'formData');
  const response = await proxy(req, ['vacancies','synthetic','uploads']);
  const hash = createHash('sha256'); for (let i = 0; i < size; i += chunk.length) hash.update(chunk);
  expect(received.bytes).toBe(size); expect(received.hash).toBe(hash.digest('hex')); expect(readArray).not.toHaveBeenCalled(); expect(readForm).not.toHaveBeenCalled(); await response.arrayBuffer();
});
test.each(['GET', 'HEAD'])('%s omits upstream body', async method => {
  const response = await proxy(request(method), ['health']); expect(received.method).toBe(method); expect(received.bytes).toBe(0); if (method === 'HEAD') expect(await response.text()).toBe(''); else await response.arrayBuffer();
});
test('allows bodyless CLI DELETE and rejects unsupported body types', () => {
  expect(validateBoundary(request('DELETE'))).toBeNull();
  expect(validateBoundary(request('POST', { 'content-type': 'text/plain' }, 'x'))?.status).toBe(415);
  expect(validateBoundary(request('POST', { 'content-type': 'multipart/form-data; boundary=x' }, 'x'))?.status).toBe(415);
  expect(validateBoundary(request('POST', { origin:'http://localhost:3000', 'sec-fetch-site':'same-origin', 'content-type':'application/json' }, '{}'))).toBeNull();
});
test('web:3000 origin exists only in test mode', () => {
  const req = new Request('http://web:3000/api/v1/health', { headers: { host:'web:3000', origin:'http://web:3000' } });
  vi.stubEnv('APP_ENV','local'); expect(validateBoundary(req)?.status).toBe(403);
  vi.stubEnv('APP_ENV','test'); expect(validateBoundary(req)).toBeNull(); vi.stubEnv('APP_ENV','local');
});
test('upstream failure has safe 502 envelope', async () => {
  vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(Error('secret upstream detail'));
  const response = await proxy(request('GET'), ['health']); expect(response.status).toBe(502); expect(await response.json()).toEqual({ error: { code:'upstream_unavailable', message:'The API is temporarily unavailable' } });
});
test('redirect is not followed', async () => {
  const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(null, { status: 302, headers: { location:'https://evil.test' } }));
  const response = await proxy(request('GET'), ['health']); expect(spy.mock.calls[0][1]).toMatchObject({ redirect:'manual', cache:'no-store' }); expect(response.status).toBe(302); expect(response.headers.get('location')).toBeNull();
});

test('invalid operator upstream URL yields safe502', async () => {
  vi.stubEnv('API_INTERNAL_URL', 'invalid URL');
  const response = await proxy(request('GET'), ['health']);
  expect(response.status).toBe(502); vi.stubEnv('API_INTERNAL_URL',url);
});
