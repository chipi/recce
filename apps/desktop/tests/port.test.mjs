import assert from 'node:assert/strict';
import net from 'node:net';
import { test } from 'node:test';
import { addressesOf, canBind, choosePort, isTaken, osPort, PHONE_PORT, PHONE_PORT_TAKEN } from '../lib/port.mjs';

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

test('phones have the port `recon studio` has, and a taken one is said plainly', () => {
  assert.equal(PHONE_PORT, 8710);
  assert.match(PHONE_PORT_TAKEN, /port 8710/);
});

test('a port another program answers on is taken, a free one is not', async () => {
  const held = await hold();
  const { port } = held.address();
  assert.equal(await isTaken(port, ['127.0.0.1']), true);
  await new Promise((r) => held.close(r));
  assert.equal(await isTaken(port, ['127.0.0.1']), false);
});

test('asked on each outward IPv4 address, where phones are served', () => {
  const interfaces = {
    lo0: [{ family: 'IPv4', internal: true, address: '127.0.0.1' }],
    en0: [
      { family: 'IPv6', internal: false, address: 'fe80::1' },
      { family: 'IPv4', internal: false, address: '192.0.2.7' }
    ]
  };
  assert.deepEqual(addressesOf(interfaces), ['192.0.2.7']);
});
