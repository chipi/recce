import { test } from 'node:test';
import assert from 'node:assert/strict';
import type { SetupStep, SetupView } from '../src/lib/api.ts';
import { after, before, onlyHere, shownSteps, startAt, summaryLines } from '../src/lib/setup.ts';

const view = (role: SetupView['role'], states: Partial<Record<SetupStep['id'], SetupStep['state']>> = {}): SetupView => ({
  needed: true,
  role,
  steps: (['catalog', 'permissions', 'rendering', 'nodes', 'phone'] as const).map((id) => ({
    id,
    state: states[id] ?? (id === 'nodes' && role !== 'owner' ? 'not_applicable' : 'todo'),
    detail: ''
  }))
});
const ids = (v: SetupView) => shownSteps(v).map((s) => s.id);

test('the permissions are a step only where the system asks them', () => {
  assert.deepEqual(ids(view(null)), ['catalog', 'permissions', 'rendering', 'phone']);
  assert.deepEqual(ids(view(null, { permissions: 'not_applicable' })), ['catalog', 'rendering', 'phone']);
});

test('the nodes are a step once a server is linked, whosever it is', () => {
  assert.ok(!ids(view(null)).includes('nodes'));
  assert.ok(ids(view('owner')).includes('nodes'));
  assert.ok(ids(view('member')).includes('nodes'));
});

test('what comes next, and what came before', () => {
  const linux = view(null, { permissions: 'not_applicable' });
  assert.equal(after(linux, 'catalog'), 'rendering');
  assert.equal(after(linux, 'rendering'), 'phone');
  assert.equal(after(view('owner'), 'rendering'), 'nodes');
  assert.equal(after(linux, 'phone'), 'summary');
  assert.equal(before(linux, 'rendering'), 'catalog');
  assert.equal(before(linux, 'catalog'), null);
  assert.equal(before(linux, 'summary'), 'phone');
});

test('a first start takes up where it was left, a second run at the beginning', () => {
  const left = view('owner', { catalog: 'done', permissions: 'skipped' });
  assert.equal(startAt(left, false), 'rendering');
  assert.equal(startAt(left, true), 'catalog');
  const all = view(null, { catalog: 'done', permissions: 'done', rendering: 'skipped', phone: 'skipped' });
  assert.equal(startAt(all, false), 'summary');
});

test('the summary says what was set, what was not and where to change it', () => {
  const lines = summaryLines(view('member', { catalog: 'done', permissions: 'skipped', rendering: 'done' }));
  assert.deepEqual(
    lines.map((l) => [l.title, l.word, l.where.href]),
    [
      ['Catalog', 'Done', '/settings#catalogs'],
      ['Permissions', 'Skipped', null],
      ['Rendering', 'Done', '/settings#server'],
      ['Render nodes', "The owner's", '/nodes'],
      ['Phone', 'Not yet', '/pairing']
    ]
  );
});

test('an address that only its own machine reaches is told apart', () => {
  assert.ok(onlyHere('https://127.0.0.1:8711'));
  assert.ok(onlyHere('http://localhost:8710'));
  assert.ok(!onlyHere('https://studio.example.net:8710'));
});

test('the summary says where the catalog is', () => {
  const chosen = view(null, { catalog: 'done' });
  chosen.steps[0].detail = '/disk/mine';
  assert.equal(summaryLines(chosen)[0].detail, 'Your catalog is at /disk/mine');
});
