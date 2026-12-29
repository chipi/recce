import { test } from 'node:test';
import assert from 'node:assert/strict';
import { copyStep, distinct, makingCopy, productStep, progressText, readBytes, toDraw, type Product } from '../src/lib/products.ts';

const product = (kind: string) => ({ kind, path: `rec/${kind}` }) as Product;
const splatAndMesh = [product('splat'), product('mesh')];

test('the mesh beneath is loaded first, and nothing is pressed until something is drawn', () => {
  const got = productStep(splatAndMesh, null, null);
  assert.equal(got.drawn, null);
  assert.equal(got.wanted?.kind, 'splat');
  assert.equal(got.load?.kind, 'mesh');
});

test('with the mesh drawn it is the pressed one, and the splat is still to load', () => {
  const got = productStep(splatAndMesh, null, 'rec/mesh');
  assert.equal(got.drawn, 'mesh');
  assert.equal(got.load?.kind, 'splat');
  assert.equal(productStep(splatAndMesh, null, 'rec/splat').load, null);
});

test("the person's choice stands while the pass holds it; a textured mesh needs no second load", () => {
  assert.equal(productStep(splatAndMesh, 'mesh', 'rec/mesh').load, null);
  const all = [product('mesh_textured'), product('splat'), product('mesh')];
  assert.equal(productStep(all, null, null).load?.kind, 'mesh_textured');
  assert.equal(productStep(all, null, 'rec/mesh_textured').load, null);
  assert.equal(productStep(all, 'mesh_dense', 'rec/mesh_textured').wanted?.kind, 'mesh_textured');
});

test('a pass with no plain or textured mesh loads what it has; another pass starts over', () => {
  assert.equal(productStep([product('splat')], null, null).load?.kind, 'splat');
  assert.equal(productStep(splatAndMesh, null, 'older/splat').drawn, null);
  assert.equal(productStep([], null, null).load, null);
});

test('the progress of a download in words', () => {
  assert.equal(progressText('splat', 120_400_000, 387_000_000), 'Loading the splat · 120 of 387 MB');
  assert.equal(progressText('textured mesh', 5_000_000, null), 'Loading the textured mesh · 5 MB');
  assert.equal(progressText('splat', 0, null), 'Loading the splat');
});

test('a response is read whole, telling how far it is', async () => {
  const body = () => new ReadableStream<Uint8Array>({ start(c) { c.enqueue(new Uint8Array([1, 2])); c.enqueue(new Uint8Array([3])); c.close(); } });
  for (const headers of [{ 'content-length': '3' }, {}, { 'content-length': '2' }] as Record<string, string>[]) {
    const seen: [number, number | null][] = [];
    const got = await readBytes(new Response(body(), { headers }), (n, of) => seen.push([n, of]));
    assert.deepEqual([...new Uint8Array(got)], [1, 2, 3]);
    assert.equal(seen.at(-1)?.[0], 3);
  }
});

test('the dense points are a product like another: the mesh goes in first, then the points', () => {
  const held = [product('mesh_textured'), product('points')];
  assert.equal(productStep(held, 'points', null).load?.kind, 'mesh_textured');
  assert.equal(productStep(held, 'points', 'rec/mesh_textured').load?.kind, 'points');
  assert.equal(productStep(held, 'points', 'rec/points').drawn, 'points');
});

test('one file under two product names is offered and loaded once', () => {
  const listed = [product('mesh_dense'), { ...product('mesh'), same_as: 'mesh_dense' }];
  const shown = distinct(listed);
  assert.deepEqual(shown.map((p) => p.kind), ['mesh_dense']);
  const first = productStep(shown, null, null);
  assert.equal(first.load?.kind, 'mesh_dense');
  assert.equal(productStep(shown, null, 'rec/mesh_dense').load, null);
  // Without the file it stands for, it is all there is.
  assert.deepEqual(distinct([listed[1]]).map((p) => p.kind), ['mesh']);
});

const dense = { kind: 'mesh_dense', path: 'rec/mesh_dense.glb', view_path: 'rec/mesh_dense_view.glb', bytes: 461_000_000 };

test('a mesh is drawn from its viewing copy until the full one is asked for', () => {
  const light = toDraw(dense, null);
  assert.equal(light.path, dense.view_path);
  assert.deepEqual(light.detail, { light: dense.view_path, full: dense.path, bytes: dense.bytes });
  assert.equal(toDraw(dense, 'mesh_dense').path, dense.path);
  assert.equal(toDraw(dense, 'mesh').path, dense.view_path);
});

test('a product without a copy, and a thinned cloud, have no full detail to ask for', () => {
  assert.deepEqual(toDraw({ kind: 'mesh_dense', path: 'rec/m' }, 'mesh_dense'), { kind: 'mesh_dense', path: 'rec/m' });
  assert.deepEqual(toDraw({ kind: 'points', path: 'rec/p', view_path: 'rec/pv' }, 'points'), { kind: 'points', path: 'rec/pv' });
});

test('asking for the other detail loads it, and the product stays the one drawn', () => {
  const full = productStep([toDraw(dense, 'mesh_dense')], 'mesh_dense', dense.view_path);
  assert.equal(full.drawn, 'mesh_dense');
  assert.equal(full.load?.path, dense.path);
  assert.equal(productStep([toDraw(dense, 'mesh_dense')], 'mesh_dense', dense.path).load, null);
  const back = productStep([toDraw(dense, null)], 'mesh_dense', dense.path);
  assert.equal(back.drawn, 'mesh_dense');
  assert.equal(back.load?.path, dense.view_path);
});

const unmade = { kind: 'mesh_dense', path: 'rec/mesh_dense.glb', view_making: true, bytes: 461_000_000 };

test('a mesh whose copy is being made is not loaded until the full one is asked for', () => {
  const held = toDraw(unmade, null);
  assert.equal(held.making, true);
  const step = productStep([held], null, null);
  assert.equal(step.wanted?.kind, 'mesh_dense');
  assert.equal(step.load, null);
  assert.equal(productStep([toDraw(unmade, 'mesh_dense')], 'mesh_dense', null).load?.path, unmade.path);
  // Another mesh of the pass is drawn meanwhile.
  assert.equal(productStep([held, product('mesh')], null, null).load?.kind, 'mesh');
});

test('once the copy is there it is loaded, and a full mesh asked for stays', () => {
  const ready = { ...dense, view_making: undefined };
  assert.equal(productStep([toDraw(ready, null)], null, null).load?.path, dense.view_path);
  assert.equal(productStep([toDraw(ready, 'mesh_dense')], 'mesh_dense', dense.path).load, null);
  // It could not be made: the full file, as before.
  assert.equal(productStep([toDraw({ kind: 'mesh_dense', path: 'rec/m' }, null)], null, null).load?.path, 'rec/m');
});

test('a datasheet asked again is taken once the copy is settled, for the same pass', () => {
  const shown = { products: [unmade] };
  assert.equal(makingCopy(shown), true);
  assert.equal(makingCopy(null), false);
  assert.equal(copyStep(shown, { products: [unmade] }), 'wait');
  assert.equal(copyStep(shown, { products: [dense] }), 'take');
  assert.equal(copyStep(shown, { products: [{ kind: 'mesh_dense', path: 'other/m' }] }), 'reload');
});
