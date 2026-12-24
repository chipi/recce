import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fullMeshProduct } from '../src/lib/model.ts';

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
