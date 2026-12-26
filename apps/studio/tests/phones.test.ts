import { test } from 'node:test';
import assert from 'node:assert/strict';
import { addressMark, ago, codeAddresses, otherAddresses, pairedWords, usedAgoWords } from '../src/lib/phones.ts';

const now = 1_000_000_000;

test('times ago read in the largest whole unit', () => {
  assert.equal(ago(now - 5, now), 'just now');
  assert.equal(ago(now + 30, now), 'just now');
  assert.equal(ago(now - 60, now), '1 minute ago');
  assert.equal(ago(now - 5 * 60, now), '5 minutes ago');
  assert.equal(ago(now - 2 * 3600, now), '2 hours ago');
  assert.equal(ago(now - 3 * 86400, now), '3 days ago');
  assert.equal(ago(now - 65 * 86400, now), '2 months ago');
  assert.equal(ago(now - 800 * 86400, now), '2 years ago');
});

test('a phone says when it paired and when it was last seen', () => {
  const p = { id: 'x', client_name: 'Phone', paired_at: now - 3 * 86400, last_used_at: null };
  assert.equal(pairedWords(p, now), 'paired 3 days ago');
  assert.equal(usedAgoWords(p, now), 'never used');
  assert.equal(usedAgoWords({ ...p, last_used_at: now - 300 }, now), 'last used 5 minutes ago');
  assert.equal(pairedWords({ ...p, paired_at: null }, now), 'paired, date not recorded');
});

const address = (url: string, works = true) => ({ host: url, url, kind: 'home network', works, reason: 'r' });

test('the recommended address is not listed a second time', () => {
  const a = address('https://10.0.0.5:8710');
  const b = address('https://studio.lan:8710', false);
  const reach = { addresses: [a, b], recommended: { ...a, why: 'w' }, blockers: [] };
  assert.deepEqual(otherAddresses(reach), [b]);
  assert.deepEqual(otherAddresses({ ...reach, recommended: null }), [a, b]);
});

test('an address says whether the phone can use it', () => {
  const open = { addresses: [], recommended: null, blockers: [] };
  const shut = { ...open, blockers: [{ id: 'tls_off', text: 't' }] };
  assert.equal(addressMark(address('u'), open), 'Works');
  assert.equal(addressMark(address('u'), shut), 'Works once fixed');
  assert.equal(addressMark(address('u', false), shut), 'Does not work');
});

test('under a pair code only what a phone can use is listed', () => {
  const p = { code: '123456', expires_in_s: 300, addresses: ['a', 'b'] };
  assert.deepEqual(codeAddresses({ ...p, usable_addresses: ['b'] }), ['b']);
  assert.deepEqual(codeAddresses({ ...p, usable_addresses: [] }), []);
  assert.deepEqual(codeAddresses(p), ['a', 'b']);
});

test('an address never seen to connect is not said to work', () => {
  const open = { addresses: [], recommended: null, blockers: [] };
  const a = { ...address('u'), untried: true };
  assert.equal(addressMark(a, open), 'Not tried on an iPhone yet');
  assert.equal(addressMark(a, { ...open, blockers: [{ id: 'tls_off', text: 't' }] }), 'Not tried on an iPhone yet');
});
