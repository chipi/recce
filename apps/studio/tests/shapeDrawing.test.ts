import { test } from 'node:test';
import assert from 'node:assert/strict';
import { CLOSED, bench, type Bench, type BenchEvent } from '../src/lib/bench.ts';
import { arcOf, baseOf, drawingOf, flatCut, holeLines, inFrame, niceStep, tintCells, previewOf, spread, type Item } from '../src/lib/shapeDrawing.ts';
import type { Figure, ShapeRow } from '../src/lib/shapeCard.ts';
import type { Pick } from '../src/lib/measure.ts';

const up = [0, 0, 1] as [number, number, number];
const s = (x: number, y = 0, z = 0) => ({ at: [x, y, z] });
const figure = (name: string, value: number, unit: string): Figure => ({ figure: name, title: name, value, unit, plus_minus: null, range: null });
const row = (kind: ShapeRow['kind'], shape: object, figures: Figure[], state = 'done'): ShapeRow => ({
  id: 'x', reconstruction: 'r', kind, name: 'n', visible: true, current: true, state: state as ShapeRow['state'], reason: null,
  figures, notes: [], covers: null, size_from: '', shape: shape as ShapeRow['shape']
});
const of = <T extends Item['type']>(items: Item[], type: T) => items.filter((i): i is Extract<Item, { type: T }> => i.type === type);
const near = (a: number[], b: number[]) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < 1e-9, `${a} is not ${b}`));

const clicked = (events: BenchEvent[]) => events.reduce((state: Bench, e) => bench(state, e).state, CLOSED);
const pick = (x: number, y = 0, z = 0): BenchEvent => ({ type: 'pick', pick: { point: [x, y, z], pixel: 0.1, detail: 0.1 } as Pick });

test('what is drawn grows with each click: spots, edges, then the inside tinted', () => {
  const round = (n: number) => previewOf(clicked([{ type: 'toggle' }, { type: 'choose', tool: 'heap' }, ...[pick(0), pick(1), pick(1, 1)].slice(0, n)]));
  assert.deepEqual([of(round(1), 'spot').length, of(round(1), 'line').length, of(round(1), 'sheet').length], [1, 0, 0]);
  assert.deepEqual([of(round(2), 'spot').length, of(round(2), 'line').length], [2, 1]);
  const three = round(3);
  assert.equal(of(three, 'sheet').length, 1);
  assert.ok(of(three, 'line').some((l) => l.dashed));
  assert.equal(of(three, 'spot')[0].first, true);
});

test('a height is a drop line from the top to a faint disc on the floor’s level', () => {
  const items = drawingOf(row('height', { point: s(2, 0, 3), below: s(0, 0, 1) }, [figure('height', 2, 'm')]), null, up);
  const drop = of(items, 'line').find((l) => !l.dashed)!;
  near(drop.points[0], [2, 0, 3]);
  near(drop.points[1], [2, 0, 1]);
  near(of(items, 'disc')[0].at, [2, 0, 1]);
  assert.equal(of(items, 'pill')[0].text, '2 m');
});

test('a slope is a tinted triangle with an arc from level and the degrees', () => {
  const plane = [s(0, 0, 0), s(2, 0, 0), s(0, 2, 2)];
  const items = drawingOf(row('angle', { plane }, [figure('angle', 45, 'deg')]), null, up);
  assert.equal(of(items, 'triangle').length, 1);
  assert.equal(of(items, 'pill')[0].text, '45°');
  const arc = arcOf([[0, 0, 0], [2, 0, 0], [0, 2, 2]], up)!;
  const [first, last] = [arc.points[0], arc.points[arc.points.length - 1]];
  assert.ok(Math.abs(first[2] - arc.at[2]) < 1e-9, 'the arc starts level');
  const climb = (last[2] - arc.at[2]) / Math.hypot(last[0] - arc.at[0], last[1] - arc.at[1]);
  assert.ok(Math.abs(climb - 1) < 1e-9, 'and ends up the slope');
  assert.equal(arcOf([[0, 0, 0], [1, 0, 0], [0, 1, 0]], up), null);
});

// A mask of 4 x 2 cells at height 0.5: cell (0, 3) stands 1 below, cells (1, 1..2) have nothing.
const surface = {
  origin: [0, 0, 0.5], u: [1, 0, 0], v: [0, 1, 0], normal: [0, 0, 1], base: [1, 1, 0.5], band: 2, cell: 0.5, nx: 4, ny: 2,
  empty: [[1, 1, 2]],
  counted: [[0, 0, [1, 1, 1]], [0, 3, [-1]], [1, 0, [1]], [1, 3, [1]]] as [number, number, number[]][]
};

test('the tint is the cells the service counted, at their heights, above and below apart', () => {
  const cells = tintCells(surface);
  assert.equal(cells.above.length, 6);
  assert.deepEqual(cells.above, [true, true, true, false, true, true]);
  assert.equal(cells.positions.length, 6 * 6 * 3);
  const xs = cells.positions.filter((_, i) => i % 3 === 0);
  assert.deepEqual([Math.min(...xs), Math.max(...xs)], [0, 2]);
  const z = cells.positions.filter((_, i) => i % 3 === 2);
  assert.ok(Math.max(...z) >= 1.5 && Math.max(...z) < 1.7, 'on the counted surface, a little over it');
});

test('a volume draws what the service used: its cells, its flat base and the holes', () => {
  const corners = [s(0), s(2), s(2, 2), s(0, 2)];
  const items = drawingOf(row('volume', { corners }, [figure('above', 3, 'm3'), figure('below', 0, 'm3')]), { surface, polylines: null }, up);
  assert.equal(of(items, 'tint')[0].two, true);
  assert.equal(of(items, 'tint')[0].surface, surface);
  assert.ok(of(items, 'sheet')[0].corners.every((p) => Math.abs(p[2] - 0.5) < 1e-9), 'on the service’s base');
  const hatch = of(items, 'hatch')[0].segments;
  assert.ok(hatch.length > 2 && hatch.every((seg) => seg.every((p) => p[2] > 1.4)), 'at the height beside the hole');
  assert.equal(of(items, 'pill')[0].text, '3 m³');
  const area = drawingOf(row('area', { corners }, [figure('surface', 5, 'm2')]), { surface, polylines: null }, up);
  assert.equal(of(area, 'tint')[0].two, false);
  assert.equal(of(area, 'sheet').length, 0);
  // Nothing is coloured on the page's own guess.
  const bare = drawingOf(row('volume', { corners }, [figure('above', 3, 'm3')]), null, up);
  assert.deepEqual([of(bare, 'tint').length, of(bare, 'sheet').length], [0, 0]);
});

test('the base of an outline faces up whichever way round it was clicked', () => {
  const square: [number, number, number][] = [[0, 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0]];
  near(baseOf(square, up).normal, up);
  near(baseOf([...square].reverse(), up).normal, up);
  near(baseOf(square, up).origin, [1, 1, 0]);
});

test('the figure of a shape stands clear of it: over its highest point, not on it', () => {
  const corners = [s(0), s(2), s(2, 2), s(0, 2)];
  const [area] = of(drawingOf(row('area', { corners }, [figure('surface', 5, 'm2')]), null, up), 'pill');
  assert.equal(area.over?.length, 4);
  const [tall] = of(drawingOf(row('height', { point: s(2, 0, 3), below: s(0, 0, 1) }, [figure('height', 2, 'm')]), null, up), 'pill');
  assert.equal(tall.beside, true);
});

test('figures on the screen do not lie over one another; the one looked at does not move', () => {
  const boxes = [{ x: 100, y: 100, w: 60, h: 22 }, { x: 110, y: 104, w: 60, h: 22 }, { x: 105, y: 98, w: 90, h: 44 }];
  const got = spread(boxes, 2);
  assert.deepEqual(got[2], { x: 105, y: 98 });
  for (let i = 0; i < got.length; i += 1)
    for (let j = i + 1; j < got.length; j += 1)
      assert.ok(Math.abs(got[i].x - got[j].x) >= (boxes[i].w + boxes[j].w) / 2 || Math.abs(got[i].y - got[j].y) >= (boxes[i].h + boxes[j].h) / 2, `${i} over ${j}`);
});

test('hatching stays inside the cells that have no surface', () => {
  for (const [a, b] of holeLines({ ...surface, cell: 1, origin: [0, 0, 0] }))
    for (const p of [a, b]) assert.ok(p[0] >= 1 - 1e-9 && p[0] <= 3 + 1e-9 && p[1] >= 1 - 1e-9 && p[1] <= 2 + 1e-9, String(p));
});

test('what a stored figure says of its size does not set how long the page loops', () => {
  const huge = { ...surface, nx: 1e9, ny: 1e9, empty: [[0, 0, 1e7]], counted: [[0, 0, new Array(100_000).fill(1)]] as [number, number, number[]][] };
  assert.ok(holeLines(huge).length <= 3 * 128);
  assert.ok(tintCells(huge).above.length <= 128);
  assert.ok(holeLines({ ...surface, empty: Array.from({ length: 100_000 }, () => [0, 0, 1]) }).length <= 3 * 128 * 65);
});

test('a cut’s lines are bounded too', () => {
  const lines = Array.from({ length: 2000 }, () => ({ points: Array.from({ length: 200 }, (_, i) => [i, 0, 0]), closed: false }));
  const items = drawingOf(row('section', { ends: [s(0), s(3)] }, [figure('width', 3, 'm')]), { surface: null, polylines: lines }, up);
  assert.ok(of(items, 'line').reduce((n, l) => n + l.points.length, 0) <= 13_000);
  assert.ok(flatCut(lines, [[0, 0, 0], [3, 0, 0]], up)!.lines.length <= 500);
});

test('a shape is drawn only on a view that stands as it was clicked', () => {
  assert.equal(inFrame({ frame: null }, 'mesh_textured'), true);
  assert.equal(inFrame({}, 'mesh_dense'), true);
  assert.deepEqual([inFrame({ frame: 'dense' }, 'mesh_dense'), inFrame({ frame: 'dense' }, 'mesh_textured'), inFrame({ frame: 'dense' }, 'splat')], [true, false, true]);
  assert.deepEqual([inFrame({ frame: 'fused' }, 'mesh'), inFrame({ frame: 'fused' }, 'mesh_dense')], [true, false]);
});

test('a cut is its outline on the model, and flat with its gaps as gaps', () => {
  const lines = [
    { points: [[0, 0, 0], [1, 0, 1]], closed: false },
    { points: [[2, 0, 1], [3, 0, 0]], closed: false }
  ];
  const items = drawingOf(row('section', { ends: [s(0), s(3)] }, [figure('width', 3, 'm'), figure('height', 1, 'm')]), { surface: null, polylines: lines }, up);
  assert.equal(of(items, 'line').length, 2);
  const flat = flatCut(lines, [[0, 0, 0], [3, 0, 0]], up)!;
  assert.equal(flat.lines.length, 2);
  assert.deepEqual([flat.width, flat.height], [3, 1]);
  assert.deepEqual(flat.lines[0][0], [0, 1]); // y runs down the page
});

test('a scale line is a round length', () => {
  assert.deepEqual([niceStep(3.2), niceStep(12), niceStep(0.07)], [1, 5, 0.02]);
});

test('a shape with no spots, or with no figure yet, draws no figure', () => {
  assert.deepEqual(drawingOf({ ...row('volume', {}, []), shape: undefined }, null, up), []);
  const working = drawingOf(row('volume', { corners: [s(0), s(1), s(1, 1)] }, [], 'working'), null, up);
  assert.equal(of(working, 'pill').length, 0);
  assert.ok(of(working, 'line').length > 0);
});
