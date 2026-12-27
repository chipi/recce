import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fullMeshProduct, gridShown, uprightTurn } from '../src/lib/model.ts';

const mesh = { kind: 'mesh', file: 'products/mesh.glb', path: 'recce/r/products/mesh.glb' };
const textured = { kind: 'mesh_textured', file: 'products/mesh_textured.glb', path: 'recce/r/products/mesh_textured.glb' };

test('the textured mesh is shown when the Studio holds it', () => {
  assert.equal(fullMeshProduct([mesh, textured])?.kind, 'mesh_textured');
});

test('the plain mesh otherwise, and nothing without a path', () => {
  assert.equal(fullMeshProduct([mesh])?.kind, 'mesh');
  assert.equal(fullMeshProduct([mesh, { kind: 'mesh_textured', file: 'products/mesh_textured.glb' }])?.kind, 'mesh');
  assert.equal(fullMeshProduct([{ kind: 'mesh', file: 'products/mesh.glb' }]), null);
  assert.equal(fullMeshProduct(undefined), null);
});

// A camera's orientation from its axes in the world (columns: image right, image down, forward).
function quat(right: number[], down: number[], fwd: number[]) {
  const m = [[right[0], down[0], fwd[0]], [right[1], down[1], fwd[1]], [right[2], down[2], fwd[2]]];
  const w = Math.sqrt(Math.max(0, 1 + m[0][0] + m[1][1] + m[2][2])) / 2;
  const x = Math.sqrt(Math.max(0, 1 + m[0][0] - m[1][1] - m[2][2])) / 2 * Math.sign(m[2][1] - m[1][2] || 1);
  const y = Math.sqrt(Math.max(0, 1 - m[0][0] + m[1][1] - m[2][2])) / 2 * Math.sign(m[0][2] - m[2][0] || 1);
  const z = Math.sqrt(Math.max(0, 1 - m[0][0] - m[1][1] + m[2][2])) / 2 * Math.sign(m[1][0] - m[0][1] || 1);
  return { orientation: { x, y, z, w } };
}

test('a photograph turns upright the way the phone was held', () => {
  // Looking along +y with the world's up (+z) at the top of the image: as taken.
  assert.equal(uprightTurn(quat([1, 0, 0], [0, 0, -1], [0, 1, 0])), 0);
  // Up at the image's right: the phone was held upright, the sensor frame lies on its side.
  assert.equal(uprightTurn(quat([0, 0, 1], [1, 0, 0], [0, 1, 0])), 270);
  // Up at the image's left, and upside down.
  assert.equal(uprightTurn(quat([0, 0, -1], [-1, 0, 0], [0, 1, 0])), 90);
  assert.equal(uprightTurn(quat([-1, 0, 0], [0, 0, 1], [0, 1, 0])), 180);
  assert.equal(uprightTurn({ orientation: null }), 0);
});

test('a photograph that is already upright is never turned, whatever its pose says', () => {
  // A photo-only set has no gravity in the preview's frame: here the pose would turn it by 90.
  const sideways = { orientation: { x: 0, y: Math.SQRT1_2, z: 0, w: Math.SQRT1_2 } };
  assert.notEqual(uprightTurn(sideways), 0);
  assert.equal(uprightTurn({ ...sideways, upright: true }), 0);
});

test('the turn is the one the Studio computes for Library rows (the shared vectors)', () => {
  const cases = JSON.parse(readFileSync(new URL('../../../tests/fixtures/upright_turn.json', import.meta.url), 'utf8'));
  assert.ok(cases.length >= 8);
  for (const c of cases) assert.equal(uprightTurn(c), c.turn, c.case);
});

test('the floor grid is drawn only where the floor is known and no splat is shown, unless asked for', () => {
  assert.equal(gridShown(undefined, true, false), true);
  assert.equal(gridShown(undefined, false, false), false);
  assert.equal(gridShown(undefined, true, true), false);
  assert.equal(gridShown(true, false, true), true);
  assert.equal(gridShown(false, true, false), false);
});
