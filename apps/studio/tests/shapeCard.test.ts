import { test } from 'node:test';
import assert from 'node:assert/strict';
import { amount, cardOf, distanceCard, elsewhere, refusedCard, tableRow, type Figure, type ShapeRow } from '../src/lib/shapeCard.ts';

const figure = (name: string, value: number | null, unit: string, more: Partial<Figure> = {}): Figure => ({
  figure: name, title: name, value, unit, plus_minus: null, range: null, ...more
});
const row = (kind: ShapeRow['kind'], figures: Figure[], more: Partial<ShapeRow> = {}): ShapeRow => ({
  id: 's1', reconstruction: 'r', kind, name: `${kind} 1`, visible: true, current: true, state: 'done', reason: null,
  figures, notes: [], covers: null, size_from: '', ...more
});

test('a figure reads with the places of its plus-or-minus and never more digits', () => {
  assert.equal(amount(3.2, 'm3', 0.1), '3.2 m³');
  assert.equal(amount(3, 'm', 0.1), '3.0 m');
  assert.equal(amount(12, 'm2', null), '12 m²');
  assert.equal(amount(1200, 'm2', 100), '1200 m²');
  assert.equal(amount(34, 'deg', 2), '34 degrees');
  assert.equal(amount(1, 'deg', null), '1 degree');
  assert.equal(amount(2.4, 'u', null), '2.4 units');
  assert.equal(amount(4, 'u3', null), '4 cubic units');
  assert.equal(amount(0.000012, 'm3', null), '0.000012 m³');
});

test('a heap: about so much, which stands above the ground drawn round the edge', () => {
  const c = cardOf(row('volume', [figure('above', 3.2, 'm3', { plus_minus: 0.2 }), figure('below', 0.1, 'm3', { plus_minus: 0.1 })]));
  assert.equal(c.main, 'About 3.2 m³');
  assert.equal(c.plus, '± 0.2 m³');
  assert.equal(c.line, '3.2 m³ stands above the ground drawn round the edge. 0.1 m³ goes below it.');
  assert.equal(c.two, true);
});

test('a hole: what goes below comes first, and nothing above is said as nothing', () => {
  const c = cardOf(row('volume', [figure('above', 0, 'm3'), figure('below', 1.5, 'm3')]));
  assert.equal(c.main, 'About 1.5 m³');
  assert.equal(c.line, '1.5 m³ goes below the ground drawn round the edge. Nothing stands above it.');
});

test('next to nothing on the other side is said as at most so much, not as two figures', () => {
  const c = cardOf(row('volume', [figure('above', null, 'm3', { range: [6.01, 6.21] }), figure('below', null, 'm3', { range: [0.0179, 0.018] })]));
  assert.equal(c.line, 'That much stands above the ground drawn round the edge. At most 0.018 m³ goes below it.');
});

test('with holes in the model a volume is between two figures', () => {
  const c = cardOf(row('volume', [figure('above', null, 'm3', { range: [2.9, 3.6] }), figure('below', null, 'm3', { range: [0, 0.4] })]));
  assert.equal(c.main, 'Between 2.9 and 3.6 m³');
  assert.equal(c.plus, '');
  assert.equal(c.line, 'That much stands above the ground drawn round the edge. Between 0 and 0.4 m³ goes below it.');
});

test('surface, height, steepness, path and cut each in one plain line', () => {
  const area = cardOf(row('area', [figure('surface', 12, 'm2'), figure('seen_from_above', 10, 'm2')]));
  assert.deepEqual([area.main, area.line], ['About 12 m²', 'The surface inside your outline. Seen from above it covers 10 m².']);
  assert.deepEqual([cardOf(row('height', [figure('height', 2.4, 'm')])).main, cardOf(row('height', [figure('height', 2.4, 'm')])).line], ['2.4 m', 'The top is this far above the floor spot.']);
  const down = cardOf(row('height', [figure('height', -0.4, 'm')]));
  assert.deepEqual([down.main, down.line], ['0.4 m', 'The second spot is this far below the first.']);
  assert.equal(cardOf(row('angle', [figure('angle', 34, 'deg')])).main, '34 degrees');
  assert.equal(cardOf(row('path', [figure('length', 5.2, 'm')], { shape: { spots: [{}, {}, {}] } })).line, 'Along your 3 spots, straight from one to the next.');
  const cut = cardOf(row('section', [figure('width', 3.2, 'm'), figure('height', 1.1, 'm')]));
  assert.deepEqual([cut.main, cut.line], ['3.2 m wide', 'The cut is 3.2 m wide and 1.1 m high.']);
});

test('the notes come as the service words them, each with what to do where there is something', () => {
  const notes = [
    { code: 'no_size', text: 'The model’s size is not known, so figures are in its own units.' },
    { code: 'level_unknown', text: 'No area seen from above: click three spots of floor.' }
  ];
  const c = cardOf(row('area', [figure('surface', 4, 'u2')], { notes, covers: 'The plus-or-minus covers x.' }));
  assert.deepEqual(c.notes, notes.map((n) => n.text));
  assert.deepEqual(c.next.map((n) => n.label), ['Give one real length', 'Pick three spots of floor']);
  assert.equal(c.covers, 'The plus-or-minus covers x.');
});

test('working, refused and failed: the service’s words and the way on', () => {
  const working = cardOf(row('volume', [], { state: 'working' }));
  assert.deepEqual([working.state, working.main], ['working', 'Working it out']);
  const level = refusedCard('level_unknown', 'Click three spots of floor.');
  assert.deepEqual([level.main, level.line, level.next.map((n) => n.id)], ['No figure', 'Click three spots of floor.', ['floor']]);
  assert.deepEqual(refusedCard('outline_crosses', 'x.').next.map((n) => n.label), ['Click again']);
  assert.deepEqual(refusedCard('points_or_splat', 'x.').next.map((n) => n.label), ['Show the mesh']);
  assert.deepEqual(refusedCard('earlier_pass', 'x.').next, []);
  const stopped = cardOf(row('volume', [], { state: 'failed', reason: { code: 'cancelled', text: 'Stopped.' } }));
  assert.deepEqual([stopped.line, stopped.next.map((n) => n.label)], ['Stopped.', ['Try again']]);
});

test('a row of The numbers: what it is, the figure and the plus-or-minus', () => {
  assert.deepEqual(tableRow(row('volume', [figure('above', 3.2, 'm3', { plus_minus: 0.2 }), figure('below', 0.1, 'm3')])), { what: 'Heap', figure: '3.2 m³', plus: '± 0.2 m³' });
  assert.deepEqual(tableRow(row('volume', [figure('above', 0, 'm3'), figure('below', 2, 'm3')])), { what: 'Hole', figure: '2 m³', plus: '' });
  assert.deepEqual(tableRow(row('volume', [figure('above', null, 'm3', { range: [2.9, 3.6] }), figure('below', null, 'm3', { range: [0, 0.4] })])), { what: 'Heap', figure: '2.9 to 3.6 m³', plus: '' });
  assert.deepEqual(tableRow(row('angle', [figure('angle', 34, 'deg', { plus_minus: 2 })])), { what: 'Steepness', figure: '34 degrees', plus: '± 2 degrees' });
  assert.deepEqual(tableRow(row('section', [], { state: 'working' })), { what: 'Cut', figure: 'Working it out', plus: '' });
  assert.deepEqual(tableRow(row('area', [], { state: 'failed' })), { what: 'Surface', figure: 'No figure', plus: '' });
});

test('a distance has the same card: the length large, its plus-or-minus beside it', () => {
  const known = distanceCard({ length_units: 1.2, length_m: 2.4, uncertainty_m: 0.015 }, 'covers.');
  assert.deepEqual([known.main, known.plus, known.line], ['2.40 m', '± 0.03 m', 'Straight from your first spot to your second.']);
  assert.deepEqual(known.next.map((n) => n.label), ['Set the size from this']);
  assert.equal(known.covers, 'covers.');
  const unknown = distanceCard({ length_units: 2, length_m: null, uncertainty_m: null }, '');
  assert.equal(unknown.main, '2.00 units');
  assert.deepEqual(unknown.next.map((n) => n.label), ['Give one real length']);
  assert.deepEqual(unknown.notes, ['The model’s size is not known, so this is in its own units.']);
});

test('what is not on the model in view says so; a phone is not told which model a shape is of', () => {
  assert.equal(elsewhere({ current: true, reconstruction: 'r1' }, 'r1'), '');
  assert.equal(elsewhere({ current: true }, 'r1'), ''); // a phone's row of a shape
  assert.equal(elsewhere({ current: false, reconstruction: 'r0' }, 'r1'), 'from an earlier pass');
  assert.equal(elsewhere({ current: false, reconstruction: 'r0' }, 'r0'), 'from an earlier pass');
  assert.equal(elsewhere({ current: true, reconstruction: 'r1' }, 'r0'), 'on the newest model');
});

test('floor spots that did not settle it are said, with what helps', () => {
  const again = refusedCard('level_unknown', 'Click three spots of floor.', true);
  assert.deepEqual(again.notes, ['The three spots you gave were not enough to tell: pick them farther apart, or zoom in first.']);
  assert.deepEqual(again.next.map((n) => n.id), ['floor']);
  assert.deepEqual(refusedCard('level_unknown', 'x.').notes, []);
});

test('floor spots are offered where three of them would give what is missing', () => {
  assert.deepEqual(refusedCard('floor_needed', 'x').next.map((n) => n.id), ['floor']);
  const row: ShapeRow = {
    id: 'a', kind: 'area', name: 'n', visible: true, current: true, state: 'done', reason: null, covers: null, size_from: '',
    figures: [{ figure: 'surface', title: 'Area', value: 2, unit: 'm2', plus_minus: null, range: null }],
    notes: [{ code: 'up_not_checked', text: 't' }]
  };
  assert.deepEqual(cardOf(row).next.map((n) => n.id), ['floor']);
  for (const code of ['lies_twice', 'not_joined', 'big_hole']) assert.deepEqual(refusedCard(code, 'x').next.map((n) => n.id), ['again']);
});

test('a side under a thousandth of the other is almost nothing, not a row of noughts', () => {
  const side = (figure: string, range: [number, number] | null, value: number | null) => ({ figure, title: figure, value, unit: 'm3', plus_minus: null, range });
  const row = (small: object) => ({ id: 's', kind: 'volume', name: 'x', visible: true, state: 'done', reason: null, notes: [], covers: null, size_from: '', figures: [side('above', [5.1, 6.1], null), small] }) as never;
  assert.match(cardOf(row(side('below', [0, 0.0000049], null))).line, /Almost nothing goes below it\.$/);
  assert.match(cardOf(row(side('below', null, 0.00001))).line, /Almost nothing goes below it\.$/);
  assert.match(cardOf(row(side('below', [0, 0.2], null))).line, /At most 0\.2 m³ goes below it\.$/);
});
