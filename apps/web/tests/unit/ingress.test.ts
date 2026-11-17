/** Production Next path, using an echo upstream that exists only in this test. */
import { spawn, type ChildProcess } from 'node:child_process';
import { createServer, request as httpRequest, type Server } from 'node:http';
import { Readable } from 'node:stream';
import { createHash } from 'node:crypto';
import { afterAll, beforeAll, expect, test } from 'vitest';
let echo: Server; let web: ChildProcess; let base: string; let calls = 0;
function httpFetch(url: string, init: RequestInit = {}): Promise<Response> {
  return new Promise((resolve, reject) => {
    // Parse only the trusted base; preserve the literal HTTP request path.
    const origin = new URL(base);
    const outgoing = httpRequest({ hostname:origin.hostname, port:origin.port, path:url.slice(base.length), method:init.method ?? 'GET', headers:Object.fromEntries(new Headers(init.headers)) }, incoming => {
      const headers = new Headers(); for (const [name,value] of Object.entries(incoming.headers)) if (value !== undefined) headers.set(name, Array.isArray(value) ? value.join(', ') : value);
      resolve(new Response(Readable.toWeb(incoming) as ReadableStream, { status:incoming.statusCode, headers }));
    });
    outgoing.on('error',reject);
    if (init.body instanceof ReadableStream) Readable.fromWeb(init.body as import('node:stream/web').ReadableStream).pipe(outgoing); else outgoing.end();
  });
}
let received = { bytes: 0, hash: '', contentType: '' }; let output = '';
beforeAll(async () => {
  echo = createServer(async (req, res) => {
    calls++; let bytes = 0; const hash = createHash('sha256');
    for await (const chunk of req) { bytes += chunk.length; hash.update(chunk); }
    received = { bytes, hash: hash.digest('hex'), contentType: req.headers['content-type'] ?? '' };
    if (req.url === '/api/v1/health') { res.setHeader('content-type','application/json'); res.end('{"status":"ok","database":"ready"}'); }
    else { res.setHeader('content-type','application/octet-stream'); res.setHeader('content-disposition','attachment; filename="synthetic.bin"'); res.end(Buffer.from([0,255,128,42])); }
  });
  await new Promise<void>(resolve => echo.listen(0,'127.0.0.1',resolve));
  const address = echo.address(); if (!address || typeof address === 'string') throw Error('No address');
  const temporary = createServer(); await new Promise<void>(resolve => temporary.listen(0,'127.0.0.1',resolve));
  const free = temporary.address(); if (!free || typeof free === 'string') throw Error('No address');
  await new Promise<void>(resolve => temporary.close(() => resolve()));
  base = `http://127.0.0.1:${free.port}`;
  web = spawn(process.execPath, ['server.mjs'], { cwd: process.cwd(), env: { ...process.env, NODE_ENV:'production', APP_ENV:'local', PORT:String(free.port), API_INTERNAL_URL:`http://127.0.0.1:${address.port}`, NEXT_TELEMETRY_DISABLED:'1' }, stdio:['ignore','pipe','pipe'] });
  web.stdout?.on('data', chunk => { output += chunk; }); web.stderr?.on('data', chunk => { output += chunk; });
  for (let attempt=0; attempt<100; attempt++) {
    try { const response = await httpFetch(base+'/api/v1/health', { headers:{host:'localhost:3000'} }); if (response.ok) { await response.arrayBuffer(); return; } if (attempt === 99) output += ' HTTP '+response.status+' '+await response.text(); } catch { /* Await startup. */ }
    if (web.exitCode !== null) throw Error(output);
    await new Promise(resolve => setTimeout(resolve,100));
  }
  throw Error('Production server did not become ready: '+output);
}, 20000);
afterAll(async () => {
  if (web && web.exitCode === null) { web.kill('SIGTERM'); await new Promise<void>(resolve => web.once('exit', () => resolve())); }
  if (echo) { echo.closeAllConnections(); await new Promise<void>(resolve => echo.close(() => resolve())); }
});
test('production ingress allows health and rejects forged forwarding headers before upstream', async () => {
  const health = await httpFetch(base+'/api/v1/health', { headers:{host:'localhost:3000',origin:'http://localhost:3000','sec-fetch-site':'same-origin'} });
  expect(health.status).toBe(200); expect(await health.json()).toEqual({status:'ok',database:'ready'});
  for (const name of ['forwarded','x-forwarded-host','x-forwarded-for','x-forwarded-port','x-forwarded-proto','x-tv-ingress','x-tv-original-host']) {
    const before = calls; const response = await httpFetch(base+'/api/v1/health',{headers:{host:'localhost:3000',[name]:'forged'}});
    expect(response.status, name).toBe(403); await response.arrayBuffer(); expect(calls).toBe(before);
  }
});
test('production ingress permits bodyless CLI DELETE', async () => {
  const response = await httpFetch(base+'/api/v1/candidates/synthetic',{method:'DELETE',headers:{host:'localhost:3000'}});
  expect(response.status).toBe(200); await response.arrayBuffer(); expect(received.bytes).toBe(0); expect(received.contentType).toBe('');
});
test('production Next route streams201MiB, preserves boundary and binary response', async () => {
  const size = 201*1024*1024; const chunk = new Uint8Array(64*1024).fill(177); let sent = 0;
  const body = new ReadableStream({ pull(controller) { if(sent===size) return controller.close(); controller.enqueue(chunk); sent+=chunk.length; } });
  const response = await httpFetch(base+'/api/v1/vacancies/synthetic/uploads',{ method:'POST', headers:{host:'localhost:3000',origin:'http://localhost:3000','content-type':'multipart/form-data; boundary=production-stream','sec-fetch-site':'same-origin'},body,duplex:'half' } as RequestInit);
  expect(response.status).toBe(200); expect(new Uint8Array(await response.arrayBuffer())).toEqual(new Uint8Array([0,255,128,42])); expect(response.headers.get('content-disposition')).toContain('synthetic.bin');
  const hash=createHash('sha256'); for(let i=0;i<size;i+=chunk.length) hash.update(chunk);
  expect(received).toEqual({bytes:size,hash:hash.digest('hex'),contentType:'multipart/form-data; boundary=production-stream'});
});

test('production ingress rejects hostile page Host and Origin', async () => {
  for (const headers of [{host:'evil.test:3000'}, {host:'localhost:3000',origin:'https://evil.test'}] as Record<string,string>[]) {
    const response = await httpFetch(base+'/',{headers}); expect(response.status).toBe(403); await response.arrayBuffer();
  }
});


test.each([
  '/api/v1/a/../health', '/api/v1/a/./../health', '/api/v1/./health', '/api/v1/%2e/health',
  '/api/v1/a/%2e%2e/health', '/api/v1/a/%2E./health', '/api/v1/a/.%2e/health',
  '/outside/../api/v1/health', '/outside/%2e%2e/api/v1/health',
  '/api/v1/a%2f..%2fhealth', '/api/v1/a%5c..%5chealth',
  '/api/v1/a/..\\health', '/api/v1/%252e%252e/health', '/api/v1/%252fhealth',
  '/api/v1/%00/health', '/api/v1/%1f/health', '/api/v1/%7f/health',
  '/api/v1/%not-hex/health', '//outside/../api/v1/health',
])('raw ingress rejects literal unsafe request target %s before upstream', async path => {
  const before = calls;
  const response = await httpFetch(base+path, { headers:{host:'localhost:3000'} });
  expect(response.status, path).toBe(400);
  expect(await response.json()).toEqual({error:{code:'invalid_path',message:'Invalid request path'}});
  expect(calls, path).toBe(before);
});
test('raw ingress preserves root, actual asset paths and query delimiters', async () => {
  const response = await httpFetch(base+'/',{headers:{host:'localhost:3000'}});
  expect(response.status).toBe(200); const html = await response.text();
  const asset = html.match(/(?:src|href)="([^" ]+\/_next\/static\/[^" ]+)"/)?.[1] ?? html.match(/(?:src|href)="(\/_next\/static\/[^" ]+)"/)?.[1];
  expect(asset).toBeDefined();
  const staticResponse = await httpFetch(base+asset, {headers:{host:'localhost:3000'}});
  expect(staticResponse.status).toBe(200); await staticResponse.arrayBuffer();
  const query = await httpFetch(base+'/api/v1/health?return=../%2e%2e%2f%252f', {headers:{host:'localhost:3000'}});
  expect(query.status).toBe(200); await query.arrayBuffer();
});
