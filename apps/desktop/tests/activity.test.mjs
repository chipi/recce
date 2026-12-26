import assert from 'node:assert/strict';
import { test } from 'node:test';
import { findWork, projectWork, quitQuestion, STOP } from '../lib/activity.mjs';

const answers = (table) => async (where) => {
  if (!(where in table)) throw new Error(`${where}: 404`);
  return table[where];
};

const idle = {
  '/catalogs': { catalogs: [{ name: 'Default', move: null }] },
  '/projects': [{ id: 'p', name: 'Kitchen' }],
  '/projects/p': { runs: [] },
  '/projects/p/jobs': []
};

test('an idle Studio has no work and is not asked about', async () => {
  const work = await findWork(answers(idle));
  assert.deepEqual(work, []);
  assert.equal(quitQuestion(work), null);
});

test('a running move is named; one that stands still is not work', async () => {
  const work = await findWork(
    answers({
      ...idle,
      '/catalogs': {
        catalogs: [
          { name: 'A', move: { running: true, kind: 'originals' } },
          { name: 'B', move: { running: false, kind: 'results' } }
        ]
      }
    })
  );
  assert.deepEqual(work, ['A move between disks: originals of the catalog A']);
});

test('an open run of an import is work, a phone’s open capture and an ended import are not', () => {
  const runs = [
    { ended_at: null, device: 'import', import: { found: 3 } },
    { ended_at: null, device: 'video: a.mp4', import: {} },
    { ended_at: null, device: 'upload', import: {} },
    { ended_at: null, device: 'iPhone' },
    { ended_at: '2026-01-01T00:00:00Z', device: 'import', import: {} }
  ];
  assert.deepEqual(projectWork('Kitchen', runs, []), ['An import into Kitchen', 'Taking in an upload into Kitchen']);
});

test('a pass still being sent is work, one its server has is not', () => {
  assert.deepEqual(projectWork('K', [], [{ state: 'running', on_server: false }]), ['Sending a full pass of K to its server']);
  assert.deepEqual(projectWork('K', [], [{ state: 'running', on_server: true }, { state: 'failed', on_server: false }]), []);
});

test('a damaged project is passed over', async () => {
  const work = await findWork(answers({ ...idle, '/projects': [{ id: 'x', name: 'X', damaged: {} }] }));
  assert.deepEqual(work, []);
});

test('an answer that does not come is not taken for an idle Studio', async () => {
  await assert.rejects(findWork(answers({ '/catalogs': { catalogs: [] } })));
  const question = quitQuestion(null);
  assert.match(question.message, /did not say/);
  assert.equal(question.buttons[STOP], 'Stop and quit');
});

test('the question names the work and keeping is the default', () => {
  const question = quitQuestion(['An import into Kitchen']);
  assert.match(question.detail, /^An import into Kitchen\n/);
  assert.deepEqual(question.buttons, ['Keep running in the menu bar', 'Stop and quit']);
  assert.equal(question.defaultId, 0);
  assert.equal(question.cancelId, 0);
});
