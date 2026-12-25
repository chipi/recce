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
