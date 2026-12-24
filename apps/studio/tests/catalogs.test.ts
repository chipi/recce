import { test } from 'node:test';
import assert from 'node:assert/strict';
import { api, configureAuth } from '../src/lib/api.ts';
import { defaultPath, diskText, formatBytes, markOpen, partShares, reason, stillMeasuring, usedShare } from '../src/lib/catalogs.ts';

const entry = { id: 'a', name: 'Default', path: '/data/recce/projects', exists: true, open: true, projects: 2, bytes: 10, disk: null };
const view = { open: 'a', catalogs: [entry, { ...entry, id: 'b', open: false }] };

test('bytes read in the units disks are sold in, rolling over before 1000', () => {
  assert.equal(formatBytes(0), '0 B');
  assert.equal(formatBytes(999), '999 B');
  assert.equal(formatBytes(999_600), '1 MB');
  assert.equal(formatBytes(3_400_000), '3.4 MB');
  assert.equal(diskText({ free_bytes: 412e9, total_bytes: 1.9e12 }), '412 GB free of 1.9 TB');
});

test('a disk’s used share stays within 0 and 1', () => {
  assert.equal(usedShare({ free_bytes: 25, total_bytes: 100 }), 0.75);
  assert.equal(usedShare({ free_bytes: 200, total_bytes: 100 }), 0);
  assert.equal(usedShare({ free_bytes: 0, total_bytes: 0 }), 0);
});

test('the parts share the measured total; an unmeasured part has no width', () => {
  const got = partShares({ originals: 60, results: 40, caches: null, catalog: 0 });
  assert.deepEqual(got.map((p) => p.share), [0.6, 0.4, 0, 0]);
  assert.equal(got[2].bytes, null);
  assert.deepEqual(partShares(null).map((p) => p.share), [0, 0, 0, 0]);
});

test('a new catalog is previewed beside the first one, named from its name', () => {
  assert.equal(defaultPath(view, 'Wedding, June!'), '/data/recce/wedding-june');
  assert.equal(defaultPath(view, ' '), '/data/recce/<name>');
  assert.equal(defaultPath(null, 'x'), '');
});

test('opening another catalog moves the mark', () => {
  const got = markOpen(view, 'b');
  assert.equal(got.open, 'b');
  assert.deepEqual(got.catalogs.map((c) => c.open), [false, true]);
});

test('null figures are waited for, except a missing catalog’s', () => {
  const missing = { ...entry, exists: false, projects: null, bytes: null };
  assert.equal(stillMeasuring({ open: 'a', catalogs: [entry, missing] }, null), false);
  assert.equal(stillMeasuring({ open: 'a', catalogs: [{ ...entry, bytes: null }] }, null), true);
  const at = { path: '/h', bytes: 1, disk: null };
  const parts = { originals: 1, results: 1, caches: null, catalog: 1 };
  assert.equal(stillMeasuring(view, { home: at, catalog: { ...at, id: 'a', name: 'Default', parts } }), true);
  assert.equal(stillMeasuring(view, { home: at, catalog: { ...at, id: 'a', name: 'Default', parts: { ...parts, caches: 0 } } }), false);
});

test('a reason is shown without its status', () => {
  assert.equal(reason(new Error('409 A full pass is running.')), 'A full pass is running.');
});

test('removing only unlists; deleting files names the catalog; an empty answer is fine', async () => {
  const calls: string[] = [];
  const real = globalThis.fetch;
  globalThis.fetch = (async (url: string, init: RequestInit) => {
    calls.push(`${init.method} ${url}`);
    return new Response(null, { status: 204 });
  }) as typeof fetch;
  configureAuth({ token: () => 't', refused: () => {} });
  try {
    await api.removeCatalog('cat-1');
    await api.removeCatalog('cat-1', 'Sea & sand');
  } finally {
    globalThis.fetch = real;
  }
  assert.deepEqual(calls, ['DELETE /api/v1/catalogs/cat-1', 'DELETE /api/v1/catalogs/cat-1?delete_files=true&confirm=Sea%20%26%20sand']);
});
