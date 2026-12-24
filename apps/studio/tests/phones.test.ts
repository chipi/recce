import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ago, pairedWords, usedAgoWords } from '../src/lib/phones.ts';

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
