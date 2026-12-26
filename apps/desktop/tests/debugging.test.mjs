import assert from 'node:assert/strict';
import { test } from 'node:test';
import { debuggingSwitch } from '../lib/debugging.mjs';

const app = '/Applications/Recce Studio.app/Contents/MacOS/Recce Studio';

test('each debugging switch is found, in every form', () => {
  for (const name of ['remote-debugging-port', 'remote-debugging-pipe', 'remote-allow-origins']) {
    for (const args of [[`--${name}`], [`--${name}=9222`], [`--${name}`, '9222'], [`-${name}=*`], [`--${name.toUpperCase()}=1`]]) {
      assert.equal(debuggingSwitch([app, ...args]), `--${name}`, args.join(' '));
    }
  }
});

test('a start without one is left alone', () => {
  assert.equal(debuggingSwitch([app]), null);
  assert.equal(debuggingSwitch([app, '--use-mock-keychain', '--remote-debugging-portal', 'remote-debugging-port=1']), null);
});

test('what Chromium reads as the switch counts, whatever the arguments look like', () => {
  assert.equal(debuggingSwitch([app], (name) => name === 'remote-debugging-pipe'), '--remote-debugging-pipe');
});
