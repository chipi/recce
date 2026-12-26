import { test } from 'node:test';
import assert from 'node:assert/strict';
import { configureAuth } from '../src/lib/api.ts';
import {
  abandonedText,
  canAbandon,
  canDiscard,
  canResume,
  fileName,
  forgottenText,
  isOver,
  missingText,
  oldCopiesText,
  oldPlaces,
  phaseText,
  progressText,
  stuck,
  type StuckMove
} from '../src/lib/storage.ts';

const move: StuckMove = {
  id: 'm', catalog: 'c', kind: 'originals', source: '/a', target: '/b', mode: 'copy', phase: 'switched', running: false,
  bytes_done: 100, bytes_total: 100, files_done: 4, files_total: 4, current: null, seconds_left: null, error: null,
  message: null, damaged: [], kept: [], switched: true, missing: ['/Volumes/gone']
};

test('a disk is given up only after the switch, with one missing', () => {
  assert.equal(canAbandon(move), true);
  assert.equal(canAbandon({ ...move, switched: false }), false);
  assert.equal(canAbandon({ ...move, switched: false, actions: ['abandon'] }), true);
  assert.equal(canAbandon({ ...move, missing: [] }), false);
  assert.equal(canAbandon({ ...move, running: true }), false);
  assert.equal(canDiscard({ ...move, phase: 'switching' }), false);
  assert.match(missingText({ ...move, switched: false, phase: 'copying' }, '/d'), /Discard puts things back/);
  const over = { ...move, phase: 'abandoned' as StuckMove['phase'] };
  assert.equal(isOver(over), true);
  assert.equal(phaseText(over), 'Given up on a disk');
});

test('what was given up is said plainly', () => {
  const none = { files: 0, bytes: 0 };
  const got = abandonedText({
    disk: '/Volumes/gone', kept_old: { files: 3, bytes: 3000 }, on_missing: none,
    only_there: { count: 1, files: ['/Volumes/gone/a'] }, not_taken: { count: 0, files: [] }, unlisted: false
  });
  assert.deepEqual(got, [
    'Nothing was deleted.',
    'Old copies not removed: 3 files, 3 kB.',
    'Only on the missing disk, and lost unless it returns: 1 file.'
  ]);
  assert.equal(
    oldCopiesText({ move: 'm', kind: 'originals', disk: '/Volumes/a', cause: 'abandoned', removable: true, files: 2, bytes: 2e9, paths: [] }),
    'Old copies left from an abandoned move on /Volumes/a: 2 files, 2 GB'
  );
  assert.equal(fileName('/a/b/x.jpg.recce-part'), 'x.jpg.recce-part');
  assert.match(progressText({ ...move, late_files: 2 }), /, and 2 files made since$/);
});

test('the typed confirmations are sent as typed', async () => {
  const calls: string[] = [];
  const real = globalThis.fetch;
  globalThis.fetch = (async (url: string, init: RequestInit) => {
    calls.push(`${init.method ?? 'GET'} ${url} ${init.body ?? ''}`.trim());
    return Response.json({});
  }) as typeof fetch;
  configureAuth({ token: () => 't', refused: () => {} });
  try {
    await stuck.abandon('m', 'Default', '/d');
    await stuck.removeOld('m', 'Default');
    await stuck.removeLeftover('c', '/a/x.recce-part', 'x.recce-part');
  } finally {
    globalThis.fetch = real;
  }
  assert.deepEqual(calls, [
    'POST /api/v1/moves/m/abandon {"confirm":"Default","disk":"/d"}',
    'POST /api/v1/moves/m/old-copies/remove {"confirm":"Default"}',
    'POST /api/v1/catalogs/c/leftover {"path":"/a/x.recce-part","confirm":"x.recce-part"}'
  ]);
});

test('the buttons are those the Studio says it would accept', () => {
  const held = { ...move, switched: false, phase: 'copying' as const, actions: ['resume' as const] };
  assert.deepEqual([canResume(held), canDiscard(held), canAbandon(held)], [true, false, false]);
  assert.match(missingText(held, '/d'), /Connect it/);
  assert.equal(canResume({ ...held, actions: [] }), false);
});

const at = (disk: string, move = disk) => ({ move, kind: 'originals' as const, disk });

test('a place that has not answered is a row of its own, once, without a size', () => {
  const got = oldPlaces({ items: [], measuring: [at('/a', '1'), at('/a', '2'), at('/b')] });
  assert.deepEqual(got, [
    { disk: '/a', state: 'measuring', text: 'What a move left on /a: measuring…' },
    { disk: '/b', state: 'measuring', text: 'What a move left on /b: measuring…' }
  ]);
});

test('a place that cannot be reached is said so, and not also as measuring', () => {
  const got = oldPlaces({ items: [], measuring: [at('/a', '1')], unreachable: [at('/a', '2')] });
  assert.deepEqual(got, [{ disk: '/a', state: 'unreachable', text: '/a cannot be reached, so what a move left there is not known.' }]);
  assert.deepEqual(oldPlaces({ items: [] }), []);
});

test('forgotten folders that are not known of are said to be measured or out of reach', () => {
  assert.equal(forgottenText('measuring'), 'Folders this catalog stopped using: measuring…');
  assert.equal(forgottenText('unreachable'), 'A folder this catalog stopped using cannot be reached, so what it holds is not known.');
  assert.equal(forgottenText(undefined), '');
});
