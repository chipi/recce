import { test } from 'node:test';
import assert from 'node:assert/strict';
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
  assert.equal(a.label, 'Try again: splat');
  assert.equal(a.failed, 'Splat failed: Brush failed (1)');
  const [dense] = additions(['mesh_textured', 'splat'], [x3], {}, true, [{ step: 'dense', error: 'no memory' }]);
  assert.equal(dense.failed, 'Points failed: no memory');
  assert.equal(additions(['points'], [mbp], {}, true)[0].failed, undefined);
});
