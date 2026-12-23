import { test } from 'node:test';
import assert from 'node:assert/strict';
import { expiryText, kindLabel, passwordProblem, shareBody, viewsText } from '../src/lib/shares.ts';

test('a share with no options is anonymous and never expires', () => {
  assert.deepEqual(shareBody(), { kind: 'anonymous' });
  assert.deepEqual(shareBody({ kind: 'anonymous', lifetimeDays: null }), { kind: 'anonymous' });
});

test('a lifetime in days becomes seconds', () => {
  assert.deepEqual(shareBody({ lifetimeDays: 7 }), { kind: 'anonymous', expires_in_s: 604800 });
});

test('a password goes only with a protected share', () => {
  assert.deepEqual(shareBody({ kind: 'protected', password: 'long enough', lifetimeDays: 1 }), {
    kind: 'protected',
    password: 'long enough',
    expires_in_s: 86400
  });
  assert.equal('password' in shareBody({ kind: 'anonymous', password: 'left in the field' }), false);
});

test('the password rule matches the server: 8 to 256 characters', () => {
  assert.ok(passwordProblem('short'));
  assert.equal(passwordProblem('12345678'), null);
  assert.ok(passwordProblem('x'.repeat(257)));
});

test('expiry reads as never, expired, or time left', () => {
  const now = Date.parse('2026-12-23T12:00:00Z');
  assert.equal(expiryText({ expires_at: null, expired: false }, now), 'Never');
  assert.equal(expiryText({ expires_at: '2026-12-23T11:00:00Z', expired: true }, now), 'Expired');
  assert.equal(expiryText({ expires_at: '2026-12-23T11:00:00Z', expired: false }, now), 'Expired');
  assert.equal(expiryText({ expires_at: '2026-12-23T12:00:30Z', expired: false }, now), 'Under a minute left');
  assert.equal(expiryText({ expires_at: '2026-12-23T12:45:00Z', expired: false }, now), '45 min left');
  assert.equal(expiryText({ expires_at: '2026-12-24T12:00:00Z', expired: false }, now), '24 h left');
  assert.equal(expiryText({ expires_at: '2026-12-30T12:00:00Z', expired: false }, now), '7 days left');
});

test('views read with the right plural, and unknown when the server did not say', () => {
  assert.equal(viewsText(0), '0 views');
  assert.equal(viewsText(1), '1 view');
  assert.equal(viewsText(12), '12 views');
  assert.equal(viewsText(null), 'Unknown');
  assert.equal(viewsText(undefined), 'Unknown');
});

test('kinds have a plain label', () => {
  assert.equal(kindLabel('anonymous'), 'Anyone with the link');
  assert.equal(kindLabel('protected'), 'Needs a password');
});
