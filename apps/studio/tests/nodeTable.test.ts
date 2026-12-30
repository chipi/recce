import { test } from 'node:test';
import assert from 'node:assert/strict';
import { attention, filterNodes, isBehind, NO_NODE_FILTER, nextSort, pipelineCells, sortNodes, squares, type Sort } from '../src/lib/nodeTable.ts';
import type { WarnedNode } from '../src/lib/usage.ts';
import type { Holds } from '../src/lib/care.ts';

const node = (name: string, over: Partial<WarnedNode> = {}): WarnedNode => ({
  id: name,
  name,
  paired_as: name,
  state: 'idle',
  last_seen_s: 1,
  stages: ['sfm/colmap'],
  backends: ['cpu'],
  memory_gb: 8,
  machine: {},
  task: null,
  ...over
});
const holds = (over: Partial<Holds> = {}): Holds => ({
  cache_bytes: 0,
  cache_cap_bytes: 1,
  cache_entries: 0,
  results: 0,
  results_bytes: 0,
  results_oldest_s: null,
  leftover_tasks: 0,
  disk_free_bytes: 500e9,
  running: false,
  limits: { keep_results_h: 24, cache_max_gb: 20, cache_max_days: 0 },
  age_s: 1,
  ...over
});
const names = (ns: { name: string }[]) => ns.map((n) => n.name);
const cell = (nodes: WarnedNode[], stage = 'sfm/colmap') => pipelineCells(nodes, []).find((c) => c.stage === stage)!;

test('a stage counts its free, busy and unavailable nodes', () => {
  const c = cell([node('a'), node('b'), node('c', { state: 'busy' }), node('d', { state: 'paused' }), node('e', { stages: [] })]);
  assert.deepEqual([c.free, c.busy, c.out, c.kind], [2, 1, 1, 'ok']);
  assert.equal(c.line, '2 free · 1 busy · 1 out');
  assert.deepEqual(c.runners, ['a', 'b', 'c']);
});

test('a stage with no free node says work waits only when work does, and one nobody can run is a gap', () => {
  assert.equal(cell([node('a', { state: 'busy' })]).line, '1 busy, none free');
  assert.equal(cell([node('a', { state: 'busy' })]).kind, 'busy');
  const waiting = [{ job_id: '1', stage: 'sfm/colmap', waiting_s: 1, need_gb: 1, can_run: [] }];
  const held = pipelineCells([node('a', { state: 'busy' })], waiting).find((c) => c.stage === 'sfm/colmap')!;
  assert.deepEqual([held.kind, held.line], ['full', '1 busy, none free: work waits']);
  assert.deepEqual([cell([node('a', { state: 'offline' })]).kind, cell([node('a', { state: 'offline' })]).line], ['gap', 'no node online']);
  assert.equal(cell([node('a', { behind: ['sfm/colmap'] })]).line, 'only nodes older than the server');
  assert.equal(cell([]).kind, 'gap');
});

test('the queue is counted under the stage it waits for', () => {
  const q = (job_id: string, stage: string) => ({ job_id, stage, waiting_s: 1, need_gb: 1, can_run: [] });
  const cells = pipelineCells([], [q('1', 'splat/brush'), q('2', 'splat/brush'), q('3', 'sfm/colmap')]);
  assert.deepEqual(cells.map((c) => c.waiting), [0, 0, 1, 0, 2, 0]);
});

test('a healthy fleet needs nothing', () => {
  assert.deepEqual(attention([node('a', { holds: holds(), failed: 4 }), node('b', { state: 'busy', machine: { build: 'x' } })], 'x', true), []);
});

test('each node that needs something is named once with every reason, the worst first', () => {
  const found = attention(
    [
      node('full', { holds: holds({ disk_free_bytes: 9e9, results: 2, leftover_tasks: 1 }) }),
      node('old', { behind: ['sfm/colmap'], machine: { build: 'a' }, role: null }),
      node('mini', { state: 'paused' }),
      node('gone', { state: 'offline', last_seen_s: 720 }),
      node('sick', { marked_down: { until: 1, why: 'x', words: 'marked down: stopped answering' } })
    ],
    'b',
    true
  );
  assert.deepEqual(found.map((a) => [a.name, a.tone]), [['gone', 'bad'], ['sick', 'bad'], ['full', 'warn'], ['mini', 'warn'], ['old', 'warn']]);
  assert.deepEqual(found[0].reasons, ['Offline: last seen 12 min ago']);
  assert.deepEqual(found[2].reasons, ['Disk nearly full: 9 GB free', '2 results waiting that could not be sent', '1 left-over task folder']);
  assert.deepEqual(found[4].reasons, [
    'Older than the server for: sfm/colmap',
    'Build a, this Studio ships b',
    'Paired before roles: run the install line again to renew its pairing'
  ]);
});

test('a member is not asked to renew a pairing', () => {
  assert.deepEqual(attention([node('a', { role: null })], null, false), []);
});

test('a node is behind by a stage or by its build; a checkout has no build to compare', () => {
  assert.equal(isBehind(node('a', { behind: ['sfm/colmap'] }), null), true);
  assert.equal(isBehind(node('a', { machine: { build: 'a' } }), 'b'), true);
  assert.equal(isBehind(node('a', { machine: { build: 'a' } }), 'a'), false);
  assert.equal(isBehind(node('a', { machine: { build: null } }), 'b'), false);
});

test('a column sorts both ways, ties go by name and the unknown stays last', () => {
  const list = [node('n10', { memory_gb: 8 }), node('n2', { memory_gb: 8 }), node('big', { memory_gb: 64 }), node('unknown', { memory_gb: null })];
  assert.deepEqual(names(sortNodes(list, { key: 'memory', dir: 'asc' })), ['n2', 'n10', 'big', 'unknown']);
  assert.deepEqual(names(sortNodes(list, { key: 'memory', dir: 'desc' })), ['big', 'n2', 'n10', 'unknown']);
  assert.deepEqual(names(list), ['n10', 'n2', 'big', 'unknown']);
});

test('state sorts working, idle, paused, offline; disk and doing by their values', () => {
  const list = [
    node('o', { state: 'offline' }),
    node('p', { state: 'paused', holds: holds({ disk_free_bytes: 1 }) }),
    node('i', { holds: holds({ disk_free_bytes: 3 }) }),
    node('w', { state: 'busy', task: { job_id: 'j', stage: 'sfm/colmap', created_at: 0, attempts: 1 } })
  ];
  assert.deepEqual(names(sortNodes(list, { key: 'state', dir: 'asc' })), ['w', 'i', 'p', 'o']);
  assert.deepEqual(names(sortNodes(list, { key: 'disk', dir: 'desc' })), ['i', 'p', 'o', 'w']);
  assert.deepEqual(names(sortNodes(list, { key: 'doing', dir: 'desc' })), ['w', 'i', 'o', 'p']);
});

test('clicking a header sorts ascending, and again reverses', () => {
  const first: Sort = nextSort({ key: 'state', dir: 'asc' }, 'name');
  assert.deepEqual(first, { key: 'name', dir: 'asc' });
  assert.deepEqual(nextSort(first, 'name'), { key: 'name', dir: 'desc' });
  assert.deepEqual(nextSort(nextSort(first, 'name'), 'name'), first);
});

test('the filters narrow by name or job, state, stage and need, together', () => {
  const list = [
    node('workstation', { state: 'busy', task: { job_id: 'job-30ik', stage: 'sfm/colmap', created_at: 0, attempts: 1 } }),
    node('laptop', { stages: ['splat/brush'] }),
    node('mini', { state: 'paused' })
  ];
  const by = (f: Partial<typeof NO_NODE_FILTER>) => names(filterNodes(list, { ...NO_NODE_FILTER, ...f }, new Set(['mini'])));
  assert.deepEqual(by({}), ['workstation', 'laptop', 'mini']);
  assert.deepEqual(by({ text: ' LAP ' }), ['laptop']);
  assert.deepEqual(by({ text: '30ik' }), ['workstation']);
  assert.deepEqual(by({ text: 'camera model' }), ['workstation']);
  assert.deepEqual(by({ state: 'paused' }), ['mini']);
  assert.deepEqual(by({ stage: 'splat/brush' }), ['laptop']);
  assert.deepEqual(by({ attention: true }), ['mini']);
  assert.deepEqual(by({ attention: true, stage: 'splat/brush' }), []);
});

test('the squares say which stages a node offers and which it runs', () => {
  const n = node('a', { stages: ['sfm/colmap', 'splat/brush'], behind: ['splat/brush'], task: { job_id: 'j', stage: 'sfm/colmap', created_at: 0, attempts: 1 } });
  assert.deepEqual(squares(n).map((s) => s.kind), ['none', 'none', 'running', 'none', 'behind', 'none']);
  assert.equal(squares(n)[2].title, 'Camera model: running now');
});

test('a resting node is live, takes no work and says so', () => {
  const resting = node('lap', { resting: 'on battery' });
  assert.deepEqual([cell([resting]).kind, cell([resting]).line], ['gap', 'every node is resting']);
  assert.equal(cell([resting, node('desk')]).line, '1 free · 1 out');
  assert.equal(attention([resting], null, false).length, 0);
});
