import { test } from 'node:test';
import assert from 'node:assert/strict';
import { CLOSED, TOOLS, bench, canBack, canFinish, closesOn, instruction, nameFor, type Bench, type BenchEvent } from '../src/lib/bench.ts';
import type { Pick } from '../src/lib/measure.ts';

const at = (x: number, y = 0, z = 0): Pick => ({ point: [x, y, z], pixel: 0.001, detail: 0.01 });
const spot = (x: number, y = 0, z = 0) => ({ at: [x, y, z], pixel: 0.001, detail: 0.01 });

function run(events: BenchEvent[], from: Bench = CLOSED) {
  let state = from;
  const asked = [];
  for (const e of events) {
    const next = bench(state, e);
    state = next.state;
    if (next.asked) asked.push(next.asked);
  }
  return { state, asked };
}
const pick = (x: number, y = 0, z = 0): BenchEvent => ({ type: 'pick', pick: at(x, y, z) });
const choose = (tool: Bench['tool']): BenchEvent => ({ type: 'choose', tool: tool! });

test('the tools are six, each in two to five plain words', () => {
  assert.deepEqual(TOOLS.map((t) => t.label), ['How long', 'How high', 'How steep', 'How much surface', 'How much heap or hole', 'Cut through']);
});

test('the Measure button opens on How long; two clicks are a distance, as before', () => {
  const opened = run([{ type: 'toggle' }]);
  assert.equal(opened.state.open, true);
  assert.equal(opened.state.tool, 'long');
  assert.equal(instruction(opened.state), 'Click the first spot.');
  const one = run([pick(0)], opened.state);
  assert.equal(instruction(one.state), 'Now click the second spot.');
  const two = run([pick(2)], one.state);
  assert.deepEqual(two.asked, [{ kind: 'distance', a: at(0), b: at(2) }]);
  assert.deepEqual([two.state.tool, two.state.spots.length], ['long', 0]);
  assert.deepEqual(run([{ type: 'toggle' }], two.state).state, CLOSED);
});

test('a closed bench takes no click, and the same spot twice is no length', () => {
  assert.deepEqual(run([pick(0)]).state, CLOSED);
  const got = run([{ type: 'toggle' }, pick(1), pick(1)]);
  assert.equal(got.state.spots.length, 1);
  assert.deepEqual(got.asked, []);
});

test('a path goes on until it is said to be done; of two spots it is a distance', () => {
  const on = run([{ type: 'toggle' }, { type: 'path', on: true }, pick(0), pick(1)]);
  assert.deepEqual(on.asked, []);
  assert.equal(instruction(on.state), 'Click the next spot, or press Done.');
  assert.ok(canFinish(on.state));
  assert.equal(run([{ type: 'finish' }], on.state).asked[0].kind, 'distance');
  const three = run([pick(1, 1), { type: 'finish' }], on.state);
  assert.deepEqual(three.asked, [{ kind: 'path', shape: { spots: [spot(0), spot(1), spot(1, 1)] } }]);
});

test('How high: the floor, then the top', () => {
  const s = run([{ type: 'toggle' }, choose('high')]).state;
  assert.equal(instruction(s), 'Click the floor.');
  const floor = run([pick(0)], s).state;
  assert.equal(instruction(floor), 'Now click the top.');
  assert.deepEqual(run([pick(0, 0, 2)], floor).asked, [{ kind: 'height', shape: { point: spot(0, 0, 2), below: spot(0) } }]);
});

test('How steep: three spots on the slope', () => {
  const got = run([{ type: 'toggle' }, choose('steep'), pick(0), pick(1), pick(0, 1, 1)]);
  assert.deepEqual(got.asked, [{ kind: 'angle', shape: { plane: [spot(0), spot(1), spot(0, 1, 1)] } }]);
});

test('How much surface and How much heap or hole: round the edge, closed on the first spot', () => {
  for (const [tool, kind] of [['surface', 'area'], ['heap', 'volume']] as const) {
    let s = run([{ type: 'toggle' }, choose(tool), pick(0), pick(1)]).state;
    assert.equal(canFinish(s), false);
    // A click on the first spot with two corners closes nothing and adds nothing.
    assert.equal(run([{ type: 'pick', pick: at(0), closes: true }], s).state.spots.length, 2);
    s = run([pick(1, 1)], s).state;
    assert.ok(canFinish(s));
    const closed = run([{ type: 'pick', pick: at(0.001), closes: true }], s);
    assert.deepEqual(closed.asked, [{ kind, shape: { corners: [spot(0), spot(1), spot(1, 1)] } }]);
    assert.deepEqual(run([{ type: 'finish' }], s).asked, closed.asked);
  }
  const heap = run([{ type: 'toggle' }, choose('heap'), pick(0), pick(1), pick(1, 1)]).state;
  assert.equal(instruction(heap), 'Click round the edge of the heap or hole. Click the first spot again to finish.');
});

test('Cut through: one side, then the other', () => {
  const s = run([{ type: 'toggle' }, choose('cut')]).state;
  // The service cuts the whole model along the line, and the sentence says so.
  assert.equal(instruction(s), 'Click one spot on the line to cut along.');
  assert.equal(instruction(run([pick(0)], s).state), 'Click a second spot. The cut runs through both, right across the model.');
  assert.deepEqual(run([pick(0), pick(3)], s).asked, [{ kind: 'section', shape: { ends: [spot(0), spot(3)] } }]);
});

test('a new shape is named after its tool, with the next free number', () => {
  assert.equal(nameFor('volume', []), 'Heap or hole 1');
  assert.equal(nameFor('angle', ['Slope 1', 'Slope 3']), 'Slope 2');
  assert.deepEqual((['path', 'height', 'area', 'section'] as const).map((k) => nameFor(k, [])), ['Path 1', 'Height 1', 'Surface 1', 'Cut 1']);
});

test('looking at something measured shows its tool, and never drops spots being clicked', () => {
  const open = run([{ type: 'toggle' }]).state;
  assert.equal(run([{ type: 'look', kind: 'volume' }], open).state.tool, 'heap');
  assert.equal(run([{ type: 'look', kind: 'distance' }], open).state.tool, 'long');
  const midway = run([{ type: 'choose', tool: 'cut' }, pick(0)], open).state;
  assert.deepEqual(run([{ type: 'look', kind: 'angle' }], midway).state, midway);
  assert.deepEqual(run([{ type: 'look', kind: 'angle' }]).state, CLOSED);
});

test('floor spots are three, and the shape held is asked again with them', () => {
  const held = { kind: 'height' as const, shape: { point: spot(0, 0, 2), below: spot(0) } };
  const s = run([{ type: 'toggle' }, choose('high'), { type: 'floor', held }]).state;
  assert.equal(instruction(s), 'Click three spots of open floor, well apart.');
  const two = run([pick(5), pick(6)], s).state;
  assert.equal(instruction(two), 'Click one more spot of floor.');
  const got = run([pick(5, 1)], two);
  assert.deepEqual(got.asked, [{ kind: 'height', shape: { ...held.shape, floor: [spot(5), spot(6), spot(5, 1)] } }]);
  assert.equal(got.state.held, null);
});

test('Backspace takes the last spot back, Escape leaves the tool, then the bench', () => {
  const s = run([{ type: 'toggle' }, choose('heap'), pick(0), pick(1)]).state;
  assert.ok(canBack(s));
  assert.equal(run([{ type: 'back' }], s).state.spots.length, 1);
  const left = run([{ type: 'escape' }], s).state;
  assert.deepEqual([left.open, left.tool, left.spots.length], [true, null, 0]);
  assert.equal(instruction(left), 'Pick what you want to know.');
  assert.deepEqual(run([{ type: 'escape' }], left).state, CLOSED);
  assert.equal(canBack(left), false);
});

test('a click beside the model changes nothing and says so', () => {
  const s = run([{ type: 'toggle' }, pick(0)]).state;
  const missed = run([{ type: 'pick', pick: null }], s).state;
  assert.deepEqual(missed.spots, s.spots);
  assert.equal(instruction(missed), 'That click missed the model. Now click the second spot.');
  assert.equal(instruction(run([pick(2)], missed).state), 'Click the first spot.');
});

test('another model in the view drops the spots, which mean nothing on it', () => {
  const s = run([{ type: 'toggle' }, choose('cut'), pick(0), { type: 'model' }]).state;
  assert.deepEqual([s.tool, s.spots.length, s.open], ['cut', 0, true]);
});

test('a click lands on the first spot when it is near it on the screen, nearer for a mouse', () => {
  assert.ok(closesOn({ x: 10, y: 10 }, { x: 22, y: 10 }, false));
  assert.ok(!closesOn({ x: 10, y: 10 }, { x: 32, y: 10 }, false));
  assert.ok(closesOn({ x: 10, y: 10 }, { x: 32, y: 10 }, true));
  assert.ok(!closesOn(null, { x: 1, y: 1 }, false));
});

test('what lies over the model lets a tool\'s clicks through', async () => {
  // Seen on a real project: a surveyed point's label took the click and opened its photographs.
  const { readFileSync } = await import('node:fs');
  const source = readFileSync(new URL('../src/lib/live/SceneView.svelte', import.meta.url), 'utf8');
  assert.match(source, /measurer\.clicking && 'clicking'/);
  assert.match(source, /\.clicking :global\(:is\(\.marks, \.shapes\) :is\(button, a\)\) \{ pointer-events: none !important; \}/);
});
