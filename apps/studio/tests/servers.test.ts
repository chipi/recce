import { test } from 'node:test';
import assert from 'node:assert/strict';
import type { Login, NodesView, RenderNode, ServerNodes } from '../src/lib/api.ts';
import { actionsFor, chosenServer, connectionWords, deletedWords, groups, nodesOf, ownerStudios, parseInvitation, tasksWords, unusedWords, freedWords, scoresRefused } from '../src/lib/servers.ts';
import { targetsOf, waitReason } from '../src/lib/workflows.ts';

const node = (name: string, state: RenderNode['state'] = 'idle', stages = ['mesh/tsdf']): RenderNode => ({
  id: name,
  name,
  paired_as: name,
  state,
  last_seen_s: 1,
  stages,
  backends: ['cpu'],
  memory_gb: 8,
  machine: {},
  task: null
});
const group = (id: string, over: Partial<ServerNodes> = {}): ServerNodes => ({
  id,
  label: id,
  role: 'owner',
  default: false,
  reachable: true,
  error: null,
  nodes: [],
  queue: [],
  offered_stages: [],
  ...over
});
const view: NodesView = {
  servers: [group('friend', { role: 'member', nodes: [node('theirs', 'offline')] }), group('mine', { default: true, nodes: [node('x3')] })]
};

test('an invitation is read from its end, whatever colons its address has', () => {
  const pin = 'sha256/abc+/def=';
  assert.deepEqual(parseInvitation(` recce-invite:v1:https://box.net:8711:c0d_e-:${pin}\n`), { address: 'https://box.net:8711', code: 'c0d_e-', pin });
  assert.deepEqual(parseInvitation(`recce-invite:v1:https://[fd7a::1]:8711:code:${pin}`), { address: 'https://[fd7a::1]:8711', code: 'code', pin });
  // A mail may wrap a long line.
  assert.equal(typeof parseInvitation(`recce-invite:v1:https://box.net:8711:co\nde:${pin}`), 'object');
});

test('what is not an invitation says why', () => {
  for (const line of ['', 'https://box:8711', 'recce-invite:v2:https://b:1:c:sha256/x', 'recce-invite:v1:https://b', 'recce-invite:v1:http://b:1:c:sha256/x']) {
    assert.equal(typeof parseInvitation(line), 'string', line);
  }
  assert.match(parseInvitation('recce-invite:v1:https://b:1:code:none') as string, /no certificate pin/);
  assert.match(parseInvitation('recce-invite:v1:https://b:1:code:') as string, /no certificate pin/);
});

test('the render nodes are grouped by server, the default first', () => {
  assert.deepEqual(groups(view).map((g) => g.id), ['mine', 'friend']);
  assert.deepEqual(view.servers.map((g) => g.id), ['friend', 'mine']);
});

test('an owner steers, pairs and invites; a member leaves and allows', () => {
  assert.deepEqual(actionsFor('owner'), { steer: true, pair: true, invite: true, members: true, leave: false, allowOwner: false });
  assert.deepEqual(actionsFor('member'), { steer: false, pair: false, invite: false, members: false, leave: true, allowOwner: true });
});

test('a node whose counts are not told says nothing of them', () => {
  assert.equal(tasksWords(node('a')), null);
  assert.equal(tasksWords({ ...node('a'), done: 3, failed: 0 }), '3 done');
  assert.equal(tasksWords({ ...node('a'), done: 3, failed: 1 }), '3 done, 1 failed');
});

test('a workflow runs on the server it names, else the default, and says when it is gone', () => {
  assert.equal(chosenServer(view.servers, 'friend').server?.id, 'friend');
  assert.deepEqual(chosenServer(view.servers, null), { server: view.servers[1], gone: false });
  assert.deepEqual(chosenServer(view.servers, 'nope'), { server: view.servers[1], gone: true });
  assert.deepEqual(chosenServer([], 'nope'), { server: null, gone: false });
});

test('the targets and the wait come from the chosen server’s nodes', () => {
  const mine = nodesOf(view, null)!;
  const theirs = nodesOf(view, 'friend')!;
  assert.deepEqual(targetsOf('mesh/tsdf', null, mine).map((t) => t.name), ['x3']);
  assert.deepEqual(targetsOf('mesh/tsdf', null, theirs).map((t) => [t.name, t.state]), [['theirs', 'offline']]);
  assert.equal(waitReason('mesh/tsdf', null, mine), null);
  assert.match(waitReason('mesh/tsdf', null, theirs)!, /offline or paused/);
  assert.equal(targetsOf('mesh/tsdf', ['x3'], theirs)[0].state, null);
  assert.equal(nodesOf({ servers: [group('down', { default: true, reachable: false })] }, null), null);
  assert.equal(nodesOf(null, null), null);
});

test('the connection and what a removal deleted, in words', () => {
  assert.equal(connectionWords({ encrypted: true, pin: 'sha256/x' }), 'encrypted · pin sha256/x');
  assert.equal(connectionWords({ encrypted: false, pin: '' }), 'not encrypted by Recce');
  assert.equal(deletedWords({ jobs: 1, shares: 0, blobs: 2, bytes: 1500 }), '1 job, 0 shares and 2 stored files (1.5 kB)');
});

const login = (over: Partial<Login> = {}): Login => ({
  login_id: 'a',
  client_name: 'desk',
  role: 'studio',
  member_id: 'owner',
  created_at: '2026-10-01T00:00:00Z',
  last_used: null,
  current: false,
  ...over
});

test('a login unused for over a month says so, from its last use or else its making', () => {
  const now = Date.parse('2026-12-25T00:00:00Z');
  assert.equal(unusedWords(login({ last_used: '2026-11-10T00:00:00Z' }), now), 'not used for 45 days');
  assert.equal(unusedWords(login({ last_used: '2026-11-25T00:00:00Z' }), now), null);
  assert.equal(unusedWords(login(), now), 'not used for 85 days');
  assert.equal(unusedWords(login({ created_at: null }), now), null);
  assert.equal(unusedWords(login({ current: true }), now), null);
});

test("only the owner's Studio logins are listed with the owner's login", () => {
  const all = [login(), login({ login_id: 'n', role: 'node', member_id: null }), login({ login_id: 'old', role: 'node' })];
  assert.deepEqual(ownerStudios(all).map((l) => l.login_id), ['a']);
});

test('what deleting a job from the server freed, in one line', () => {
  assert.equal(freedWords(0), 'Deleted from the server. Nothing else of it was held there.');
  assert.equal(freedWords(1_250_000_000), 'Deleted from the server: 1.3 GB freed.');
  assert.equal(freedWords(4_200_000), 'Deleted from the server: 4 MB freed.');
  assert.equal(freedWords(900), 'Deleted from the server: 1 MB freed.');
});

test('the node-scoring switch says why it did not go on, and nothing otherwise', () => {
  assert.match(scoresRefused(true, false), /--no-scores/);
  assert.equal(scoresRefused(true, true), '');
  assert.equal(scoresRefused(false, false), '');
});
