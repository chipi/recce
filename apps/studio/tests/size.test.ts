// ADR-0052: the words and states of "can I trust a length on this model", and what may never be
// said on its first level.
import test from 'node:test';
import assert from 'node:assert/strict';
import { card, lengthText, off, spotCard, spots, type Card, type SizeInput } from '../src/lib/size.ts';

const row = (from: string, to: string, model: number, survey: number) => ({
  from,
  to,
  model,
  survey,
  difference: model - survey,
  a: [0, 0, 0] as [number, number, number],
  b: [1, 0, 0] as [number, number, number]
});
const point = (label: string, role: string, error: number | null, far = false) => ({
  label,
  role,
  error,
  far,
  usable: true,
  at: [0, 0, 0]
});

function placed(over: Record<string, unknown> = {}): SizeInput['checked'] {
  return {
    given: { unit: 'm', points: 12, observations: 40, given_at: null, error: null },
    reconstruction: 'r1',
    placement: { state: 'placed', checks: { given: 4, used: 4 }, controls: { given: 8, used: 8 }, aside: [], covers: undefined },
    result: { points: [point('1', 'control', null), point('2', 'check', 0.02)], misfit: null, size: { state: 'no-size', percent: null } },
    lengths: { count: 15, worst: 0.021, rows: [row('R1', '84', 16.87, 16.85), row('61', 'R5', 11.478, 11.481)], without: {} },
    ...over
  } as unknown as SizeInput['checked'];
}
const scale = (over: Record<string, unknown> = {}) =>
  ({ reconstruction: 'r1', state: 'arbitrary', factor: null, gps: false, disagreement: null, agreement: null, bars: null, ...over }) as unknown as SizeInput['sized'];
const bar = (name: string, over: Record<string, unknown> = {}) => ({
  kind: 'bar' as const,
  name,
  said: '1.641 m',
  given_m: 1.641,
  model_m: 1.641,
  others_m: null,
  disagrees: false,
  a: [0, 0, 0] as [number, number, number],
  b: [1, 0, 0] as [number, number, number],
  ...over
});
const input = (over: Partial<SizeInput> = {}): SizeInput => ({ checked: null, sized: scale(), known: [], references: [], owner: true, readOnly: false, ...over });
const said = (c: Card) => [c.headline, c.line, c.main?.label ?? '', c.amber?.text ?? ''].join(' | ');

test('a length tested by surveyed points says how far off it is', () => {
  const c = card(input({ checked: placed() }), 0);
  assert.equal(c.state, 'tested');
  assert.equal(c.headline, '2 cm off.');
  assert.equal(c.line, 'The model says 16.87 m. Measured on site: 16.85 m. Between 4 surveyed spots, 15 lengths were tested; the worst was 2 cm off.');
  assert.equal(c.main?.label, 'Try another length');
  assert.deepEqual(c.draw, { kind: 'tape', a: [0, 0, 0], b: [1, 0, 0], label: '16.87 m', tone: 'good' });
  assert.equal(card(input({ checked: placed() }), 1).headline, 'Less than 1 cm off.');
  assert.equal(card(input({ checked: placed() }), 2).headline, '2 cm off.');
});

test('a point a person left out is said beside the worst', () => {
  const checked = placed();
  checked!.placement!.aside = ['14'];
  assert.match(card(input({ checked }), 0).line, /1 surveyed spot is left out by you\.$/);
});

test('a difference is never shown smaller than it is by more than half a unit', () => {
  assert.equal(off(0.0149, 'm'), '1 cm off');
  assert.equal(off(-0.0151, 'm'), '2 cm off');
  assert.equal(off(0.0099, 'm'), 'less than 1 cm off');
  assert.equal(off(0.0035, 'm', 'bar'), '4 mm off');
  assert.equal(off(0.0004, 'm', 'bar'), 'less than 1 mm off');
  assert.equal(off(1.26, 'm'), '1.3 m off');
  assert.equal(off(14, 'mm'), '1 cm off');
  assert.equal(off(0.004, 'ft'), 'less than 0.01 ft off');
  assert.equal(off(3.26, 'unknown'), '3.3 units of the points off');
  for (let v = 0.0101; v < 3; v += 0.0137) {
    const text = off(v, 'm');
    const [n, unit] = text.split(' ');
    const shown = Number(n) / (unit === 'cm' ? 100 : 1);
    assert.ok(v - shown <= (unit === 'cm' ? 0.005 : 0.05) + 1e-9, `${v} ${text}`);
  }
  assert.equal(lengthText(16.871, 'm'), '16.87 m');
  assert.equal(lengthText(16871, 'mm'), '16.87 m');
  assert.equal(lengthText(0.4321, 'm'), '0.432 m');
});

test('placed on points with none kept out: nothing has tested it', () => {
  const checked = placed({ lengths: null });
  checked!.placement!.checks = { given: 0, used: 0 };
  const c = card(input({ checked }), 0);
  assert.equal(c.headline, 'Lined up on 8 surveyed points. No surveyed spot has tested it.');
  assert.equal(c.main?.label, 'Choose test points');
  assert.equal(c.draw, null);
});

test('one bar or one typed length sizes it and tests nothing', () => {
  const c = card(input({ sized: scale({ state: 'from-bars', factor: 1 }), known: [bar('stick')] }), 0);
  assert.equal(c.headline, 'Sized by your bar stick. Not tested yet.');
  assert.equal(c.line, 'You said it is 1.641 m long. Every other length follows from it.');
  assert.equal(c.main?.label, 'Test it with a second length');
  assert.equal(c.draw?.kind, 'tape');
  const unnamed = card(input({ sized: scale({ state: 'from-bars', factor: 1 }), known: [bar('Bar 1')] }), 0);
  assert.equal(unnamed.headline, 'Sized by your scale bar. Not tested yet.');
  const typed = card(input({ sized: scale({ state: 'from-reference', factor: 1 }), known: [bar('x', { kind: 'length', name: null, said: '1.8 m' })] }), 0);
  assert.equal(typed.headline, 'Sized by the length you typed. Not tested yet.');
});

test('two lengths are told as the others make of them; one that disagrees warns', () => {
  const known = [
    bar('Blue', { others_m: 1.644 }),
    bar('Red', { others_m: 1.9, disagrees: true, said: '2 m', given_m: 2 })
  ];
  const sized = scale({ state: 'from-bars', factor: 1 });
  const first = card(input({ sized, known: [known[0], bar('Green', { others_m: 1.6 })] }), 0);
  assert.equal(first.headline, '3 mm off.');
  assert.equal(first.line, 'Your bar Blue is 1.641 m. Sized by the other it reads 1.644 m.');
  assert.equal(card(input({ sized, known: [known[0], known[1]] }), 0).line, 'Your bar Blue is 1.641 m. Sized by the other it reads 1.644 m.'.replace('1.644 m.', '1.644 m. The others include your bar Red, which does not fit.'));
  const second = card(input({ sized, known }), 1);
  assert.equal(second.tone, 'warn');
  assert.equal(second.line, 'Your bar Red is 2 m. Sized by the other it reads 1.900 m. Check the length you typed.');
  assert.equal(second.draw?.kind === 'tape' && second.draw.tone, 'warn');
});

test('own metres say what they rest on, and a length is compared where there is one', () => {
  const sized = scale({ state: 'metric-from-priors', factor: 1 });
  const c = card(input({ sized }), 0);
  assert.equal(c.headline, "Its size comes from the phone's own tracking.");
  assert.equal(c.draw, null);
  assert.equal(card(input({ sized: scale({ state: 'from-markers', factor: 1 }) }), 0).headline, 'Its size comes from the printed sheet.');
  assert.equal(card(input({ sized: scale({ state: 'metric-from-priors', factor: 1, gps: true }) }), 0).headline, "Its size comes from the GPS in the photographs' files.");
  const with_ = card(input({ sized, known: [bar('Blue', { model_m: 1.62 })] }), 0);
  assert.equal(with_.headline, '2 cm off.');
  assert.equal(with_.line, "Your bar Blue is 1.641 m. The model, sized by the phone's own tracking, says 1.620 m.");
});

test('no size: a question mark across the model and a way to tell it', () => {
  const c = card(input(), 0);
  assert.equal(c.headline, 'This model does not know its size yet.');
  assert.equal(c.main?.label, 'Tell it one length');
  assert.deepEqual(c.draw, { kind: 'unknown' });
});

test('spots that do not fit are always said, and opened one by one', () => {
  const checked = placed();
  checked!.result!.points = [point('5', 'check', 0.09, true), point('9', 'control', 0.12, true), point('2', 'check', 0.01)] as never;
  (checked!.lengths as { without: unknown }).without = { '9': { count: 15, worst: 0.012 } };
  assert.equal(card(input({ checked }), 0).amber?.text, '2 surveyed spots do not fit the rest.');
  assert.deepEqual(spots(checked).map((s) => s.label), ['9', '5']);
  const one = spotCard(input({ checked }), 0)!;
  assert.equal(one.headline, 'Spot 9 (1 of 2): 12 cm away from where the surveyor put it.');
  assert.equal(one.line, 'If you count it, the worst length is 2 cm off. Without it, the worst is 1 cm off. The report says what you leave out.');
  assert.equal(one.leave, true);
  assert.equal(spotCard(input({ checked, owner: false }), 0)!.leave, false);
  assert.equal(spotCard(input({ checked, readOnly: true }), 0)!.leave, false);
});

test('a phone and an earlier pass have no button they cannot use', () => {
  const checked = placed({ lengths: null });
  checked!.placement!.checks = { given: 0, used: 0 };
  for (const over of [{ owner: false }, { readOnly: true }]) {
    assert.equal(card(input({ checked, ...over }), 0).main, null);
    assert.equal(card(input(over), 0).main, null);
  }
  const one = placed();
  (one!.lengths as { rows: unknown[] }).rows.length = 1;
  assert.equal(card(input({ checked: one, owner: false }), 0).main, null);
  const phone = card(input({ owner: false, sized: scale({ state: 'from-bars', factor: 1, bars: { given: 1, used: 1, notes: [] } }) }), 0);
  assert.equal(phone.headline, 'Sized by your scale bar. Not tested yet.');
});

test('what cannot be shown is not called untested', () => {
  const c = card(input({ checked: placed({ lengths: { withheld: 'the errors are not shown: x' } }) }), 0);
  assert.equal(c.headline, 'How far off it is cannot be shown.');
  assert.equal(c.line, 'The errors are not shown: x.');
});

test('the first level has none of the surveying words', () => {
  const lined = placed({ lengths: null });
  lined!.placement!.checks = { given: 0, used: 0 };
  const bad = placed();
  bad!.result!.points = [point('5', 'check', 0.09, true)] as never;
  const sized = scale({ state: 'from-bars', factor: 1 });
  const all = [
    said(card(input({ checked: placed() }), 0)),
    said(card(input({ checked: lined }), 0)),
    said(card(input({ checked: bad }), 0)),
    said(card(input({ sized, known: [bar('a')] }), 0)),
    said(card(input({ sized, known: [bar('a', { others_m: 2, disagrees: true }), bar('b', { others_m: 1 })] }), 0)),
    said(card(input({ sized: scale({ state: 'metric', factor: 1 }) }), 0)),
    said(card(input(), 0)),
    spotCard(input({ checked: bad }), 0)!.headline + spotCard(input({ checked: bad }), 0)!.line
  ];
  for (const text of all) assert.doesNotMatch(text, /accura|control|check point|held back|typical|median|\bRMS\b|%.*(chance|probab)/i, text);
});

test('while the surveyed points are not read, nothing is said of testing', () => {
  const c = card(input({ sized: scale({ state: 'from-points', factor: 2 }) }), 0);
  assert.equal(c.headline, 'Sized by surveyed points.');
  assert.equal(c.line, '');
  assert.equal(c.main, null);
});

test('the first spot shown is the one whose leaving changes the worst length most, and no change is said', () => {
  const row = (label: string, error: number) => ({ label, error, far: true, at: [0, 0, 0], role: 'check' });
  const checked = {
    result: { points: [row('15', 0.12), row('14', 0.09), row('11', 0.04)] },
    given: { unit: 'm' },
    lengths: { count: 21, worst: 0.059, rows: [], without: { 14: { count: 15, worst: 0.021 }, 15: { count: 21, worst: 0.059 } } }
  } as unknown as SizeInput['checked'];
  assert.deepEqual(spots(checked).map((s) => s.label), ['14', '15', '11']);
  assert.match(spotCard(input({ checked }), 0)!.line, /worst length is 6 cm off\. Without it, the worst is 2 cm off/);
  assert.equal(spotCard(input({ checked }), 1)!.line, 'With or without it, the worst length is about 6 cm off. The report says what you leave out.');
});

// What the independent review of 2027-01-01 found.
const reviewed = (over: object = {}, spot: object = {}) => {
  const point = (label: string, role: string, error: number, far = false) => ({ label, role, error, far, at: [0, 0, 0] });
  return {
    result: { points: [point('1', 'check', 0.01), point('2', 'check', 0.05, false), point('14', 'check', 0.09, true)] },
    given: { unit: 'm' },
    placement: { state: 'placed', why: null, covers: null, aside: [], controls: { given: 5, used: 5 }, checks: { given: 3, used: 3 } },
    lengths: { count: 3, worst: 0.02, rows: [{ from: '1', to: '2', model: 10.02, survey: 10, difference: 0.02, a: [0, 0, 0], b: [1, 0, 0] }], without: {}, ...spot },
    ...over
  } as unknown as SizeInput['checked'];
};
test('a length is green only where it fits within one in a hundred', () => {
  const tone = (difference: number) => card(input({ checked: reviewed({}, { rows: [{ from: '1', to: '2', model: 10 + difference, survey: 10, difference, a: [0, 0, 0], b: [1, 0, 0] }] }) }), 0).draw as { tone: string };
  assert.equal(tone(0.02).tone, 'good');
  assert.equal(tone(1.5).tone, 'plain');
});
test('lengths are counted with the spots they lie between, and a spot further off than any length is said', () => {
  const line = card(input({ checked: reviewed() }), 0).line;
  assert.match(line, /Between 3 surveyed spots, 3 lengths were tested; the worst was 2 cm off\./);
  assert.match(line, /The farthest spot is 9 cm from where the surveyor put it\./);
});
test('what a person left out is said in every state', () => {
  const placement = { state: 'placed', why: null, covers: null, aside: ['14'], controls: { given: 5, used: 5 }, checks: { given: 0, used: 0 } };
  const said = card(input({ checked: reviewed({ placement, lengths: null }) }), 0);
  assert.equal(said.headline, 'Lined up on 5 surveyed points. No surveyed spot has tested it.');
  assert.match(said.line, /1 surveyed spot is left out by you\./);
});
test('a mirrored survey is said at once', () => {
  const placement = { state: 'size-only', why: 'mirror', covers: null, aside: [], controls: { given: 5, used: 5 }, checks: { given: 0, used: 0 } };
  const checked = reviewed({ placement, lengths: null, result: { points: [] } });
  assert.match(card(input({ checked }), 0).amber!.text, /mirror image\. Check the order of the columns/);
});
test('a spot is named, what leaving it does is always said, and that the report will say so', () => {
  const at = (without: object) => spotCard(input({ checked: reviewed({}, { without }) }), 0)!;
  assert.equal(at({}).headline, 'Spot 14 (1 of 1): 9 cm away from where the surveyor put it.');
  assert.match(at({}).line, /Without it, the points no longer line the model up\./);
  assert.match(at({ 14: { count: 0, worst: null } }).line, /Without it, no length is left to test\./);
  assert.match(at({ 14: { count: 1, worst: 0.01 } }).line, /The report says what you leave out\./);
});
test('nothing is drawn where the surface is in another frame than the points', () => {
  const checked = reviewed({}, {});
  (checked!.placement as { covers: unknown }).covers = 'The placement covers the point cloud, not the fused mesh.';
  assert.equal(spotCard(input({ checked }), 0)!.at, null);
  assert.equal(card(input({ checked }), 0).draw, null);
});
test('a failure to load is said on the card', () => {
  assert.match(card(input({ failed: 'the folder is away' }), 0).line, /did not load: the folder is away/);
});

// Seen on a real reef, 2027-01-01: two bars marked in two photographs each.
test('two bars that agree are said to agree only as well as their marks tell', () => {
  const known = [bar('W', { said: '0.5 m', given_m: 0.5, others_m: 0.500408 }), bar('SE', { said: '0.5 m', given_m: 0.5, others_m: 0.499592 })];
  const sized = scale({ state: 'from-bars', factor: 0.81, uncertainty: 0.0092, bars: { given: 3, used: 2, aside: 0, disagreeing: [], notes: [] } });
  const c = card(input({ sized, known }), 0);
  assert.equal(c.headline, 'Your lengths agree within 9 mm.');
  assert.equal(c.line, 'Your bar W is 0.5 m. Sized by the other it reads 0.500 m. Your marks tell it no better than that.');
  assert.equal(c.amber?.text, '1 of your bars cannot be used yet.');
  const apart = card(input({ sized, known: [bar('W', { said: '0.5 m', given_m: 0.5, others_m: 0.52 }), known[1]] }), 0);
  assert.equal(apart.headline, '2 cm off.');
});
