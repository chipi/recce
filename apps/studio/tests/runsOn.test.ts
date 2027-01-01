import { test } from 'node:test';
import assert from 'node:assert/strict';
import { AUTOMATIC, choiceToSend, notes, rememberedLine, optionLabel, waitsForNode, whatOnly, type RunsOn } from '../src/lib/runsOn.ts';
import type { JobStage } from '../src/lib/api.ts';

const found: RunsOn = {
  options: [
    { key: 'a', name: 'x3', state: 'free', says: null },
    { key: 'b', name: 'mbp', state: 'on battery', says: 'The splat is made on x3: mbp cannot make it.' }
  ],
  chosen: 'b',
  said: null
};

test('each computer says how it is', () => {
  assert.deepEqual(found.options.map(optionLabel), ['x3 · free', 'mbp · on battery']);
});

test('what the chosen computer cannot make is said, and what is gone', () => {
  assert.deepEqual(notes(found, 'b'), ['The splat is made on x3: mbp cannot make it.']);
  assert.deepEqual(notes(found, AUTOMATIC), []);
  assert.deepEqual(notes({ options: [], chosen: AUTOMATIC, said: 'dgx is no longer there.' }, AUTOMATIC), ['dgx is no longer there.']);
});

test('with one computer nothing is sent, else the choice, Automatic included', () => {
  assert.equal(choiceToSend({ options: [], chosen: AUTOMATIC, said: null }, AUTOMATIC), undefined);
  assert.equal(choiceToSend(null, AUTOMATIC), undefined);
  assert.equal(choiceToSend(found, AUTOMATIC), AUTOMATIC);
  assert.equal(choiceToSend(found, 'a'), 'a');
});

test('a remembered computer is named beside Start, nothing on Automatic', () => {
  assert.equal(rememberedLine(found), 'Runs on mbp');
  assert.equal(rememberedLine({ ...found, chosen: AUTOMATIC }), null);
  assert.equal(rememberedLine(null), null);
});

test('beside the control the sentence does not name computers again', () => {
  assert.equal(whatOnly("Train a splat from this pass's cameras · runs on x3 or mbp"), "Train a splat from this pass's cameras");
  assert.equal(whatOnly('Build the point cloud'), 'Build the point cloud');
});

test('a job is offered Automatic only while a stage waits for its computer', () => {
  const stage = (more: Partial<JobStage>) => ({ stage: 'splat/brush', state: 'waiting for a node', attempts: 0, ...more }) as JobStage;
  assert.equal(waitsForNode([stage({})]), null);
  assert.equal(waitsForNode([stage({ waits_for_node: 'mbp' })]), 'mbp');
});
