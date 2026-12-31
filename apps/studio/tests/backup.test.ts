import { test } from 'node:test';
import assert from 'node:assert/strict';
import { broughtLines, endedWords, holdsWords, lastWords, problemWords, sentWords, type BackupLast } from '../src/lib/backup.ts';

const now = new Date('2026-12-30T12:00:00Z');
const last: BackupLast = { at: '2026-12-18T12:00:00Z', lean: false, bytes: 4e10, projects: 3, photographs: 1204, missing: 0, damaged: 0, left_out: 0, named: [], more: 0 };

test('when the last backup was made is said in days', () => {
  assert.equal(lastWords(null, now), 'Last backup: Never');
  assert.equal(lastWords(last, now), 'Last backup: 12 days ago');
  assert.equal(lastWords({ ...last, at: '2026-12-30T01:00:00Z' }, now), 'Last backup: today');
  assert.equal(lastWords({ ...last, at: '2026-12-29T11:00:00Z' }, now), 'Last backup: 1 day ago');
});

test('what a backup holds, how far it is and how it ended', () => {
  assert.equal(holdsWords(1, 1), '1 project, 1 photograph.');
  assert.equal(holdsWords(3, 1204), '3 projects, 1,204 photographs.');
  assert.equal(sentWords(1.2e9, 4e10), 'Writing the backup: 1.2 GB of about 40 GB');
  assert.equal(endedWords(last), 'The backup is written: 40 GB, 3 projects, 1,204 photographs.');
});

test('missing, damaged and left out are counted, and nothing is said when all is whole', () => {
  assert.equal(problemWords(last), '');
  assert.equal(problemWords({ ...last, missing: 1 }), '1 file was missing.');
  assert.equal(problemWords({ ...last, missing: 2, damaged: 1, left_out: 1 }), '2 files were missing. 1 file was damaged. 1 thing was left out.');
});

test('a backup brought back says what was imported and what was left as it is', () => {
  const lines = broughtLines({
    projects: [
      { folder: 'a', name: 'Boat', state: 'imported', detail: '' },
      { folder: 'b', name: 'Shed', state: 'already_there', detail: '' },
      { folder: 'c', name: 'Mill', state: 'refused', detail: 'the disk is full' }
    ],
    settings: 1
  });
  assert.deepEqual(lines, [
    'Imported: Boat.',
    'Already in this catalog, left as they are: Shed.',
    'Not imported: Mill (the disk is full).',
    'Workflows and presets brought in: 1.'
  ]);
  assert.deepEqual(broughtLines({ projects: [], settings: 0 }), ['The backup holds no project.']);
});
