import { test } from 'node:test';
import assert from 'node:assert/strict';
import { api, configureAuth, type Location, type Move } from '../src/lib/api.ts';
import { actionFor, canCancel, canDiscard, checkText, isOver, moveMark, newFolderError, phaseText, progressShare, progressText, roomText, timeLeft, totalText, whereText, clearable, stagingText } from '../src/lib/storage.ts';

const row: Location = { path: '/d', default: false, state: 'ok', local: true, disk_name: 'd', disk: null, bytes: 1 };
const move: Move = {
  id: 'm', catalog: 'c', kind: 'originals', source: '/a', target: '/b', mode: 'copy', phase: 'copying', running: true,
  bytes_done: 25, bytes_total: 100, files_done: 1, files_total: 4, current: null, seconds_left: null, error: null,
  message: null, damaged: [], kept: []
};

test('a row says where it is in words and offers the action that fits', () => {
  assert.equal(whereText(row), 'd · local disk');
  assert.equal(whereText({ ...row, disk_name: '/' }), 'system disk · local disk');
  assert.equal(whereText({ ...row, disk_name: '', local: false }), 'network');
  assert.equal(whereText({ ...row, disk_name: '', local: null }), 'disk of unknown kind');
  assert.equal(whereText({ ...row, disk_name: '', state: 'missing' }), 'not connected');
  assert.equal(whereText({ ...row, disk_name: '', state: 'moved', owner: '/old' }), 'belongs to a catalog that was at /old');
  assert.deepEqual(
    (['ok', 'missing', 'copy', 'moved', 'read_only'] as const).map((state) => actionFor({ ...row, state })),
    ['change', null, null, 'confirm', null]
  );
  assert.equal(roomText({ free_bytes: 5e9, total_bytes: 100e9 }), '5 GB free of 100 GB, 95% used, nearly full');
});

test('the check reads as what will happen, or why it will not', () => {
  const check = { mode: 'copy' as const, bytes: 41e9, files: 12300, free_bytes: 280e9, refused: null, note: null };
  assert.equal(checkText(check, 'Scratch'), 'Copies 41 GB · 12,300 files to Scratch; 280 GB free there.');
  assert.equal(checkText({ ...check, mode: 'rename', files: 1 }, 'x'), 'Moves 1 file to x, on the same disk: nothing is copied.');
  assert.equal(checkText(check, '/Volumes/Scratch/photos'), 'Copies 41 GB · 12,300 files to “photos”; 280 GB free there.');
  assert.equal(checkText({ ...check, refused: 'it is there already' }, 'x'), 'it is there already');
});

test('cancel is offered before the switch, discard only while the old place is in use', () => {
  assert.equal(canCancel(move), true);
  assert.equal(canCancel({ ...move, phase: 'removing' }), false);
  assert.equal(canDiscard(move), false);
  assert.equal(canDiscard({ ...move, running: false }), true);
  assert.equal(canDiscard({ ...move, running: false, phase: 'removing' }), false);
  assert.equal(isOver({ ...move, running: false, phase: 'failed' }), false);
  assert.equal(isOver({ ...move, running: false, phase: 'failed', rolled_back: true }), true);
  assert.equal(isOver({ ...move, running: false, phase: 'done' }), true);
  assert.equal(phaseText({ ...move, running: false }), 'Interrupted while: copying');
  assert.deepEqual([moveMark(null), moveMark(move), moveMark({ ...move, running: false })], ['', 'moving', 'move interrupted']);
});

test('progress counts bytes while copying and files while reading back', () => {
  assert.equal(progressShare(move), 0.25);
  assert.equal(progressShare({ ...move, phase: 'verifying', files_done: 3 }), 0.75);
  assert.equal(progressText(move), '1 of 4 files · 25 B of 100 B');
  assert.deepEqual([null, 30, 600, 7500].map(timeLeft), ['', 'under a minute left', 'about 10 min left', 'about 2 h 5 min left']);
});

test('a new folder is one plain name', () => {
  assert.equal(newFolderError('Photos 2026'), '');
  assert.equal(newFolderError(''), '');
  assert.match(newFolderError('.hidden'), /dot/);
  assert.match(newFolderError('a/b'), /slashes/);
  assert.equal(totalText([{ id: 'a', kind: 'upload', name: 'a', bytes: 2000, at: '' }]), '1 item, 2 kB');
});

test('the catalog moves by PATCH and a location by PUT, checked before started', async () => {
  const calls: string[] = [];
  const real = globalThis.fetch;
  globalThis.fetch = (async (url: string, init: RequestInit) => {
    calls.push(`${init.method} ${url} ${init.body}`);
    return Response.json({});
  }) as typeof fetch;
  configureAuth({ token: () => 't', refused: () => {} });
  try {
    await api.checkMove('c', 'catalog', { root: 'r', rel: 'a', new_folder: null });
    await api.startMove('c', 'originals', null);
  } finally {
    globalThis.fetch = real;
  }
  assert.deepEqual(calls, [
    'PATCH /api/v1/catalogs/c {"to":{"root":"r","rel":"a","new_folder":null},"check":true}',
    'PUT /api/v1/catalogs/c/locations/originals {"to":null,"check":false}'
  ]);
});

test('an unfinished import is offered to finish, never to clear', () => {
  const items = [
    { id: 'a', kind: 'pending' as const, name: 'upl-1', bytes: 1, at: '' },
    { id: 'b', kind: 'export' as const, name: 'x.zip', bytes: 1, at: '' }
  ];
  assert.deepEqual(clearable(items).map((i) => i.id), ['b']);
  assert.equal(stagingText(items[0]), 'An import that did not finish');
});
