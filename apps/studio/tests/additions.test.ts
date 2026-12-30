import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { additions } from '../src/lib/additions.ts';
import type { RenderNode } from '../src/lib/api.ts';

const node = (name: string, stages: string[], state = 'idle', behind: string[] = []) =>
  ({ name, stages, state, behind }) as unknown as RenderNode;
const x3 = node('x3', ['mesh/openmvs']);
const mbp = node('mbp', ['splat/brush']);
const steps = (got: ReturnType<typeof additions>) => got.map((a) => a.step);

test('only what the pass lacks is offered', () => {
  assert.deepEqual(steps(additions(['mesh_dense', 'points'], [x3, mbp], {}, true)), ['splat']);
  assert.deepEqual(steps(additions(['mesh_textured'], [x3, mbp], {}, true)), ['dense', 'splat']);
  assert.deepEqual(steps(additions(['points', 'splat'], [x3, mbp], {}, true)), []);
});

test('a node that can is named; none, offline, behind or not the named one says why', () => {
  const [a] = additions(['points'], [mbp], {}, true);
  assert.equal(a.reason, null);
  assert.equal(a.confirm, "Train a splat from this pass's cameras · runs on mbp");
  const no = 'No render node here can train a splat';
  for (const nodes of [[x3], [node('mbp', ['splat/brush'], 'offline')], [node('mbp', ['splat/brush'], 'idle', ['splat/brush'])]])
    assert.equal(additions(['points'], nodes, {}, true)[0].reason, no);
  assert.equal(additions(['points'], [mbp], { splat: ['dgx'] }, true)[0].reason, no);
  assert.equal(additions(['points'], null, {}, true)[0].reason, null);
});

test('a pass without solved cameras says they are solved first; points need the mesh step', () => {
  assert.match(additions(['points'], [mbp], {}, false)[0].confirm, /^Solve the cameras/);
  assert.match(additions(['splat'], [x3], {}, true)[0].confirm, /dense mesh step runs again/);
});

test('a product that failed in the last pass is offered again with its error', () => {
  const [a] = additions(['mesh_textured', 'points'], [x3, mbp], {}, true, [{ step: 'splat', error: 'Brush failed (1)' }]);
  assert.equal(a.step, 'splat');
  assert.equal(a.label, 'Make the splat again');
  assert.equal(a.failed, 'Splat failed: Brush failed (1)');
  const [dense] = additions(['mesh_textured', 'splat'], [x3], {}, true, [{ step: 'dense', error: 'no memory' }]);
  assert.equal(dense.failed, 'Dense mesh failed: no memory');
  assert.equal(additions(['points'], [mbp], {}, true)[0].failed, undefined);
});

test('a failed mesh or texture is made again by one addition; an earlier one shown is offered too', () => {
  const x = node('x', ['mesh/tsdf']);
  const [m] = additions(['points', 'splat'], [x], {}, true, [{ step: 'fused', error: 'no memory' }, { step: 'textured', error: 'there is no fused mesh' }]);
  assert.deepEqual([m.step, m.label, m.failed, m.reason], ['fused', 'Make the mesh again', 'Mesh failed: no memory', null]);
  const [t] = additions(['mesh', 'points', 'splat'], [x], {}, true, [{ step: 'textured', error: 'broke' }]);
  assert.deepEqual([t.step, t.label], ['fused', 'Make the textured mesh again']);
  const [d] = additions(['points', 'mesh_dense', 'splat'], [x3], {}, true, [{ step: 'dense', error: 'no memory' }]);
  assert.equal(d.label, 'Make the dense mesh again');
});

test('a pass of cameras alone is offered the dense mesh by its name', () => {
  const [dense, splat] = additions([], [x3, mbp], {}, true);
  assert.deepEqual([dense.step, dense.label, dense.product, splat.label], ['dense', 'Dense mesh', 'mesh_dense', 'Splat']);
  assert.equal(dense.confirm, 'Build the dense mesh and point cloud from the photographs · runs on x3');
  assert.equal(additions(['splat'], [x3], {}, true)[0].label, 'Points');
  assert.equal(additions(['mesh_textured'], [x3], {}, true)[0].label, 'Points');
});

// The Studio decides the same for a phone (recon.service.phone_passes): both read these cases.
const shared = JSON.parse(readFileSync(new URL('../../../tests/fixtures/additions.json', import.meta.url), 'utf8'));
for (const c of shared)
  test(`as a phone is offered it: ${c.name}`, () => {
    assert.deepEqual(additions(c.kinds, c.nodes, c.named, c.solved, c.failed), c.offers);
  });
