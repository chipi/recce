import path from 'node:path';

const RESTARTS = 3;
const RESTART_WINDOW_MS = 5 * 60_000;

// The one place that knows where the interpreter is: the packaged app swaps in its bundled Python here.
export function resolveRuntime({ repoRoot, platform = process.platform }) {
  const venv = platform === 'win32' ? ['.venv', 'Scripts', 'python.exe'] : ['.venv', 'bin', 'python'];
  return {
    python: path.join(repoRoot, ...venv),
    cwd: repoRoot,
    launcher: path.join(repoRoot, 'apps', 'desktop', 'python', 'supervised.py'),
    ui: path.join(repoRoot, 'apps', 'studio', 'build')
  };
}

export function resolveHome(env, userHome) {
  const named = env.RECCE_DESKTOP_HOME || env.RECCE_STUDIO_HOME || '~/.local/share/recce/studio';
  return path.resolve(named.replace(/^~(?=$|[/\\])/, userHome));
}

export function buildArgs({ runtime, home, port }) {
  return [
    runtime.launcher,
    'studio',
    '--host', '127.0.0.1',
    '--port', String(port),
    '--home', home,
    '--ui', runtime.ui,
    '--no-open'
  ];
}

export function childEnv(env) {
  const kept = Object.entries(env).filter(([k]) => !k.startsWith('ELECTRON_') && k !== 'PYTHONHOME' && k !== 'PYTHONPATH');
  return { ...Object.fromEntries(kept), PYTHONUNBUFFERED: '1' };
}

export function listeningLine(line, port) {
  return line.includes(`Uvicorn running on http://127.0.0.1:${port} `);
}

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
