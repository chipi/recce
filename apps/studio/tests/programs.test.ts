import { test } from 'node:test';
import assert from 'node:assert/strict';
import { computerWords, computesHere, makesModelsHere, downloading, hereFor, neededBy, progressWords, sendWaiting, standing, stateWords } from '../src/lib/programs.ts';
import { additions } from '../src/lib/additions.ts';
import { shownSteps } from '../src/lib/setup.ts';
import type { NeededProgram, NodesView, Program, SetupView, ThisComputer } from '../src/lib/api.ts';

const needed = [{ name: 'openmvs', title: 'OpenMVS' }] as NeededProgram[];
const program = (over: Partial<Program>) => ({ name: 'openmvs', installed: false, download: null, error: null, partial: 0, state: 'download', ...over }) as Program;
const here = (over: Partial<ThisComputer>): ThisComputer => ({ state: 'ready', reason: null, detail: null, server_id: 's1', ...over });

test('only a refusal for programs asks for a download', () => {
  assert.deepEqual(neededBy({ detail: { code: 'programs_needed', programs: needed } }), needed);
  assert.equal(neededBy({ detail: 'no node' }), null);
  assert.equal(neededBy(new Error('x')), null);
});

test('the pass goes on once every program is installed and nothing runs', () => {
  assert.equal(standing(needed, [program({ installed: true })]).done, true);
  assert.equal(standing(needed, [program({ installed: true, download: { phase: 'starting', done: 0, total: 0 } })]).done, false);
  assert.equal(standing(needed, []).done, false);
  assert.equal(standing(needed, [program({ error: { sentence: 'no', retry: true } })]).failed.length, 1);
});

test('progress is said in words', () => {
  assert.equal(progressWords({ phase: 'downloading', done: 12_000_000, total: 68_000_000 }), 'Downloading 12 MB of 68 MB');
  assert.equal(progressWords({ phase: 'checking', done: 0, total: 1 }), 'Checking');
  assert.equal(stateWords(program({ partial: 5_000_000 })), 'Not installed · 5 MB already here');
});

const view = (over: Partial<NodesView> = {}) =>
  ({
    servers: [{ id: 's1', default: true }],
    this_computer: here({}),
    programs: { 'mesh/openmvs': { program: 'openmvs', state: 'download', why: '' }, 'splat/brush': { program: 'brush', state: 'unsuitable', why: 'This computer cannot make splats.' } },
    ...over
  }) as unknown as NodesView;

test('what a download gives counts only for this computer’s own server', () => {
  assert.ok(hereFor(view(), null)['mesh/openmvs']);
  assert.deepEqual(hereFor(view({ this_computer: here({ server_id: 'other' }) }), null), {});
  assert.deepEqual(hereFor(view({ programs: undefined }), null), {});
});

test('a product a download gives is offered, and one this computer cannot make says why', () => {
  const [dense, splat] = additions(['mesh_textured'], [], {}, true, [], hereFor(view(), null));
  assert.equal(dense.reason, null);
  assert.match(dense.confirm, /after a download you are asked about/);
  assert.equal(splat.reason, 'This computer cannot make splats.');
});

test('a failed computer says why once, with a way to try again', () => {
  const said = computerWords(here({ state: 'failed', detail: 'This computer cannot make models: no port' }));
  assert.deepEqual(said, { tone: 'err', text: 'This computer cannot make models: no port', action: 'retry' });
  assert.equal(computerWords(here({ state: 'off', reason: 'other_server' }))?.action, 'enable');
  assert.equal(computerWords(here({ state: 'off', reason: 'not_requested' })), null);
});

test('where this computer computes, the setup asks for no server or node', () => {
  const setup = {
    role: 'owner',
    steps: ['catalog', 'permissions', 'rendering', 'nodes', 'phone'].map((id) => ({ id, state: 'todo' }))
  } as unknown as SetupView;
  assert.equal(computesHere(here({ state: 'starting' })), true);
  assert.equal(computesHere(here({ state: 'off', reason: 'other_server' })), false);
  assert.deepEqual(shownSteps(setup, true).map((s) => s.id), ['catalog', 'permissions', 'phone']);
  assert.equal(shownSteps(setup).length, 5);
});

test('the pass that waits is sent once, also when its sender is reached only through the holder', () => {
  let sent = 0;
  const holder: { ask: { again: () => unknown } | null } = { ask: { again: () => ++sent } };
  // What the dialog's own property is: a look through the holder at the moment it is read.
  const again = () => holder.ask!.again();
  assert.equal(sendWaiting(holder), 1);
  assert.equal(holder.ask, null);
  assert.throws(again);
  assert.equal(sendWaiting(holder), undefined);
  assert.equal(sent, 1);
});

test('cancel stops the downloads under way, by names taken before the ask is dropped', () => {
  const d = { phase: 'downloading' as const, done: 1, total: 2 };
  assert.deepEqual(downloading([{ name: 'openmvs', download: d }, { name: 'brush', download: null }]), ['openmvs']);
  assert.deepEqual(downloading([]), []);
});


test('where this computer cannot compute, the setup keeps the server and node steps', () => {
  assert.equal(makesModelsHere(here({ state: 'starting' })), true);
  assert.equal(makesModelsHere(here({ state: 'ready' })), true);
  assert.equal(makesModelsHere(here({ state: 'failed' })), false);
  assert.equal(makesModelsHere(here({ state: 'other_node' })), false);
  assert.equal(makesModelsHere(here({ state: 'off', reason: 'other_server' })), false);
  assert.equal(makesModelsHere(null), false);
});
