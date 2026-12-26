import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import vm from 'node:vm';

const ORIGIN = 'http://127.0.0.1:5000';
const source = readFileSync(path.resolve(import.meta.dirname, '..', 'preload.cjs'), 'utf8');

function load(origin = ORIGIN) {
  const got = { bridge: null, sent: [], listeners: {} };
  vm.runInNewContext(source, {
    require: () => ({
      contextBridge: { exposeInMainWorld: (_, bridge) => (got.bridge = bridge) },
      ipcRenderer: { invoke: () => {}, send: (...args) => got.sent.push(args) }
    }),
    process: { argv: [`--recce-origin=${ORIGIN}`] },
    location: { origin, href: `${origin}/` },
    localStorage: { setItem: () => {} },
    addEventListener: (type, act) => (got.listeners[type] = act),
    URL
  });
  return got;
}

const click = (href, isTrusted = true) => {
  const event = { isTrusted, prevented: false, composedPath: () => [{ tagName: 'SPAN' }, { tagName: 'A', href }] };
  event.preventDefault = () => (event.prevented = true);
  return event;
};

test('the page is given the phone switch and nothing else', () => {
  assert.deepEqual(Object.keys(load().bridge), ['phones']);
});

test('a person’s click on a link elsewhere is what opens the browser', () => {
  const { listeners, sent } = load();
  const event = click('https://example.org/s/1');
  listeners.click(event);
  assert.equal(event.prevented, true);
  assert.deepEqual(sent, [['recce:open-external', 'https://example.org/s/1']]);
});

test('a script’s click, a link of the Studio’s own and another scheme send nothing', () => {
  const { listeners, sent } = load();
  listeners.click(click('https://example.org/?d=1', false));
  listeners.click(click(`${ORIGIN}/projects`));
  listeners.click(click('file:///etc/hosts'));
  listeners.click({ isTrusted: true, composedPath: () => [{ tagName: 'BUTTON' }] });
  assert.deepEqual(sent, []);
});

test('a page that is not the Studio’s gets neither', () => {
  const { bridge, listeners } = load('https://example.org');
  assert.equal(bridge, null);
  assert.deepEqual(listeners, {});
});
