import { test } from 'node:test';
import assert from 'node:assert/strict';
import { evidenceLine, topFindings, watchFindings, weaknesses, type Finding, type Findings, type ReadyFindings } from '../src/lib/findings.ts';

const finding = (id: string, more: Partial<Finding> = {}): Finding => ({
  id,
  severity: 'weakens',
  title: id,
  because: '',
  instruction: null,
  evidence: [],
  photographs: [{ run_id: 'run-a', photo_id: '1.jpg' }],
  more: 0,
  weak: id,
  ...more
});
const ready: ReadyFindings = {
  reconstruction: 'rec-a',
  state: 'ready',
  measured: [finding('photographs-not-placed'), finding('blurred-photographs'), finding('one-height', { weak: null }), finding('fourth')],
  unchecked: [finding('dark-photographs')],
  possible: [finding('shutter-too-slow')],
  not_computed: [],
  rerun: null
};

test('the short list is the first three findings shown by default, never one not yet checked or a possible cause', () => {
  assert.deepEqual(topFindings(ready).map((f) => f.id), ['photographs-not-placed', 'blurred-photographs', 'one-height']);
  assert.deepEqual(topFindings({ ...ready, measured: [] }), []);
  assert.ok(!topFindings(ready, 99).some((f) => f.id === 'dark-photographs' || f.id === 'shutter-too-slow'));
});

test("a photograph's weaknesses are those of the findings that name it, measured first", () => {
  assert.deepEqual(
    weaknesses(ready, 'run-a', '1.jpg').map((w) => [w.id, w.measured, w.checked]),
    [['photographs-not-placed', true, true], ['blurred-photographs', true, true], ['fourth', true, true], ['dark-photographs', true, false], ['shutter-too-slow', false, false]]
  );
  assert.ok(!weaknesses(ready, 'run-a', '1.jpg', true).some((w) => w.id === 'photographs-not-placed'));
  assert.deepEqual(weaknesses(ready, 'run-b', '1.jpg'), []);
});

test('a line of evidence says when its number is an estimate', () => {
  assert.equal(evidenceLine({ what: 'photographs', value: 3, unit: 'of 24' }), 'photographs: 3 of 24');
  assert.equal(evidenceLine({ what: 'smear', value: 4, unit: 'px', estimate: true }), 'Estimate, smear: 4 px');
  assert.equal(evidenceLine({ what: 'views parallel', value: null, unit: '' }), 'views parallel: not stated');
});

test('the findings are asked for until they are ready, and not after an abort', async () => {
  const answers: Findings[] = [{ reconstruction: 'rec-a', state: 'computing', retry_after_s: 10 }, ready];
  const told: string[] = [];
  const waited: number[] = [];
  await watchFindings(async () => answers.shift()!, (f) => told.push(f.state), new AbortController().signal, async (ms) => void waited.push(ms));
  assert.deepEqual(told, ['computing', 'ready']);
  assert.deepEqual(waited, [10000]);

  const ctl = new AbortController();
  ctl.abort();
  await watchFindings(async () => assert.fail('asked'), () => assert.fail('told'), ctl.signal);
});
