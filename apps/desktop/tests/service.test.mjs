import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import {
  LogTail,
  alreadyRunning,
  alreadyRunningMessage,
  buildArgs,
  childEnv,
  lastSaid,
  listeningLine,
  mayRestart,
  resolveHome,
  resolveRuntime,
  stopChild,
  whileHeld,
  waitUntilReady
} from '../lib/service.mjs';

const repo = path.resolve(import.meta.dirname, '../../..');

test('the home is the one a plain recon studio uses unless one is given', () => {
  assert.equal(resolveHome({}, '/u/x'), '/u/x/.local/share/recce/studio');
  assert.equal(resolveHome({ RECCE_STUDIO_HOME: '/s' }, '/u/x'), '/s');
  assert.equal(resolveHome({ RECCE_STUDIO_HOME: '/s', RECCE_DESKTOP_HOME: '/d' }, '/u/x'), '/d');
  assert.equal(resolveHome({ RECCE_DESKTOP_HOME: '~/h' }, '/u/x'), '/u/x/h');
});

test('the service is started on loopback, without a browser and with no token in its arguments', () => {
  const runtime = resolveRuntime({ repoRoot: '/r' });
  assert.equal(runtime.python, '/r/.venv/bin/python');
  assert.equal(runtime.cwd, '/r');
  const args = buildArgs({ runtime, home: '/h', port: 5000 });
  assert.deepEqual(args, [
    '/r/apps/desktop/python/supervised.py', 'studio', '--host', '127.0.0.1', '--port', '5000',
    '--home', '/h', '--ui', '/r/apps/studio/build', '--no-open', '--local-compute'
  ]);
  assert.ok(!args.includes('--token'));
  assert.ok(!args.includes('--network-port'), 'the service refuses it on loopback');
});

test('switched on, phones are served by the same command as recon studio on the network', () => {
  const args = buildArgs({ runtime: resolveRuntime({ repoRoot: '/r' }), home: '/h', port: 5000, network: true });
  assert.equal(args[args.indexOf('--host') + 1], '0.0.0.0');
  assert.equal(args[args.indexOf('--port') + 1], '5000', 'the window keeps its port');
  assert.equal(args[args.indexOf('--network-port') + 1], '8710');
  assert.ok(!args.includes('--no-tls'));
});

test('the packaged app runs the bundled Python, isolated and writing nothing into itself', () => {
  const runtime = resolveRuntime({ packaged: true, resources: '/A.app/Contents/Resources', userHome: '/u/x' });
  assert.equal(runtime.python, '/A.app/Contents/Resources/engine/bin/python3');
  assert.equal(runtime.ui, '/A.app/Contents/Resources/studio-ui');
  assert.equal(runtime.cwd, '/u/x');
  const args = buildArgs({ runtime, home: '/h', port: 5000 });
  assert.deepEqual(args.slice(0, 5), ['-I', '-B', '-u', '/A.app/Contents/Resources/launcher/supervised.py', 'studio']);
  const env = childEnv({}, { packaged: true });
  assert.equal(env.PYTHONDONTWRITEBYTECODE, '1');
  assert.equal(env.PYTHONNOUSERSITE, '1');
});

test('a Studio that holds the home is recognised in the service’s own words', () => {
  const line = 'recon studio: another Studio (process 41, port 8710) is using /h; a second Studio needs its own --home';
  assert.deepEqual(alreadyRunning(['noise', line]), { pid: 41, port: 8710 });
  assert.match(alreadyRunningMessage({ pid: 41, port: 8710 }), /process 41, port 8710.*just closed Recce Studio.*kill 41/s);
  const unnamed = alreadyRunning(['recon studio: another Studio (another process) is using /h; x']);
  assert.deepEqual(unnamed, { pid: null, port: null });
  assert.doesNotMatch(alreadyRunningMessage(unnamed), /kill|null/);
  assert.equal(alreadyRunning(['recon studio: no network address to serve HTTPS on']), null);
});

test('the service’s reason is its last line that is not a warning', () => {
  assert.equal(lastSaid(['recon studio: no network address to serve HTTPS on', 'recon studio: warning: x']), 'no network address to serve HTTPS on');
  assert.equal(lastSaid(['Traceback']), undefined);
});

test('Windows finds the venv interpreter where Windows puts it', () => {
  assert.equal(resolveRuntime({ repoRoot: '/r', platform: 'win32' }).python, path.join('/r', '.venv', 'Scripts', 'python.exe'));
});

test('the child gets unbuffered output and none of Electron’s switches', () => {
  const env = childEnv({ PATH: '/bin', ELECTRON_RUN_AS_NODE: '1', PYTHONHOME: '/x', PYTHONPATH: '/y' });
  assert.deepEqual(env, { PATH: '/bin', PYTHONUNBUFFERED: '1' });
});

test('only the child’s own listening line, for this port, counts', () => {
  const said = 'INFO:     Uvicorn running on http://127.0.0.1:5000 (Press CTRL+C to quit)';
  assert.equal(listeningLine(said, 5000), true);
  assert.equal(listeningLine(said, 500), false);
  assert.equal(listeningLine('Studio engine on http://127.0.0.1:5000/api/v1', 5000), false);
});

test('the log tail keeps the last lines, whole, and never the token', () => {
  const tail = new LogTail(3);
  tail.push('one\ntwo\nStudio tok');
  tail.push('en: s3cr3t-value\nthree\nfour');
  assert.deepEqual(tail.lines(), ['Studio token: [hidden]', 'three', 'four']);
});

const clock = () => {
  let t = 0;
  return { now: () => t, sleep: async (ms) => void (t += ms) };
};

test('health is not asked until the child says it listens', async () => {
  let asked = 0;
  let listening = false;
  const c = clock();
  await waitUntilReady({
    ...c,
    exited: () => null,
    listening: () => listening,
    healthy: async () => {
      asked += 1;
      return true;
    },
    sleep: async (ms) => {
      await c.sleep(ms);
      if (c.now() >= 500) listening = true;
    },
    timeoutMs: 5000
  });
  assert.equal(asked, 1);
  assert.ok(c.now() >= 500);
});

test('a child that ends ends the wait at once', async () => {
  await assert.rejects(
    waitUntilReady({ ...clock(), exited: () => 2, listening: () => false, healthy: async () => true, timeoutMs: 5000 }),
    /ended with code 2/
  );
});

test('the wait is bounded', async () => {
  const c = clock();
  await assert.rejects(
    waitUntilReady({ ...c, exited: () => null, listening: () => true, healthy: async () => false, timeoutMs: 3000 }),
    /did not answer within 3 s/
  );
  assert.ok(c.now() >= 3000 && c.now() < 4000);
});

test('a crashing service is restarted three times in five minutes, not for ever', () => {
  assert.equal(mayRestart([], 1000), true);
  assert.equal(mayRestart([1, 2], 1000), true);
  assert.equal(mayRestart([1, 2, 3], 1000), false);
  assert.equal(mayRestart([1, 2, 3], 1000 + 300_000), true);
});

const node = async (code) => {
  const child = spawn(process.execPath, ['-e', `${code}; console.log('up')`], { stdio: ['pipe', 'pipe', 'ignore'] });
  await once(child.stdout, 'data');
  return child;
};

test('stopping asks first', async () => {
  const child = await node("process.on('SIGTERM', () => process.exit(0)); setInterval(() => {}, 1000)");
  assert.equal(await stopChild(child, { graceMs: 5000 }), 'exited');
  assert.equal(child.exitCode, 0);
});

test('a child that does not stop in time is killed', { skip: process.platform === 'win32' }, async () => {
  const child = await node("process.on('SIGTERM', () => {}); setInterval(() => {}, 1000)");
  assert.equal(await stopChild(child, { graceMs: 200 }), 'killed');
  assert.equal(child.signalCode, 'SIGKILL');
});

test('a child that is gone already is not waited for', async () => {
  const child = await node('0');
  await once(child, 'exit');
  assert.equal(await stopChild(child, { graceMs: 100 }), 'exited');
});

const python = path.join(repo, '.venv/bin/python');

test('the Python child ends when the pipe to its parent closes', { skip: !existsSync(python) }, async () => {
  const code = [
    'import signal, sys, time',
    `sys.path.insert(0, ${JSON.stringify(path.join(repo, 'apps/desktop/python'))})`,
    'import supervised',
    'signal.signal(signal.SIGTERM, lambda *_: sys.exit(7))',
    'supervised.watch_parent(grace_s=5)',
    "print('up', flush=True)",
    'time.sleep(60)'
  ].join('\n');
  const child = spawn(python, ['-c', code], { stdio: ['pipe', 'pipe', 'inherit'] });
  await once(child.stdout, 'data');
  const ended = once(child, 'exit');
  child.stdin.end();
  const timer = setTimeout(() => child.kill('SIGKILL'), 10_000);
  const [exit] = await ended;
  clearTimeout(timer);
  assert.equal(exit, 7);
});

test('the packaged app’s service takes no PATH and no library from whoever started the app', () => {
  const env = childEnv({ PATH: '/planted', DYLD_INSERT_LIBRARIES: '/x.dylib', HOME: '/u' }, { packaged: true, platform: 'darwin' });
  assert.equal(env.PATH, '/usr/bin:/bin:/usr/sbin:/sbin');
  assert.equal(env.DYLD_INSERT_LIBRARIES, undefined);
  assert.equal(env.HOME, '/u');
  assert.equal(childEnv({ PATH: '/mine' }).PATH, '/mine');
});

const held = () => Object.assign(new Error('held'), { holder: { pid: 1 } });

test('a held home is tried again until its holder has gone', async () => {
  let tries = 0;
  assert.equal(await whileHeld(async () => (++tries < 4 ? Promise.reject(held()) : 'up'), clock()), 'up');
  assert.equal(tries, 4);
});

test('a holder that stays is said after about 25 s', async () => {
  const time = clock();
  await assert.rejects(whileHeld(async () => Promise.reject(held()), time), /held/);
  assert.equal(time.now(), 25_000);
});

test('another failure, and a quit, are not waited for', async () => {
  let tries = 0;
  await assert.rejects(whileHeld(async () => Promise.reject(new Error(`no ${++tries}`)), clock()), /no 1/);
  await assert.rejects(whileHeld(async () => Promise.reject(held()), { ...clock(), stop: () => true }), /held/);
});
