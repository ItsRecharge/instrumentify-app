/* Host-page controller for the Instrumentify demo.
 *
 * Responsibilities: register the service worker, boot the Pyodide worker, relay
 * WSGI requests between the two, drive the loading screen and the demo chrome.
 */
(function () {
  const MOUNT = new URL('app', location.href).pathname; // "/demo/app"
  const ORIGIN = location.origin;

  const els = {
    loader: document.getElementById('loader'),
    steps: document.getElementById('loader-steps'),
    error: document.getElementById('loader-error'),
    frame: document.getElementById('app-frame'),
    shell: document.getElementById('shell'),
    roleButtons: Array.from(document.querySelectorAll('[data-login-as]')),
    publicButton: document.getElementById('btn-public'),
    resetButton: document.getElementById('btn-reset'),
    openButton: document.getElementById('btn-open'),
    address: document.getElementById('address'),
  };

  let worker = null;
  let seq = 0;
  const pending = new Map();
  let manifest = null;

  function setStage(key, label) {
    if (!els.steps) return;
    const items = Array.from(els.steps.querySelectorAll('li'));
    let reached = false;
    items.forEach((li) => {
      if (li.dataset.stage === key) {
        li.dataset.state = 'active';
        li.querySelector('.label').textContent = label;
        reached = true;
      } else if (!reached) {
        li.dataset.state = 'done';
      } else {
        li.dataset.state = '';
      }
    });
  }

  function fail(message) {
    if (els.error) {
      els.error.hidden = false;
      els.error.querySelector('.detail').textContent = message;
    }
    els.loader.dataset.state = 'error';
  }

  function unsupported() {
    fail('This browser cannot run the in-page demo (it needs Service Workers and WebAssembly). Try current Chrome, Edge, Firefox or Safari, and make sure you are not in a private window.');
  }

  function startWorker() {
    if (worker) worker.terminate();
    pending.clear();
    worker = new Worker(new URL('worker.js', location.href), { name: 'instrumentify-demo' });
    worker.onmessage = (event) => {
      const msg = event.data;
      if (msg.type === 'stage') setStage(msg.key, msg.label);
      else if (msg.type === 'ready') onReady();
      else if (msg.type === 'fatal') fail(msg.message);
      else if (msg.type === 'res') {
        const port = pending.get(msg.id);
        pending.delete(msg.id);
        if (!port) return;
        if (msg.error) port.postMessage({ error: msg.error });
        else port.postMessage({ status: msg.status, headers: msg.headers, body: msg.body }, [msg.body]);
      }
    };
    worker.onerror = (event) => fail(event.message || 'The demo worker crashed.');
    worker.postMessage({ type: 'boot', manifest, mount: MOUNT, origin: ORIGIN });
  }

  function relay(event) {
    const msg = event.data;
    if (!msg || msg.type !== 'wsgi' || !event.ports[0]) return;
    const port = event.ports[0];
    if (!worker) { port.postMessage({ error: 'demo app is not running' }); return; }
    const id = ++seq;
    pending.set(id, port);
    const transfer = msg.body ? [msg.body] : [];
    worker.postMessage({ type: 'req', id, method: msg.method, url: msg.url, headers: msg.headers, body: msg.body }, transfer);
  }

  function navigate(path) {
    els.frame.src = MOUNT + path;
  }

  function onReady() {
    setStage('start', 'Ready');
    els.loader.dataset.state = 'done';
    els.shell.hidden = false;
    const start = (manifest.start || '/');
    navigate(start);
    setTimeout(() => { els.loader.hidden = true; }, 350);
  }

  function wireChrome() {
    els.roleButtons.forEach((btn) => {
      btn.addEventListener('click', () => navigate('/__demo/login-as/' + btn.dataset.loginAs));
    });
    if (els.publicButton) els.publicButton.addEventListener('click', () => navigate('/__demo/logout'));
    if (els.resetButton) {
      els.resetButton.addEventListener('click', () => {
        els.shell.hidden = true;
        els.loader.hidden = false;
        els.loader.dataset.state = '';
        setStage('runtime', 'Restarting');
        startWorker();
      });
    }
    if (els.openButton) {
      els.openButton.addEventListener('click', () => window.open(els.frame.contentWindow ? els.frame.contentWindow.location.href : MOUNT + '/', '_blank'));
    }
    els.frame.addEventListener('load', () => {
      try {
        const inner = els.frame.contentWindow.location;
        if (els.address) els.address.textContent = inner.pathname.replace(MOUNT, '') || '/';
        const path = inner.pathname;
        els.roleButtons.forEach((b) => { b.classList.toggle('is-active', false); });
        if (path.startsWith(MOUNT + '/admin') || path.startsWith(MOUNT + '/instruments') || path.startsWith(MOUNT + '/add_instrument')) {
          const b = els.roleButtons.find((x) => x.dataset.loginAs === 'admin'); if (b) b.classList.add('is-active');
        }
      } catch (e) { /* cross-origin never happens here, but be safe */ }
    });
  }

  function insecureContext() {
    // Service workers only exist on https (or localhost). If we were opened over plain http,
    // hop to https when it answers; otherwise say exactly what is wrong.
    const httpsUrl = 'https://' + location.host + location.pathname + location.search + location.hash;
    fail('The demo needs a secure connection. Checking https://' + location.host + ' now.');
    fetch('https://' + location.host + '/demo/manifest.json', { mode: 'no-cors', cache: 'no-store' })
      .then(() => { location.replace(httpsUrl); })
      .catch(() => {
        fail('This page was opened over plain http, and the browser only allows the in-page demo on https. ' +
             'The certificate for ' + location.host + ' is still being issued; try https://' + location.host + '/demo/ again in a few minutes.');
      });
  }

  async function main() {
    if (location.protocol === 'http:' && !/^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname)) { insecureContext(); return; }
    if (!('serviceWorker' in navigator) || typeof WebAssembly === 'undefined') { unsupported(); return; }
    try {
      manifest = await (await fetch(new URL('manifest.json', location.href), { cache: 'no-store' })).json();
    } catch (e) {
      fail('Could not load the demo manifest. The site may still be deploying; try again in a minute.');
      return;
    }
    wireChrome();
    navigator.serviceWorker.addEventListener('message', relay);
    let registration;
    try {
      registration = await navigator.serviceWorker.register(new URL('sw.js', location.href), { scope: new URL('./', location.href).pathname });
      await navigator.serviceWorker.ready;
    } catch (e) {
      fail('Service worker registration failed: ' + (e && e.message ? e.message : e));
      return;
    }
    if (!navigator.serviceWorker.controller) {
      await new Promise((resolve) => {
        navigator.serviceWorker.addEventListener('controllerchange', resolve, { once: true });
        setTimeout(resolve, 3000);
      });
    }
    if (!navigator.serviceWorker.controller) { location.reload(); return; }
    navigator.serviceWorker.controller.postMessage({ type: 'host-ready' });
    if (registration.active) registration.active.postMessage({ type: 'host-ready' });
    startWorker();
  }

  main();
})();
