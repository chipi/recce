import { test } from 'node:test';
import assert from 'node:assert/strict';
import { stamps } from '../src/lib/readiness.ts';
import type { Datasheet } from '../src/lib/api.ts';

const verdicts = (s: Datasheet | null) => Object.fromEntries(stamps(s).map((x) => [x.id, x.verdict]));

const full: Datasheet = {
  kind: 'full',
  scale: { state: 'metric-from-priors' },
  registration: { photos: 40, registered: 35 },
  products: [{ kind: 'mesh', file: 'products/mesh.glb', path: 'recce/reconstructions/rec-1/products/mesh.glb' }]
};

test('nothing passes without a datasheet', () => {
  assert.deepEqual(verdicts(null), { web: 'fail', measure: 'unknown', localise: 'unknown', print: 'fail' });
});

test('a full pass with sizes from the phone: viewable, not measurable, not checked for print', () => {
  const v = verdicts(full);
  assert.equal(v.web, 'pass');
  assert.equal(v.measure, 'unknown');
  assert.equal(v.print, 'unknown');
  // 35 of 40 is 87.5%, under the 90% rule.
  assert.equal(v.localise, 'fail');
});

test('a preview is not viewable on the web, whatever its counts', () => {
  assert.equal(verdicts({ ...full, kind: 'preview', products: [] }).web, 'fail');
});

test('a checked scale passes measuring', () => {
  assert.equal(verdicts({ ...full, scale: { state: 'scaled-by-markers' } }).measure, 'pass');
  assert.equal(verdicts({ ...full, scale: { state: 'arbitrary' } }).measure, 'fail');
});

test('placing a robot needs the photographs in one piece, and says unknown when nobody counted the pieces', () => {
  const joined = { photos: 40, registered: 39 };
  assert.equal(verdicts({ ...full, registration: { ...joined, components: 1 } }).localise, 'pass');
  assert.equal(verdicts({ ...full, registration: { ...joined, components: 3 } }).localise, 'fail');
  assert.equal(verdicts({ ...full, registration: joined }).localise, 'unknown');
  assert.equal(verdicts({ ...full, registration: { ...joined, components: 1 }, scale: { state: 'arbitrary' } }).localise, 'fail');
});

test('the pieces the pass reports count as the preview\'s components do', () => {
  const joined = { photos: 40, registered: 39 };
  assert.equal(verdicts({ ...full, registration: { ...joined, pieces: 3 } }).localise, 'fail');
  assert.equal(verdicts({ ...full, registration: { ...joined, pieces: 1 } }).localise, 'pass');
});

test('every stamp states its requirement and its reason', () => {
  for (const s of stamps(full)) {
    assert.ok(s.requirement.length > 10, s.id);
    assert.ok(s.because.length > 5, s.id);
  }
});

test('a preview with device poses says how many were confirmed, flagged and not judged', () => {
  const sheet: Datasheet = { ...full, kind: 'preview', products: [], registration: { photos: 300, registered: 210, components: 1, flagged: 34, unjudgeable: 56 } };
  const localise = stamps(sheet).find((s) => s.id === 'localise');
  assert.equal(localise?.verdict, 'fail');
  assert.match(localise?.because ?? '', /210 of 300 photographs confirmed \(70%\), 34 flagged, 56 not judged/);
  const placed: Datasheet = { ...sheet, registration: { ...sheet.registration, placed_by_images: 4 } };
  assert.match(stamps(placed).find((s) => s.id === 'localise')?.because ?? '', /210 of 300 photographs confirmed or placed \(70%\)/);
});

test('the measuring stamp names GPS for a GPS-sized model and the phone otherwise', () => {
  const because = (sheet: Datasheet, sized: Parameters<typeof stamps>[1] = null) => stamps(sheet, sized).find((s) => s.id === 'measure')!.because;
  const flown: Datasheet = { ...full, scale: { state: 'metric-from-priors', gps: { usable: true } } };
  assert.match(because(flown), /GPS in the photographs' files/);
  assert.match(because(full), /phone's own positions/);
  const sized = { state: 'metric-from-priors', checked: false, statement: '', gps: true };
  assert.match(because(full, sized), /GPS/);
  assert.match(because(flown, { ...sized, gps: false }), /phone/);
});

test('a full pass with no mesh says that, not that there is no full pass', () => {
  const web = stamps({ ...full, products: [] }).find((s) => s.id === 'web')!;
  assert.deepEqual([web.verdict, web.because], ['fail', 'This full pass made no mesh: add a dense mesh to it.']);
});
