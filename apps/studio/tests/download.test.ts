import { test } from 'node:test';
import assert from 'node:assert/strict';
import { download, missingWords, refusalIn, type Frame } from '../src/lib/download.ts';

const frame = (): Frame & { removed: boolean } => ({ src: '', hidden: false, onload: null, contentDocument: null, removed: false, remove() { this.removed = true; } });

test('the frame fetches the address, and stays while a file comes down', () => {
  const f = frame();
  const said: string[] = [];
  download('/api/v1/projects/p/export?ticket=t', (s) => said.push(s), f);
  assert.equal(f.src, '/api/v1/projects/p/export?ticket=t');
  assert.ok(f.hidden);
  f.onload!();
  assert.deepEqual(said, []);
  assert.ok(!f.removed);
});

test('an answer that is not a file is told in its own words', () => {
  const f = frame();
  const said: string[] = [];
  download('u', (s) => said.push(s), f);
  f.contentDocument = { body: { textContent: '{"detail":"the disk is full"}' } };
  f.onload!();
  assert.deepEqual(said, ['the disk is full']);
  assert.ok(f.removed);
  assert.equal(refusalIn('<oops>'), '<oops>');
  assert.equal(refusalIn(''), 'the download did not start');
});

test('an export says how many files it lacks and names the first of them', () => {
  assert.equal(missingWords('Boat', 0, []), '');
  assert.equal(
    missingWords('Boat', 1, ['runs/run-1/images/000001.nef']),
    '“Boat” is exported without 1 file that is no longer on disk: run-1/images/000001.nef. The export records it as missing.'
  );
  assert.equal(
    missingWords('Boat', 7, ['runs/r/images/a', 'runs/r/images/b']),
    '“Boat” is exported without 7 files that are no longer on disk: r/images/a, r/images/b and 5 more. The export records them as missing.'
  );
});
