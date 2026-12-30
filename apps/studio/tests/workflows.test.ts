import { test } from 'node:test';
import assert from 'node:assert/strict';
import { numberField, saysAttempt, changed, defaultWorkflowId, draftOf, olderRuns, stepsOn, targetsOf, toggleNode, waitReason, nodeWords, choiceOptions, choiceWords, shownSettings, offers, usedWords, skipNote, SETTING_WHY, camerasOnly, chosenLine } from '../src/lib/workflows.ts';
import type { Catalogue, CatalogueStep, RenderNode, WorkflowSummary } from '../src/lib/api.ts';

const step = (id: string, over: Partial<CatalogueStep> = {}): CatalogueStep => ({
  id, phase: 'geometry', name: id, sub: '', kind: 'optional', runs_on: 'node', stage: `s/${id}`, built: true, settings: [], ...over
});
const catalogue: Catalogue = {
  phases: [{ id: 'geometry', name: 'Geometry' }],
  steps: [
    step('sfm', { kind: 'always', settings: [{ key: 'pairs', label: 'Pairs', type: 'choice', choices: ['auto', 'all'], default: 'auto' }] }),
    step('dense')
  ]
};
const node = (name: string, state: RenderNode['state'], stages = ['s/dense']) => ({ id: name, name, state, stages }) as RenderNode;

test('a draft has every step, always ones on, settings at their defaults', () => {
  const d = draftOf(catalogue, {});
  assert.deepEqual(d.sfm, { on: true, settings: { pairs: 'auto' }, nodes: null });
  assert.equal(d.dense.on, false);
  assert.equal(stepsOn(catalogue, d), 1);
});

test('a draft differs by a switch, a setting or the nodes, not by their order or by stated defaults', () => {
  const saved = { dense: { on: true, settings: {}, nodes: ['a', 'b'] } };
  const d = draftOf(catalogue, saved);
  assert.equal(changed(catalogue, saved, d), false);
  d.dense.nodes = ['b', 'a'];
  assert.equal(changed(catalogue, saved, d), false);
  d.sfm.settings.pairs = 'all';
  assert.equal(changed(catalogue, saved, d), true);
  assert.equal(changed(catalogue, saved, { ...draftOf(catalogue, saved), dense: { on: false, settings: {}, nodes: ['a', 'b'] } }), true);
  assert.equal(changed(catalogue, saved, { ...draftOf(catalogue, saved), dense: { on: true, settings: {}, nodes: null } }), true);
});

test('unticking the last named node goes back to any node', () => {
  assert.deepEqual(toggleNode(null, 'a'), ['a']);
  assert.deepEqual(toggleNode(['a'], 'b'), ['a', 'b']);
  assert.equal(toggleNode(['a'], 'a'), null);
});

test('a step waits when no node offers its stage, or none it may go to is up', () => {
  assert.match(waitReason('s/dense', null, []) ?? '', /offers s\/dense/);
  assert.match(waitReason('s/dense', null, [node('a', 'offline'), node('b', 'paused')]) ?? '', /offline or paused/);
  assert.equal(waitReason('s/dense', null, [node('a', 'busy')]), null);
  assert.match(waitReason('s/dense', ['a'], [node('a', 'offline'), node('b', 'idle')]) ?? '', /chosen nodes/);
  assert.match(waitReason('s/dense', ['gone'], [node('b', 'idle')]) ?? '', /would wait/);
  assert.equal(waitReason('s/dense', ['b'], [node('a', 'offline'), node('b', 'idle')]), null);
});

test('a resting node is said to be resting, not offline', () => {
  const lap = { ...node('lap', 'idle'), resting: 'on battery' };
  assert.equal(nodeWords(lap), 'Resting: on battery');
  assert.equal(nodeWords(node('a', 'offline')), 'Offline');
  assert.equal(waitReason('s/dense', null, [lap, node('b', 'offline')]), 'lap is resting (on battery): this step would wait.');
  assert.equal(waitReason('s/dense', ['lap'], [lap, node('b', 'idle')]), 'lap is resting (on battery): this step would wait.');
  assert.equal(waitReason('s/dense', null, [lap, node('b', 'busy')]), null);
  // A resting node is waited for: nothing is left out of the pass for it.
  const splat = { splat: { on: true, settings: {}, nodes: null } };
  assert.equal(skipNote('splat', 's/splat', splat, [{ ...node('lap', 'idle'), stages: ['s/splat'], resting: 'on battery' }]), null);
});

test('a named node this Studio does not know is still listed', () => {
  assert.deepEqual(targetsOf('s/dense', ['gone'], []), [{ name: 'gone', state: null, offers: false }]);
});

test('the default is iphone among the system workflows, else the first of them', () => {
  const w = (id: string, system: boolean) => ({ id, system }) as WorkflowSummary;
  assert.equal(defaultWorkflowId([w('mine', false), w('dslr', true), w('iphone', true)]), 'iphone');
  assert.equal(defaultWorkflowId([w('mine', false), w('dslr', true)]), 'dslr');
  assert.equal(defaultWorkflowId([]), '');
});

test('an import says which workflow its photographs chose, and why', () => {
  assert.equal(
    chosenLine({ id: 'dslr', name: 'DSLR RAW', why: 'they are all RAW files' }),
    'Workflow: DSLR RAW, chosen because they are all RAW files.'
  );
});

test('only versions behind the latest that projects run are older runs', () => {
  const p = [{ id: 'x', name: 'X' }];
  assert.deepEqual(olderRuns({ '1': p, '2': [], '3': p }, 3), [{ version: 1, projects: p }]);
});

test('a choice that defaults to nothing keeps nothing on offer', () => {
  const look = { key: 'look', label: 'Look', type: 'choice' as const, choices: ['neutral', 'bright'], default: null };
  assert.deepEqual(choiceOptions(look, ''), ['', 'neutral', 'bright']);
  assert.deepEqual(choiceOptions(look, 'bright'), ['', 'neutral', 'bright']);
  assert.deepEqual(choiceOptions(look, 'gone'), ['gone', '', 'neutral', 'bright']);
  assert.deepEqual(choiceOptions({ ...look, default: 'neutral' }, 'neutral'), ['neutral', 'bright']);
});

test('the used-by words count other catalogs apart', () => {
  const used = { '2': [{ id: 'a', name: 'A' }] };
  assert.equal(usedWords(used), 'used by 1 project');
  assert.equal(usedWords({}, 3), 'used by 0 projects +3 in other catalogs');
  assert.equal(usedWords({ '1': [...used['2'], { id: 'b', name: 'B' }] }, 0), 'used by 2 projects');
});

test('a node behind the server for a stage does not offer it', () => {
  const old = { ...node('x3', 'idle', ['s/dense', 's/splat']), behind: ['s/dense'] };
  assert.ok(!offers(old, 's/dense') && offers(old, 's/splat'));
  assert.deepEqual(targetsOf('s/dense', null, [old]), []);
  assert.deepEqual(targetsOf('s/dense', ['x3'], [old]), [{ name: 'x3', state: 'idle', offers: false }]);
  assert.match(waitReason('s/dense', null, [old])!, /older than the server/);
  assert.equal(waitReason('s/dense', null, [old, node('new', 'idle')]), null);
  assert.match(waitReason('s/dense', ['x3'], [old, node('new', 'idle')])!, /None of the chosen/);
});

test('a number setting shows its range and the unit of its label', () => {
  const f = { key: 'splat_resolution', label: 'Training size, pixels', type: 'number' as const, default: 1920 };
  assert.deepEqual(numberField({ ...f, min: 640, max: 4096 }), { label: 'Training size', min: 640, max: 4096, hint: '640 to 4096 pixels' });
  assert.equal(numberField(f).hint, 'pixels');
});

test('a reason that counts the attempts is not counted again', () => {
  assert.equal(saysAttempt('attempt 3; before: x3 stopped answering, twice'), true);
  assert.equal(saysAttempt('no node offers it'), false);
});

test('a step a pass goes without says so: a splat, and a dense mesh only beside a fused one', () => {
  const draft = (fused: boolean) => ({ fused: { on: fused, settings: {}, nodes: null }, dense: { on: true, settings: {}, nodes: null }, splat: { on: true, settings: {}, nodes: null } });
  const said = 'No node can run this now: it is skipped';
  assert.equal(skipNote('splat', 's/dense', draft(false), []), said);
  assert.equal(skipNote('dense', 's/dense', draft(true), [node('a', 'offline')]), said);
  assert.equal(skipNote('dense', 's/dense', draft(false), []), null);
  assert.equal(skipNote('splat', 's/dense', draft(true), [node('a', 'busy')]), null);
  assert.equal(skipNote('fused', 's/dense', draft(true), []), null);
});

test('the housing port and the lens show only where the workflow says something of them', () => {
  const port = { key: 'port', label: 'Housing port', type: 'choice' as const, choices: ['flat', 'dome', 'unknown'], default: null };
  const lens = { key: 'lens', label: 'Lens', type: 'choice' as const, choices: ['auto', 'normal', 'fisheye'], default: null };
  const pairs = { key: 'pairs', label: 'Pairs', type: 'choice' as const, choices: ['auto'], default: 'auto' };
  const keys = (values: Record<string, unknown>) => shownSettings([pairs, port, lens], values).map((f) => f.key);
  assert.deepEqual(keys({ port: null, lens: null }), ['pairs']);
  assert.deepEqual(keys({ port: 'unknown', lens: null }), ['pairs', 'port']);
  assert.deepEqual(keys({ port: null, lens: 'auto' }), ['pairs', 'lens']);
  assert.deepEqual(['flat', 'dome', 'unknown'].map((v) => choiceWords('port', v)), ['Flat', 'Dome', 'Not sure']);
  assert.equal(choiceWords('pairs', 'auto'), 'auto');
});

test('the working size is always shown, its nothing worded as the default', () => {
  const size = { key: 'working_size', label: 'Working size', type: 'choice' as const, choices: ['1600', 'full'], default: null };
  assert.deepEqual(shownSettings([size], { working_size: null }), [size]);
  assert.deepEqual(choiceOptions(size, '').map((v) => choiceWords('working_size', v)), ['Default', '1,600 px', 'Full size']);
  assert.match(SETTING_WHY.working_size, /more detail .* more time and memory/);
});

test('crop to the subject is off or on, and says what it is for', () => {
  const crop = { key: 'crop_to_subject', label: 'Crop to the subject', type: 'choice' as const, choices: ['off', 'on'], default: 'off' };
  assert.deepEqual(choiceOptions(crop, 'off').map((v) => choiceWords(crop.key, v)), ['Off', 'On']);
  assert.deepEqual(shownSettings([crop], { crop_to_subject: 'off' }), [crop]);
  assert.match(SETTING_WHY.crop_to_subject, /object.*place/);
});

test('a photographs workflow with every product off makes the cameras alone', () => {
  const on = (...ids: string[]) => Object.fromEntries(ids.map((id) => [id, { on: true, settings: {}, nodes: null }]));
  assert.equal(camerasOnly(on('sfm', 'sheet', 'texture')), true);
  for (const product of ['fused', 'dense', 'splat']) assert.equal(camerasOnly(on('sfm', product)), false);
  // With a phone's depth a pass cannot be of cameras alone.
  assert.equal(camerasOnly(on('sfm', 'phone')), false);
  assert.equal(camerasOnly({}), false);
});
