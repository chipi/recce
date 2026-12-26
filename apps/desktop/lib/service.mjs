import path from 'node:path';
import { PHONE_PORT } from './port.mjs';

const RESTARTS = 3;
const RESTART_WINDOW_MS = 5 * 60_000;

// The one place that knows where the interpreter is: a checkout's .venv, or the Python in the bundle.
export function resolveRuntime({ repoRoot, resources, userHome, packaged = false, platform = process.platform }) {
  if (packaged) {
    return {
      python: path.join(resources, 'engine', 'bin', 'python3'),
      // No user site-packages or PYTHON* from outside, and no .pyc written into the signed bundle.
      flags: ['-I', '-B', '-u'],
      cwd: userHome,
      launcher: path.join(resources, 'launcher', 'supervised.py'),
      ui: path.join(resources, 'studio-ui')
    };
  }
  const venv = platform === 'win32' ? ['.venv', 'Scripts', 'python.exe'] : ['.venv', 'bin', 'python'];
  return {
    python: path.join(repoRoot, ...venv),
    flags: [],
    cwd: repoRoot,
    launcher: path.join(repoRoot, 'apps', 'desktop', 'python', 'supervised.py'),
    ui: path.join(repoRoot, 'apps', 'studio', 'build')
  };
}

export function resolveHome(env, userHome) {
  const named = env.RECCE_DESKTOP_HOME || env.RECCE_STUDIO_HOME || '~/.local/share/recce/studio';
  return path.resolve(named.replace(/^~(?=$|[/\\])/, userHome));
}

// A host that is not loopback makes `recon studio` serve TLS there, on `--network-port`, and plain
// HTTP on loopback still, on `--port`: the window's origin is the same with phones on and off.
export function buildArgs({ runtime, home, port, network = false }) {
  return [
    ...runtime.flags,
    runtime.launcher,
    'studio',
    '--host', network ? '0.0.0.0' : '127.0.0.1',
    '--port', String(port),
    ...(network ? ['--network-port', String(PHONE_PORT)] : []),
    '--home', home,
    '--ui', runtime.ui,
    '--no-open'
  ];
}

// What launchd gives an app opened from the Finder.
const SYSTEM_PATH = '/usr/bin:/bin:/usr/sbin:/sbin';

export function childEnv(env, { packaged = false, platform = process.platform } = {}) {
  const kept = Object.entries(env).filter(
    ([k]) => !k.startsWith('ELECTRON_') && k !== 'PYTHONHOME' && k !== 'PYTHONPATH' && !(packaged && k.startsWith('DYLD_'))
  );
  // The variables reach the Pythons the service starts, which the interpreter's own flags do not.
  // The service finds tools by PATH: one chosen by whoever started the app would run as the app.
  const bundled = packaged
    ? { PYTHONDONTWRITEBYTECODE: '1', PYTHONNOUSERSITE: '1', ...(platform === 'darwin' ? { PATH: SYSTEM_PATH } : {}) }
    : {};
  return { ...Object.fromEntries(kept), PYTHONUNBUFFERED: '1', ...bundled };
}

export function listeningLine(line, port) {
  return line.includes(`Uvicorn running on http://127.0.0.1:${port} `);
}

// What `recon studio` says when another holds the home (recon/service/home.py, lock_home).
export function alreadyRunning(lines) {
  for (const line of lines) {
    const said = line.match(/another Studio \((?:process (\d+), port (\d+)|another process)\) is using /);
    if (said) return { pid: said[1] ? Number(said[1]) : null, port: said[2] ? Number(said[2]) : null };
  }
  return null;
}

export function alreadyRunningMessage({ pid, port }) {
  const what = pid ? `process ${pid}${port ? `, port ${port}` : ''}` : 'another process';
  const stop = pid ? `, or run "kill ${pid}"` : '';
  return `A Studio is already running on this computer (${what}). If you have just closed Recce Studio, its service may still be stopping: open the app again in a moment. Otherwise press Ctrl+C in the Terminal window where "recon studio" runs${stop}, then open the app again.`;
}

// A shell that was killed leaves its service up to 20 s to stop (python/supervised.py), and its
// hold on the home with it: a held home is tried again before anything is said.
export const HELD_MS = 25_000;

export async function whileHeld(
  start,
  { ms = HELD_MS, everyMs = 1000, now = Date.now, sleep = (t) => new Promise((r) => setTimeout(r, t)), stop = () => false } = {}
) {
  const deadline = now() + ms;
  for (;;) {
    try {
      return await start();
    } catch (err) {
      if (!err.holder || now() >= deadline || stop()) throw err;
      await sleep(everyMs);
    }
  }
}

// The service's own last word on why it gave up.
export const lastSaid = (lines) => lines
  .findLast((l) => l.startsWith('recon studio: ') && !l.startsWith('recon studio: warning: '))
  ?.slice('recon studio: '.length);

const hidden = (line) => line.replace(/(Studio token: ).*/, '$1[hidden]');

export class LogTail {
  #kept = [];
  #open = '';

  constructor(max = 40) {
    this.max = max;
  }

  // Returns the lines this chunk completed.
  push(chunk) {
    const parts = (this.#open + chunk).split('\n');
    this.#open = parts.pop();
    const whole = parts.map(hidden);
    this.#kept = [...this.#kept, ...whole].slice(-this.max);
    return whole;
  }

  // A service that dies mid-line said something there too.
  lines() {
    return [...this.#kept, ...(this.#open ? [hidden(this.#open)] : [])].slice(-this.max);
  }
}

// Health alone proves nothing: whoever holds the port answers it. The child's own line says it bound.
export async function waitUntilReady({
  exited,
  listening,
  healthy,
  timeoutMs,
  intervalMs = 100,
  now = Date.now,
  sleep = (ms) => new Promise((r) => setTimeout(r, ms))
}) {
  const deadline = now() + timeoutMs;
  for (;;) {
    const code = exited();
    if (code !== null) throw new Error(`The Studio's service ended with code ${code} before it answered.`);
    if (listening() && (await healthy())) return;
    if (now() >= deadline) throw new Error(`The Studio's service did not answer within ${Math.round(timeoutMs / 1000)} s.`);
    await sleep(intervalMs);
  }
}

export async function healthy(port, send = fetch) {
  try {
    const res = await send(`http://127.0.0.1:${port}/api/v1/health`, { signal: AbortSignal.timeout(1000) });
    const body = await res.json();
    return res.ok && body.ok === true && 'api' in body;
  } catch {
    return false;
  }
}

export function mayRestart(restarts, now) {
  return restarts.filter((at) => now - at < RESTART_WINDOW_MS).length < RESTARTS;
}

export function stopChild(child, { graceMs, signal = 'SIGTERM' }) {
  if (child.exitCode !== null || child.signalCode !== null) return Promise.resolve('exited');
  return new Promise((resolve) => {
    let how = 'exited';
    const timer = setTimeout(() => {
      how = 'killed';
      child.kill('SIGKILL');
    }, graceMs);
    child.once('exit', () => {
      clearTimeout(timer);
      resolve(how);
    });
    // Windows has no SIGTERM to send: the closed pipe asks instead (python/supervised.py).
    if (process.platform === 'win32') child.stdin?.end();
    else child.kill(signal);
  });
}
