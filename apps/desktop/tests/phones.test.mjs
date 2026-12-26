import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createPhones } from '../lib/phones.mjs';

const studio = ({ on = false, fails = () => null, running = () => null } = {}) => {
  const did = { restarts: [], saved: [] };
  let wanted = on;
  const phones = createPhones({
    wanted: () => wanted,
    save: (next) => {
      wanted = next;
      did.saved.push(next);
    },
    restart: async (network) => {
      did.restarts.push(network);
      const why = fails(network);
      if (why) throw why;
    },
    busy: async () => running()
  });
  return { phones, did };
};

test('off until switched on: the Studio starts on loopback only', async () => {
  const { phones, did } = studio();
  await phones.start();
  assert.deepEqual(did.restarts, [false]);
  assert.deepEqual(phones.state(), { on: false, listening: false, problem: null });
});

test('switching on restarts on the network and is kept; off again the same way', async () => {
  const { phones, did } = studio();
  await phones.start();
  assert.deepEqual(await phones.set(true), { on: true, listening: true, problem: null });
  assert.deepEqual(await phones.set(false), { on: false, listening: false, problem: null });
  assert.deepEqual(did.restarts, [false, true, false]);
  assert.deepEqual(did.saved, [true, false]);
});

test('asking for what is already so restarts nothing', async () => {
  const { phones, did } = studio();
  await phones.start();
  await phones.set(false);
  assert.deepEqual(did.restarts, [false]);
});

test('running work refuses the change and says why', async () => {
  const { phones, did } = studio({ running: () => 'Not changed: an import' });
  await phones.start();
  assert.deepEqual(await phones.set(true), { on: false, listening: false, problem: 'Not changed: an import' });
  assert.deepEqual(did.restarts, [false]);
  assert.deepEqual(did.saved, []);
});

test('a network that cannot be served leaves the setting and the Studio as they were', async () => {
  const { phones, did } = studio({ fails: (network) => (network ? new Error('no network') : null) });
  await phones.start();
  assert.deepEqual(await phones.set(true), { on: false, listening: false, problem: 'no network' });
  assert.deepEqual(did.restarts, [false, true, false]);
  assert.deepEqual(did.saved, []);
});

test('at a start without a network the Studio comes up on loopback and keeps the choice', async () => {
  const { phones, did } = studio({ on: true, fails: (network) => (network ? new Error('no network') : null) });
  await phones.start();
  assert.deepEqual(did.restarts, [true, false]);
  assert.deepEqual(phones.state(), { on: true, listening: false, problem: 'no network' });
  assert.deepEqual(did.saved, []);
});

test('a failure loopback would meet too is not tried twice', async () => {
  const { phones, did } = studio({ on: true, fails: () => Object.assign(new Error('held'), { fatal: true }) });
  await assert.rejects(phones.start(), /held/);
  assert.deepEqual(did.restarts, [true]);
});

test('two changes are made one after the other', async () => {
  const { phones, did } = studio();
  await phones.start();
  await Promise.all([phones.set(true), phones.set(false)]);
  assert.deepEqual(did.restarts, [false, true, false]);
});
