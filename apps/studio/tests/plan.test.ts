import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  arcPoints, arrow, canShow, declutter, drawing, flight, heldZ, isWeak, legend, openingDirection, planArcs, planAvailable, planMarks,
  planOn, planStands, roughFile, seenBy
} from '../src/lib/plan.ts';
import { uprightSize } from '../src/lib/planPicture.ts';
import type { NextPass, NextThing, V3 } from '../src/lib/nextPass.ts';

const ref = (photo: string) => ({ run_id: 'r', photo_id: photo });
const stand = (x: number) => ({ position: [x, -2, 1] as V3, toward: [x, 0, 1] as V3, suggested: true });
const thing = (n: number, x = n): NextThing => ({
  id: `t${n}`, number: n, state: 'new', do: `Do ${n}.`, why: 'Why.', where: '',
  seen_by: [ref('a'), ref('b')],
  places: [{ place: { centre: [x, 0, 1], radius: 0.5 }, stand: [stand(x)] }]
});
const side: NextThing = {
  id: 'side', kind: 'side', number: 2, state: 'new', do: 'Go round.', why: 'Why.', where: '',
  arc: { centre: [0, 0, 1], radius: 2, from_deg: 270, to_deg: 450, mid: 360 },
  stand: [{ position: [2, 0, 1.5], toward: [0, 0, 1], suggested: true }],
  between: [{ ...ref('a'), number: 7 }, { ...ref('b'), number: 1 }],
  places: [{ place: null, stand: [{ position: [2, 0, 1.5], toward: [0, 0, 1], suggested: true }] }]
};
const block = (things: NextThing[], more: Partial<NextPass> = {}): NextPass => ({
  state: 'ready', title: 'Before the next pass', change: null, added: null, headline: null, things, top: 3, note: null, cannot_tell: [], ...more
});
const cameras = new Map<string, V3>([['r/a', [-1, -4, 1]], ['r/b', [1, -4, 1]]]);
const close = (got: number[], wanted: number[]) => got.forEach((v, i) => assert.ok(Math.abs(v - wanted[i]) < 1e-6, `${got} is not ${wanted}`));
const distance = (a: V3, b: V3) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

test('with more than three tasks only the first three are marked until all are shown', () => {
  const many = block([1, 2, 3, 4, 5].map((n) => thing(n)));
  assert.deepEqual(planMarks(many, false).map((m) => m.number), [1, 2, 3]);
  assert.deepEqual(planMarks(many, true).map((m) => m.number), [1, 2, 3, 4, 5]);
  assert.equal(planStands(many, 't2').length, 1);
});

test('a task has one mark at each of its places, under its own number, and none without a place', () => {
  const two = { ...thing(1), places: [{ place: { centre: [0, 0, 0] as V3, radius: 1 } }, { place: null }, { place: { centre: [2, 0, 0] as V3, radius: 1 } }] };
  const whole = { ...thing(2), places: [] };
  assert.deepEqual(planMarks(block([two, whole]), false).map((m) => [m.key, m.number]), [['t1#0', 1], ['t1#2', 1]]);
});

test('what was fixed is marked as fixed beside what is still to do', () => {
  const said = block([thing(2)], { fixed: [{ id: 'gone', number: 1, do: 'Did.', places: [{ place: { centre: [9, 0, 0], radius: 1 } }] }, { id: 'whole', number: 3, do: 'Tilted.' }] });
  assert.deepEqual(planMarks(said, false).map((m) => [m.number, m.state]), [[2, 'new'], [1, 'fixed']]);
});

test('stand spots are only those the answer gives', () => {
  assert.deepEqual(planStands(block([{ ...thing(1), places: [{ place: { centre: [0, 0, 0], radius: 1 } }] }]), 't1'), []);
});

test('the arc of a side runs counter-clockwise from its first edge to its other, past the full turn', () => {
  const points = arcPoints(side.arc!, 0);
  close(points[0], [0, -2, 0]);
  close(points[points.length - 1], [0, 2, 0]);
  close(points[(points.length - 1) / 2], [2, 0, 0]);
  assert.ok(points.every((p) => p[0] > -1e-6), 'the open side is the one with x above zero');
});

test('a side drawn from its one stand list once, not again from its empty place', () => {
  assert.equal(planStands(block([side]), side.id).length, 1);
  assert.equal(planMarks(block([side]), false).length, 1);
});

test('a side lies at one height: its arc, its mark at the middle and its spots', () => {
  const said = block([thing(1), side]);
  const mark = planMarks(said, false, -0.5).find((m) => m.id === 'side')!;
  close(mark.at, [2, 0, -0.5]);
  assert.equal(mark.radius, null);
  assert.equal(planStands(said, side.id, -0.5).at(-1)!.position[2], -0.5);
  assert.ok(planArcs(said, false, -0.5)[0].points.every((p) => p[2] === -0.5));
  assert.equal(planMarks(said, false).find((m) => m.id === 'side')!.at[2], 1, 'at its centre where no camera says how it was held');
});

test('a side is drawn where the camera was held, not on the floor under the subject', () => {
  const held = new Map<string, V3>([['r/a', [0, -2, 1.4]], ['r/b', [1, -2, 1.6]], ['r/c', [2, -2, 9]]]);
  assert.equal(heldZ(held.values()), 1.6);
  assert.equal(heldZ([]), null);
  const said = drawing(block([side]), { all: false, lifted: null, chosen: null }, held);
  assert.ok([said.marks[0].at, said.stands[0].position, ...said.arcs[0].points].every((p) => p[2] === 1.6));
});

test('a task shows the photographs that see it; a side the two at its edges', () => {
  assert.deepEqual(seenBy(side), side.between);
  assert.equal(seenBy(thing(1)).length, 2);
  assert.deepEqual(seenBy({ ...thing(1), seen_by: [], picture: ref('c') }), [ref('c')]);
  assert.equal(canShow({ ...thing(1), seen_by: [], places: [] }), false);
  assert.equal(canShow(side), true);
});

test('the view flies to a place from the side of the photographs that see it, and above it', () => {
  const to = flight(thing(1, 0), cameras, true, [1, 0, 0])!;
  assert.deepEqual(to.target, [0, 0, 1]);
  assert.ok(to.position[1] < 0, 'from where the photographs were taken');
  assert.ok(to.position[2] > to.target[2], 'and above, although they were taken level');
  assert.ok(distance(to.position, to.target) >= 4 * 0.5);
});

test('photographs from all round a place name no side: one of them does', () => {
  const round = new Map<string, V3>([['r/a', [0, 4, 1]], ['r/b', [0, -4, 1]]]);
  assert.ok(flight(thing(1, 0), round, true, [1, 0, 0])!.position[1] > 0);
});

test('the view flies beyond a side, looking back at the subject', () => {
  const to = flight(side, cameras, true, [0, -1, 0])!;
  assert.ok(to.target[0] > 0 && to.target[0] < 2 && to.target[2] === 1, 'between the subject and the arc');
  assert.ok(to.position[0] > 2 && to.position[2] > 1);
});

test('a task without a place flies to where its photographs stood, and one without either does not move the view', () => {
  const lost = { ...thing(1), places: [] };
  close(flight(lost, cameras, true, [0, -1, 0])!.target, [0, -4, 1]);
  assert.equal(flight({ ...lost, seen_by: [] }, cameras, true, [0, -1, 0]), null);
});

test('the plan is on unasked only after a pass of cameras only that has tasks', () => {
  const said = block([thing(1)]);
  assert.equal(planOn(null, true, said), true);
  assert.equal(planOn(null, false, said), false);
  assert.equal(planOn(null, true, block([], { rough: { url: '', few_views: 4, narrow_deg: 10 } })), false);
  assert.equal(planOn(true, false, said), true);
  assert.equal(planOn(false, true, said), false);
  assert.equal(planOn(true, false, block([])), false, 'nothing to draw');
  assert.equal(planOn(true, false, null), false);
  assert.equal(planAvailable(block([], { rough: { url: '', few_views: 4, narrow_deg: 10 } })), true);
});

test('one task is drawn in full: the one pointed at, else the chosen, else the first', () => {
  const two = block([thing(1), thing(2)]);
  const of = (lifted: string | null, chosen: string | null) => drawing(two, { all: false, lifted, chosen }, cameras);
  assert.equal(of(null, null).focus, 't1');
  assert.equal(of(null, 't2').focus, 't2');
  assert.equal(of('t1', 't2').focus, 't1');
  assert.equal(of(null, 'gone').focus, 't1');
  assert.equal(of(null, 't2').marks.length, 2);
  assert.deepEqual(of(null, 't2').stands, planStands(two, 't2'));
});

test('a part is weak that few photographs see, or only from one direction', () => {
  const rule = { few_views: 4, narrow_deg: 10 };
  assert.equal(isWeak(4, 40, rule), true);
  assert.equal(isWeak(9, 10, rule), true);
  assert.equal(isWeak(5, 11, rule), false);
});

test('marks that would cover one another are moved apart, the first staying where it is', () => {
  const at = [{ x: 100, y: 100 }, { x: 100, y: 100 }, { x: 105, y: 102 }, { x: 300, y: 300 }];
  const placed = declutter(at, 30);
  assert.deepEqual(placed[0], at[0]);
  assert.deepEqual(placed[3], at[3]);
  for (let i = 0; i < placed.length; i++)
    for (let j = i + 1; j < placed.length; j++) assert.ok(Math.hypot(placed[i].x - placed[j].x, placed[i].y - placed[j].y) >= 29.9);
});

test('the legend calls the amber measured and the green suggested, and names only what is drawn', () => {
  const said = drawing(block([thing(1)]), { all: false, lifted: null, chosen: 't1' }, cameras);
  assert.equal(said.seen.length, 2);
  assert.deepEqual(said.seen[0], [-1, -4, 1]);
  const lines = legend(said, true).map((l) => l.text);
  assert.ok(lines.some((l) => l.startsWith('Measured')) && lines.some((l) => l.startsWith('Suggested')));
  const bare = drawing(block([{ ...thing(1), places: [{ place: { centre: [0, 0, 0], radius: 1 } }] }]), { all: false, lifted: null, chosen: null }, new Map());
  assert.deepEqual(legend(bare, false).map((l) => l.id), ['weak']);
});

test('the plan opens from well above the photographs, and from their side with no up', () => {
  const [x, y, z] = openingDirection([...cameras.values()], [0, 0, 1], true);
  assert.ok(y < 0 && z > 0.8 && Math.abs(x) < 1e-6);
  close(openingDirection([[0, -4, 1]], [0, 0, 1], false), [0, -1, 0]);
});

test('an arrow goes from the spot towards what to photograph', () => {
  const [[from, tip]] = arrow(stand(0), 0.5);
  assert.deepEqual(from, [0, -2, 1]);
  close(tip, [0, -1, 1]);
});

test('the rough surface is asked from the files route', () => {
  assert.equal(roughFile('/api/v1/projects/p/files/recce/reconstructions/full-a/products/rough.ply'), 'recce/reconstructions/full-a/products/rough.ply');
});

test('a sideways photograph is stood upright', () => {
  assert.deepEqual(uprightSize(400, 300, 90), { width: 300, height: 400 });
  assert.deepEqual(uprightSize(400, 300, 180), { width: 400, height: 300 });
});
