/* Instrumentify demo service worker.
 *
 * Every request under <scope>/app/ is forwarded to the host page (demo/index.html),
 * which runs the real Flask app inside a Pyodide web worker and answers with a
 * WSGI response. Nothing here talks to a server: the "backend" lives in the tab.
 */
const SCOPE_PATH = new URL(self.registration.scope).pathname; // e.g. "/demo/"
const MOUNT = SCOPE_PATH.replace(/\/$/, '') + '/app';        // e.g. "/demo/app"
const REQUEST_TIMEOUT_MS = 90000;

let hostClientId = null;

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));

self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'host-ready' && event.source) {
    hostClientId = event.source.id;
  }
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname === MOUNT || url.pathname.startsWith(MOUNT + '/')) {
    event.respondWith(bridge(event.request));
  }
});

async function findHost() {
  const all = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
  const hosts = all.filter((c) => c.frameType === 'top-level' && new URL(c.url).pathname.startsWith(SCOPE_PATH));
  if (!hosts.length) return null;
  return hosts.find((c) => c.id === hostClientId) || hosts.find((c) => c.focused) || hosts[0];
}

function hostMissing() {
  const html = `<!doctype html><meta charset="utf-8"><title>Demo not running</title>
<body style="font:16px/1.5 system-ui;padding:3rem;max-width:36rem;color:#102129">
<h1 style="font-size:1.4rem">The demo tab that runs the app was closed.</h1>
<p>Open <a href="${SCOPE_PATH}">${SCOPE_PATH}</a> to start Instrumentify again.</p></body>`;
  return new Response(html, { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8' } });
}

async function bridge(request) {
  const host = await findHost();
  if (!host) return hostMissing();

  const headers = {};
  request.headers.forEach((value, key) => { headers[key] = value; });
  const method = request.method.toUpperCase();
  const body = (method === 'GET' || method === 'HEAD') ? null : await request.arrayBuffer();

  return new Promise((resolve) => {
    const channel = new MessageChannel();
    const timer = setTimeout(() => {
      resolve(new Response('The demo app did not answer in time. Reload the demo page.', { status: 504 }));
    }, REQUEST_TIMEOUT_MS);
    channel.port1.onmessage = (event) => {
      clearTimeout(timer);
      const r = event.data;
      if (r.error) {
        resolve(new Response('Demo app error: ' + r.error, { status: 500, headers: { 'Content-Type': 'text/plain' } }));
        return;
      }
      const respHeaders = new Headers();
      for (const [k, v] of r.headers) {
        const key = k.toLowerCase();
        if (key === 'set-cookie' || key === 'transfer-encoding' || key === 'connection') continue;
        respHeaders.append(k, v);
      }
      const noBody = r.status === 204 || r.status === 304 || method === 'HEAD';
      resolve(new Response(noBody ? null : r.body, { status: r.status, headers: respHeaders }));
    };
    const transfer = [channel.port2];
    if (body) transfer.push(body);
    host.postMessage({ type: 'wsgi', method, url: request.url, headers, body }, transfer);
  });
}
