/* Instrumentify demo worker: boots CPython (Pyodide) and runs the real Flask app.
 *
 * Messages in:  {type:'boot', manifest, mount, origin}
 *               {type:'req', id, method, url, headers, body}
 * Messages out: {type:'stage', key, label}     progress for the loading screen
 *               {type:'ready'}
 *               {type:'res', id, status, headers, body}
 *               {type:'fatal', message}
 */
let pyodide = null;
let handleRequest = null;

function stage(key, label) { postMessage({ type: 'stage', key, label }); }

async function boot({ manifest, mount, origin }) {
  const base = manifest.pyodideBase;
  stage('runtime', 'Downloading the Python runtime');
  importScripts(base + 'pyodide.js');
  pyodide = await loadPyodide({ indexURL: base });

  stage('packages', 'Installing Flask and friends');
  await pyodide.loadPackage(manifest.pyodidePackages);
  const micropip = pyodide.pyimport('micropip');
  const wheelUrls = manifest.wheels.map((w) => new URL('wheels/' + w, self.location.href).href);
  await micropip.install(wheelUrls, { deps: false });
  micropip.destroy();

  stage('app', 'Unpacking Instrumentify');
  const zipResp = await fetch(new URL(manifest.bundle, self.location.href).href);
  if (!zipResp.ok) throw new Error('Could not download the app bundle (' + zipResp.status + ')');
  const zip = await zipResp.arrayBuffer();
  pyodide.FS.mkdir('/app');
  pyodide.unpackArchive(zip, 'zip', { extractDir: '/app' });

  stage('start', 'Starting the app');
  pyodide.globals.set('DEMO_MOUNT', mount);
  pyodide.globals.set('DEMO_ORIGIN', origin);
  const bridgeSrc = pyodide.FS.readFile('/app/demo_bridge.py', { encoding: 'utf8' });
  await pyodide.runPythonAsync(bridgeSrc);
  handleRequest = pyodide.globals.get('handle_request');
  postMessage({ type: 'ready' });
}

function serve(msg) {
  const headers = pyodide.toPy(msg.headers || {});
  const body = msg.body ? new Uint8Array(msg.body) : null;
  let result;
  try {
    result = handleRequest(msg.method, msg.url, headers, body);
  } finally {
    headers.destroy();
  }
  const status = result.get('status');
  const hdrs = result.get('headers').toJs();
  const bodyView = result.get('body').toJs();
  result.destroy();
  const out = new Uint8Array(bodyView.byteLength);
  out.set(bodyView);
  postMessage({ type: 'res', id: msg.id, status, headers: hdrs, body: out.buffer }, [out.buffer]);
}

onmessage = async (event) => {
  const msg = event.data;
  if (msg.type === 'boot') {
    try {
      await boot(msg);
    } catch (err) {
      postMessage({ type: 'fatal', message: String(err && err.message || err) });
    }
  } else if (msg.type === 'req') {
    try {
      serve(msg);
    } catch (err) {
      postMessage({ type: 'res', id: msg.id, error: String(err && err.message || err) });
    }
  }
};
