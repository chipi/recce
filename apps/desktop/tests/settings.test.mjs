import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { feedUrl, readSettings, writeSettings } from '../lib/settings.mjs';

const scratch = (t) => {
  const home = mkdtempSync(path.join(os.tmpdir(), 'desktop-settings-'));
  t.after(() => rmSync(home, { recursive: true, force: true }));
  return home;
};

test('with nothing written, phones are off and no update is looked for', (t) => {
  assert.deepEqual(readSettings(scratch(t)), { phones: false, updateFeed: null });
});

test('a choice is kept, beside what else the file holds', (t) => {
  const home = scratch(t);
  writeFileSync(path.join(home, 'desktop.json'), '{"updateFeed": "https://example.test/feed.json"}');
  writeSettings(home, { phones: true });
  assert.deepEqual(readSettings(home), { phones: true, updateFeed: 'https://example.test/feed.json' });
  assert.equal(JSON.parse(readFileSync(path.join(home, 'desktop.json'), 'utf8')).phones, true);
});

test('a damaged file turns nothing on', (t) => {
  const home = scratch(t);
  for (const bad of ['{', 'null', '[]', '{"phones": "yes"}']) {
    writeFileSync(path.join(home, 'desktop.json'), bad);
    assert.equal(readSettings(home).phones, false, bad);
  }
});

test('an update feed is taken only over https', () => {
  assert.equal(feedUrl('https://example.test/f'), 'https://example.test/f');
  for (const bad of ['http://example.test/f', 'file:///tmp/f', '', undefined, 5]) {
    assert.equal(feedUrl(bad), null, String(bad));
  }
});
