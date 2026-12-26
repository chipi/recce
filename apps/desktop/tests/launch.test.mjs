import assert from 'node:assert/strict';
import { test } from 'node:test';
import { refusedStart } from '../lib/launch.mjs';

const app = '/Applications/Recce Studio.app/Contents/MacOS/Recce Studio';

test('a plain start, and the one macOS marks, are taken', () => {
  assert.equal(refusedStart([app]), null);
  assert.equal(refusedStart([app, '-psn_0_12345']), null);
});

test('any switch is refused, the ones that run another program among them', () => {
  for (const name of [
    '--gpu-launcher', '--renderer-cmd-prefix', '--utility-cmd-prefix', '--ppapi-plugin-launcher',
    '--no-sandbox', '--disable-gpu-sandbox', '--no-zygote', '--remote-debugging-port',
    '--remote-debugging-pipe', '--remote-allow-origins', '--js-flags', '--user-data-dir',
    '--use-mock-keychain', '-gpu-launcher', '--a-switch-nobody-has-thought-of'
  ]) {
    assert.equal(refusedStart([app, `${name}=/x`]), name, name);
    assert.equal(refusedStart([app, '-psn_0_1', name]), name, name);
  }
});

test('a loose argument is refused: it may be the value of a switch', () => {
  assert.equal(refusedStart([app, '/tmp/x']), '/tmp/x');
  assert.equal(refusedStart([app, '-psn_0_1x']), '-psn_0_1x');
});

test('a variable that takes the sandbox away is refused', () => {
  assert.equal(refusedStart([app], { ELECTRON_DISABLE_SANDBOX: '1' }), 'ELECTRON_DISABLE_SANDBOX');
  assert.equal(refusedStart([app], { PATH: '/x' }), null);
});
