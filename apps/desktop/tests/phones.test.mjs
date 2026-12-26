import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createPhones, NOT_CONFIRMED, phonesQuestion, SWITCH_ON } from '../lib/phones.mjs';
import { PHONE_PORT_TAKEN } from '../lib/port.mjs';

const studio = ({ on = false, fails = () => null, running = () => null, blocked = () => null, confirm = () => true } = {}) => {
  const did = { restarts: [], saved: [], unserved: [], changed: 0 };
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
    busy: async () => running(),
    blocked: async () => blocked(),
    confirm: async (from) => confirm(from),
    unserved: (why, from) => did.unserved.push([why, from]),
    changed: () => did.changed++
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

test('switching on is confirmed first; declined changes nothing and says so', async () => {
  const asked = [];
  const { phones, did } = studio({ confirm: (from) => (asked.push(from), false) });
  await phones.start();
  assert.deepEqual(await phones.set(true, 'window'), { on: false, listening: false, problem: NOT_CONFIRMED });
  assert.deepEqual(asked, ['window']);
  assert.deepEqual(did.restarts, [false]);
  assert.deepEqual(did.saved, []);
});

test('switching off, and a start with phones kept on, ask nothing', async () => {
  let asked = 0;
  const { phones } = studio({ on: true, confirm: () => (asked++, true) });
  await phones.start();
  await phones.set(false);
  assert.equal(asked, 0);
});

test('a taken port is said before anything is asked or restarted', async () => {
  let asked = 0;
  const { phones, did } = studio({ blocked: () => PHONE_PORT_TAKEN, confirm: () => (asked++, true) });
  await phones.start();
  assert.deepEqual(await phones.set(true), { on: false, listening: false, problem: PHONE_PORT_TAKEN });
  assert.equal(asked, 0);
  assert.deepEqual(did.restarts, [false]);
  assert.deepEqual(did.saved, []);
});

test('a port taken at a start leaves phones off and keeps the choice', async () => {
  const { phones, did } = studio({ on: true, blocked: () => PHONE_PORT_TAKEN });
  await phones.start();
  assert.deepEqual(did.restarts, [false]);
  assert.deepEqual(phones.state(), { on: true, listening: false, problem: PHONE_PORT_TAKEN });
  assert.deepEqual(did.unserved, [[PHONE_PORT_TAKEN, undefined]]);
});

test('work that began while the question stood refuses the change', async () => {
  let answered = false;
  const { phones, did } = studio({
    confirm: () => (answered = true),
    running: () => (answered ? 'Not changed: an import' : null)
  });
  await phones.start();
  assert.equal((await phones.set(true)).problem, 'Not changed: an import');
  assert.deepEqual(did.restarts, [false]);
});

test('the question names what switching on does, and not doing it is the default', () => {
  const question = phonesQuestion();
  assert.match(question.detail, /^Other devices on your network will be able to reach this Studio\./);
  assert.equal(question.buttons[SWITCH_ON], 'Switch on');
  assert.equal(question.defaultId, 0);
  assert.equal(question.cancelId, 0);
});

test('why a switch on did not happen is heard: a taken port, and the service’s own refusal', async () => {
  const taken = studio({ blocked: () => PHONE_PORT_TAKEN });
  await taken.phones.start();
  await taken.phones.set(true, 'window');
  assert.deepEqual(taken.did.unserved, [[PHONE_PORT_TAKEN, 'window']]);

  const refused = studio({ fails: (network) => (network ? new Error('no network address') : null) });
  await refused.phones.start();
  await refused.phones.set(true, 'window');
  assert.deepEqual(refused.did.unserved, [['no network address', 'window']]);
});

test('work running and a declined question are not said a second time', async () => {
  const busy = studio({ running: () => 'Not changed: an import' });
  const declined = studio({ confirm: () => false });
  for (const { phones } of [busy, declined]) {
    await phones.start();
    await phones.set(true);
  }
  assert.deepEqual([...busy.did.unserved, ...declined.did.unserved], []);
});

test('a start that cannot serve the network says why, as a restart after a crash does', async () => {
  const { phones, did } = studio({ on: true, fails: (network) => (network ? new Error('no network') : null) });
  await phones.start();
  await phones.start();
  assert.deepEqual(did.unserved, [['no network', undefined], ['no network', undefined]]);
});

test('a port held by the app’s own leftover service is free once the home is', async () => {
  let restarted = false;
  const { phones, did } = studio({ on: true, blocked: () => (restarted ? null : PHONE_PORT_TAKEN) });
  const real = did.restarts;
  real.push = (network) => ((restarted = true), Array.prototype.push.call(real, network));
  await phones.start();
  assert.deepEqual([...real], [false, true]);
  assert.deepEqual(phones.state(), { on: true, listening: true, problem: null });
  assert.deepEqual(did.unserved, []);
});

test('why a switch failed is kept for the menu until something else is asked', async () => {
  const { phones } = studio({ blocked: () => PHONE_PORT_TAKEN });
  await phones.start();
  await phones.set(true);
  assert.equal(phones.state().problem, PHONE_PORT_TAKEN);
  await phones.set(false);
  assert.equal(phones.state().problem, null);
});

test('every start and switch is told, refused ones too', async () => {
  const { phones, did } = studio({ confirm: () => false });
  await phones.start();
  await phones.set(true);
  assert.equal(did.changed, 2);
});
