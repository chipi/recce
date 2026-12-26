import { test } from 'node:test';
import assert from 'node:assert/strict';
import { api, configureAuth } from '../src/lib/api.ts';
import { damagedNotice, defaultPath, diskText, folderName, formatBytes, markOpen, reason, stillMeasuring, usedShare } from '../src/lib/catalogs.ts';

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

const measured = { path: '/h', bytes: 1, disk: null };
const parts = { originals: 1, results: 1, caches: 1, catalog: 1 };
const counted = { home: measured, catalog: { ...measured, id: 'a', name: 'Default', parts } };
const place = { move: 'm', kind: 'originals' as const, disk: '/Volumes/a' };

test('an old place still being measured is asked about again, one that cannot be reached is not', () => {
  assert.equal(stillMeasuring(view, counted, [], [{ items: [], measuring: [place] }]), true);
  assert.equal(stillMeasuring(view, null, [], [{ items: [], measuring: [place] }]), true);
  assert.equal(stillMeasuring(view, counted, [], [{ items: [], unreachable: [place] }]), false);
});

test('forgotten disks still being looked into are asked about again, unreachable ones are not', () => {
  const state = (forgotten_state: 'measuring' | 'unreachable') => ({ ...counted, catalog: { ...counted.catalog, forgotten_state } });
  assert.equal(stillMeasuring(view, counted, [state('measuring')]), true);
  assert.equal(stillMeasuring(view, counted, [state('unreachable')]), false);
});

test('a location’s size is waited for in any catalog, unless its folder is missing', () => {
  const at = { path: '/d', default: false, local: true, disk_name: 'd', disk: null, bytes: null };
  const rows = (s: 'ok' | 'missing') => [{ ...counted, catalog: { ...counted.catalog, locations: { originals: { ...at, state: s } } as never } }];
  assert.equal(stillMeasuring(view, counted, rows('ok')), true);
  assert.equal(stillMeasuring(view, counted, rows('missing')), false);
});

test('a damaged list of catalogs is said with each path once, until the service stops saying it', () => {
  const kept = '/h/catalogs.json.damaged-1';
  const said = `The list of catalogs was damaged and is made anew: add what it lacks. The damaged file is kept at ${kept}.`;
  const lead = 'The list of catalogs was damaged and is made anew: add what it lacks.';
  const found = ['/d/wedding', '/d/sea'];
  const damaged = { kept, message: `${said} Found beside it and not added: /d/wedding, /d/sea.`, found };
  assert.deepEqual(damagedNotice({ ...view, damaged }), { text: lead, kept, found });
  assert.deepEqual(damagedNotice({ ...view, damaged: { kept, message: said, found: [] } }), { text: lead, kept, found: [] });
  assert.equal(damagedNotice(view), null);
  assert.equal(damagedNotice(null), null);
});

test('opening another catalog keeps what is said of a damaged list', () => {
  const damaged = { kept: '/h/c', message: 'm', found: [] };
  assert.deepEqual(markOpen({ ...view, damaged }, 'b').damaged, damaged);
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

test('a found folder is added under its own name, and only as a folder that is there', async () => {
  assert.equal(folderName('/d/wedding'), 'wedding');
  assert.equal(folderName('/d/sea/'), 'sea');
  assert.equal(folderName('D:\\shoots\\Church 2024'), 'Church 2024');
  assert.equal(folderName('/'), 'Catalog');
  assert.equal(folderName(`/d/${'x'.repeat(300)}`).length, 200);
  let sent = '';
  const real = globalThis.fetch;
  globalThis.fetch = (async (_: string, init: RequestInit) => {
    sent = String(init.body);
    return new Response('{}', { headers: { 'content-type': 'application/json' } });
  }) as typeof fetch;
  configureAuth({ token: () => 't', refused: () => {} });
  try {
    await api.createCatalog('wedding', '/d/wedding', true);
  } finally {
    globalThis.fetch = real;
  }
  assert.deepEqual(JSON.parse(sent), { name: 'wedding', path: '/d/wedding', existing: true });
});
