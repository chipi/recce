import assert from 'node:assert/strict';
import net from 'node:net';
import { test } from 'node:test';
import { canBind, choosePort, osPort } from '../lib/port.mjs';

const hold = () =>
  new Promise((resolve) => {
    const s = net.createServer();
    s.listen(0, '127.0.0.1', () => resolve(s));
  });

test('the remembered port is kept while it is free', async () => {
  const free = await osPort();
  assert.equal(await choosePort(free), free);
});

test('a port another program holds is not chosen', async () => {
  const held = await hold();
  const { port } = held.address();
  assert.equal(await canBind(port), false);
  const got = await choosePort(port);
  assert.notEqual(got, port);
  assert.equal(await canBind(got), true);
  held.close();
});

test('nothing remembered, or nonsense, gives a free port', async () => {
  for (const bad of [undefined, null, 0, 80, 70000, '8710', 1.5]) {
    const got = await choosePort(bad);
    assert.ok(Number.isInteger(got) && got >= 1024, `${bad} gave ${got}`);
  }
});
