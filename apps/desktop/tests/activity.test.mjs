import assert from 'node:assert/strict';
import { test } from 'node:test';
import { findWork, projectWork, quitQuestion, STOP } from '../lib/activity.mjs';

// A service from before `/activity`, which answers 404 there.
const answers = (table) => async (where) => {
  if (!(where in table)) throw Object.assign(new Error(`${where}: 404`), { status: 404 });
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
  assert.deepEqual(question.buttons, [process.platform === 'darwin' ? 'Keep running in the menu bar' : 'Keep running', 'Stop and quit']);
  assert.equal(question.defaultId, 0);
  assert.equal(question.cancelId, 0);
});

test('a pass that runs here and a download are named, and go on next time', () => {
  const work = ['A full pass of Kitchen is running on this computer', 'OpenMVS is being downloaded'];
  const { detail } = quitQuestion(work);
  assert.ok(detail.startsWith(`${work.join('\n')}\n\n`));
  assert.match(detail, /full pass .*goes on from its finished steps next time/);
  assert.match(detail, /download .*goes on where it stopped/);
});

test('the button that keeps it running says where it then is', () => {
  assert.equal(quitQuestion(['x'], 'darwin').buttons[0], 'Keep running in the menu bar');
  assert.equal(quitQuestion(['x'], 'linux').buttons[0], 'Keep running');
});

test('the service’s own account of its work is what is asked about', async () => {
  const asked = [];
  const work = await findWork(async (where) => {
    asked.push(where);
    return { items: [{ kind: 'export', label: 'An export of Kitchen is being written' }] };
  });
  assert.deepEqual(work, ['An export of Kitchen is being written']);
  assert.deepEqual(asked, ['/activity']);
});

test('only a service without the route is asked the old way', async () => {
  const asked = [];
  const failing = (status) => async (where) => {
    asked.push(where);
    throw Object.assign(new Error(`${where}: ${status}`), { status });
  };
  await assert.rejects(findWork(failing(500)));
  assert.deepEqual(asked, ['/activity']);
});
