import { test } from 'node:test';
import assert from 'node:assert/strict';
import { pictureOf } from '../src/lib/productIcons.ts';
import { PIPELINE } from '../src/lib/nodeTable.ts';
import { productChips } from '../src/lib/passes.ts';
import { additions } from '../src/lib/additions.ts';
import type { ProductStep } from '../src/lib/placement.ts';

const STEPS: ProductStep[] = ['fused', 'textured', 'dense', 'splat'];

test('the four products keep their pictures', () => {
  assert.deepEqual(STEPS.map(pictureOf), ['cube', 'cubeFocus', 'mountains', 'sparkle']);
  const chips = productChips(STEPS.map((step) => ({ step, state: 'made' })));
  assert.deepEqual(chips.map((c) => pictureOf(c.step)), ['cube', 'cubeFocus', 'mountains', 'sparkle']);
});

test('every kind the datasheet names and every stage of the pipeline has a picture', () => {
  for (const kind of ['mesh', 'mesh_ply', 'mesh_textured', 'mesh_dense', 'points', 'splat', 'cameras', 'datasheet'])
    assert.notEqual(pictureOf(kind), 'plain', kind);
  for (const p of PIPELINE) assert.notEqual(pictureOf(p.stage), 'plain', p.stage);
});

test('a stage and what it makes share a picture', () => {
  const pairs = [['mesh/tsdf', 'mesh'], ['mesh/textured', 'mesh_textured'], ['sfm/colmap', 'cameras'], ['mesh/openmvs', 'mesh_dense'], ['splat/brush', 'splat'], ['datasheet/full', 'datasheet']];
  for (const [stage, kind] of pairs) assert.equal(pictureOf(stage), pictureOf(kind), stage);
});

test('an unknown name gets the plain picture', () => {
  for (const name of ['sfm/tum', 'mesh_obj', '', 'toString', '__proto__']) assert.equal(pictureOf(name), 'plain', name);
});

test('an addition names the product its words name', () => {
  assert.deepEqual(additions([], null, {}, true).map((a) => a.product), ['mesh_dense', 'splat']);
  const lost = (step: string) => additions([], null, {}, true, [{ step, error: 'x' }]).find((a) => a.failed)?.product;
  assert.deepEqual(['fused', 'textured', 'dense', 'splat'].map(lost), ['fused', 'textured', 'dense', 'splat']);
});

test('every step of a workflow has a picture of its own', () => {
  // The steps of src/recon/workflows.py that no stage runs, and `range`, whose stage is not built.
  const steps = ['photos', 'video', 'phone', 'develop', 'frames', 'groups', 'preview', 'scale', 'range', 'share', 'print'];
  const pictures = steps.map(pictureOf);
  assert.ok(!pictures.includes('plain'));
  assert.equal(new Set(pictures).size, steps.length);
});
