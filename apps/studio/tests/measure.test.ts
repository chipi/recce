import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import {
  IDLE,
  clipNear,
  formatMetres,
  lengthNote,
  formatUnits,
  isClick,
  lengthText,
  pickSurface,
  pixelSize,
  placeLabel,
  reconstructionOf,
  tool,
  type Pick,
  type Tool,
  ownScale,
  sizeMeta,
  sigmaOfTyped
} from '../src/lib/measure.ts';
import { isMetric, scaleShort } from '../src/lib/stats.ts';
import { stamps } from '../src/lib/readiness.ts';

test('millimetres under a metre, centimetre precision to ten, decimetres beyond', () => {
  assert.equal(formatMetres(0.4123), '412 mm');
  assert.equal(formatMetres(0.9996), '1.00 m');
  assert.equal(formatMetres(3.419), '3.42 m');
  assert.equal(formatMetres(9.999), '10.0 m');
  assert.equal(formatMetres(12.44), '12.4 m');
});

test('an uncertainty is in the unit of the length, and never a false zero', () => {
  assert.equal(formatMetres(3.42, 0.0155), '3.42 m ± 0.03');
  assert.equal(formatMetres(0.412, 0.0015), '412 mm ± 3');
  assert.equal(formatMetres(3.42, 0.001), '3.42 m ± <0.01');
  assert.equal(formatMetres(0.412, 0.0001), '412 mm ± <1');
  assert.equal(formatMetres(12.44, 0.13), '12.4 m ± 0.3');
  assert.equal(formatMetres(3.42, null), '3.42 m');
});

test('an unscaled length is in units, never in metres', () => {
  assert.equal(formatUnits(1.23456), '1.23 units');
  assert.equal(formatUnits(0.012345), '0.0123 units');
  assert.equal(formatUnits(234.56), '235 units');
  assert.deepEqual(lengthText({ length_units: 2, length_m: null, uncertainty_m: null }), { text: '2.00 units', known: false });
  assert.deepEqual(lengthText({ length_units: 1, length_m: 2, uncertainty_m: 0.01 }), { text: '2.00 m ± 0.02', known: true });
});

const ray = (from: number[], to: number[]) =>
  new THREE.Raycaster(new THREE.Vector3(...from), new THREE.Vector3(...to).sub(new THREE.Vector3(...from)).normalize());

test('a ray picks the point on a triangle, in the frame of the scene, with its edge and pixel', () => {
  const geometry = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, 0, 0), new THREE.Vector3(3, 0, 0), new THREE.Vector3(0, 4, 0)]);
  const root = new THREE.Group();
  root.position.set(0, 0, 1);
  root.add(new THREE.Mesh(geometry, new THREE.MeshBasicMaterial()));
  const pick = pickSurface(ray([1, 1, 11], [1, 1, 0]), root, 90, 1000);
  assert.ok(pick);
  assert.deepEqual(pick.point.map((v) => Math.round(v * 1e6) / 1e6), [1, 1, 1]);
  assert.equal(pick.detail, 4); // edges 3, 4 and 5
  assert.ok(Math.abs(pick.pixel - 0.02) < 1e-9); // 10 away, 90 degrees over 1000 px
  // Past the triangle, and from behind it where it is not drawn: nothing.
  assert.equal(pickSurface(ray([3, 3, 11], [3, 3, 0]), root, 90, 1000), null);
  assert.equal(pickSurface(ray([1, 1, -9], [1, 1, 1]), root, 90, 1000), null);
  assert.equal(pixelSize(10, 90, 1000), pick.pixel);
});

test('a click picks, a drag or a pinch orbits', () => {
  const down = { x: 10, y: 10 };
  assert.ok(isClick(down, { x: 12, y: 12 }, false, 1));
  assert.ok(!isClick(down, { x: 20, y: 10 }, false, 1));
  assert.ok(isClick(down, { x: 18, y: 10 }, true, 1)); // a finger
  assert.ok(!isClick(down, down, true, 2));
});

const at = (x: number): Pick => ({ point: [x, 0, 0], pixel: 0.001, detail: 0.01 });

test('idle, one point, done; and ready for the next', () => {
  let s: Tool = IDLE;
  assert.deepEqual(tool(s, { type: 'pick', pick: at(0) }).state, IDLE); // off: a click is not ours
  s = tool(s, { type: 'toggle' }).state;
  s = tool(s, { type: 'pick', pick: null }).state; // a click on nothing
  assert.equal(s.first, null);
  s = tool(s, { type: 'pick', pick: at(0) }).state;
  assert.deepEqual(s.first, at(0));
  assert.equal(tool(s, { type: 'pick', pick: at(0) }).done, undefined); // the same point is no length
  const made = tool(s, { type: 'pick', pick: at(2) });
  assert.deepEqual(made.done, [at(0), at(2)]);
  assert.deepEqual(made.state, { on: true, first: null });
});

test('Esc drops the pending point, then the tool; a new model drops the point', () => {
  const pending: Tool = { on: true, first: at(0) };
  const dropped = tool(pending, { type: 'escape' }).state;
  assert.deepEqual(dropped, { on: true, first: null });
  assert.deepEqual(tool(dropped, { type: 'escape' }).state, IDLE);
  assert.deepEqual(tool(pending, { type: 'model' }).state, { on: true, first: null });
  assert.deepEqual(tool(pending, { type: 'toggle' }).state, IDLE);
});

const covers = (centre: { x: number; y: number }, p: { x: number; y: number }, w: number, h: number) =>
  Math.abs(p.x - centre.x) <= w / 2 && Math.abs(p.y - centre.y) <= h / 2;

test('a label sits off the middle of its line and never covers an end', () => {
  const size = { w: 100, h: 28 };
  const view = { w: 800, h: 600 };
  const long = placeLabel({ x: 100, y: 300 }, { x: 700, y: 300 }, size, view);
  assert.equal(long.x, 400);
  assert.ok(long.y <= 300);
  const cases = [
    [{ x: 400, y: 300 }, { x: 410, y: 300 }], // shorter than the label
    [{ x: 400, y: 300 }, { x: 400, y: 340 }], // upright
    [{ x: 5, y: 5 }, { x: 40, y: 8 }], // in the corner
    [{ x: 790, y: 590 }, { x: 790, y: 590 }] // a point
  ];
  for (const [a, b] of cases) {
    const p = placeLabel(a, b, size, view);
    assert.ok(!covers(p, a, size.w, size.h) && !covers(p, b, size.w, size.h), JSON.stringify([a, b, p]));
    assert.ok(p.x >= 50 && p.x <= 750 && p.y >= 14 && p.y <= 586, 'inside the view');
  }
});

test('a line with an end behind the camera is cut at the near plane', () => {
  const v = (x: number, z: number) => new THREE.Vector3(x, 0, z);
  assert.equal(clipNear(v(0, 1), v(1, 2), 0.1), null);
  const [a, b] = clipNear(v(0, -1.1), v(2, 0.9), 0.1)!;
  assert.equal(a.x, 0);
  assert.ok(Math.abs(b.z + 0.1) < 1e-9 && Math.abs(b.x - 1) < 1e-9);
});

test('a product file says which reconstruction it is of', () => {
  assert.equal(reconstructionOf('recce/reconstructions/rec-ab12/products/mesh.glb'), 'rec-ab12');
  assert.equal(reconstructionOf('mesh.glb'), null);
  assert.equal(reconstructionOf(null), null);
});

test('a distance given is a size, checked only when the Studio says so', () => {
  assert.ok(isMetric('from-reference') && isMetric('from-markers') && !isMetric('arbitrary'));
  assert.equal(scaleShort('from-reference'), 'From your distance');
  const measure = (state: string, checked: boolean) =>
    stamps({ kind: 'full', scale: { state: 'arbitrary' } }, { state, checked, statement: 'Said so.' }).find((s) => s.id === 'measure')!;
  assert.equal(measure('from-reference', false).verdict, 'unknown');
  assert.equal(measure('from-reference', true).verdict, 'pass');
  assert.equal(measure('metric-from-priors', true).verdict, 'pass');
  assert.equal(measure('arbitrary', false).verdict, 'fail');
});

test("the panel names whose the model's scale is, and says GPS's uncertainty in words", () => {
  const gps = { state: 'metric-from-priors', model_state: 'metric-from-priors', factor: 1, uncertainty: 0.006, gps: true };
  assert.equal(ownScale(gps), 'GPS');
  assert.equal(sizeMeta(gps), 'not checked');
  assert.equal(ownScale({ ...gps, gps: false }), "Phone's");
  assert.equal(sizeMeta({ ...gps, gps: false }), '± 1.2%');
  assert.equal(ownScale({ model_state: 'from-markers' }), "Markers'");
  assert.equal(ownScale({ model_state: 'metric' }), "Model's");
  // A distance the person trusts is the size in force: its uncertainty is not GPS's.
  assert.equal(sizeMeta({ ...gps, state: 'from-reference', uncertainty: 0.02 }), '± 4.0%');
  assert.equal(sizeMeta({ ...gps, factor: null, uncertainty: null }), 'unknown');
  assert.equal(sizeMeta({ ...gps, uncertainty: null }), '');
});

test('the list says what its ± covers, or why there is none', () => {
  assert.equal(lengthNote([]), '');
  assert.equal(lengthNote([{ length_m: null, uncertainty_m: null }]), '');
  assert.match(lengthNote([{ length_m: 1, uncertainty_m: 0.01 }]), /two clicks.*not in it/);
  assert.match(lengthNote([{ length_m: 1, uncertainty_m: null }]), /^No ±/);
});


test('what is typed after ± means what a shown ± means: two standard deviations', () => {
  assert.equal(sigmaOfTyped('0.005'), 0.0025);
  assert.equal(sigmaOfTyped(' 0,01 '), 0.005);
  assert.equal(sigmaOfTyped(''), undefined);
  assert.equal(sigmaOfTyped('0'), undefined);
  assert.equal(sigmaOfTyped('abc'), undefined);
});


test('a GPS model with a distance given and not trusted says where the ± comes from', () => {
  const bare = [{ length_m: 1, uncertainty_m: null }];
  const gps = { state: 'metric-from-priors', gps: true, trust: 'model' as const };
  assert.match(lengthNote(bare, gps), /^No ±: the distance you gave checks the GPS size\./);
  assert.match(lengthNote(bare, gps), /“Your distance” under “Which scale to use”/);
  assert.match(lengthNote(bare, { ...gps, trust: null }), /Give a distance you measured/);
  assert.match(lengthNote(bare, { ...gps, gps: false }), /Give a distance you measured/);
  assert.match(lengthNote([{ length_m: 1, uncertainty_m: 0.01 }], gps), /two clicks/);
});
