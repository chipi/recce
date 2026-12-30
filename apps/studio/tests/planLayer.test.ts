import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { PlanLayer } from '../src/lib/planLayer.ts';

/** A rough surface as the engine writes it (recon.rough): one triangle. */
function ply(vertices: { views: number; angle: number }[]) {
  const head = `ply\nformat binary_little_endian 1.0\nelement vertex ${vertices.length}\nproperty float x\nproperty float y\nproperty float z\n` +
    'property uchar red\nproperty uchar green\nproperty uchar blue\nproperty uchar views\nproperty uchar angle\nproperty ushort photo\n' +
    'element face 1\nproperty list uchar int vertex_indices\nend_header\n';
  const body = new DataView(new ArrayBuffer(vertices.length * 19 + 13));
  vertices.forEach((v, i) => {
    const at = i * 19;
    body.setFloat32(at, i, true);
    body.setFloat32(at + 8, i, true);
    [128, 128, 128, v.views, v.angle].forEach((b, n) => body.setUint8(at + 12 + n, b));
  });
  body.setUint8(vertices.length * 19, 3);
  [0, 1, 2].forEach((v, n) => body.setInt32(vertices.length * 19 + 1 + n * 4, v, true));
  return new Uint8Array([...new TextEncoder().encode(head), ...new Uint8Array(body.buffer)]).buffer;
}

test('only the weak parts of the rough surface are tinted, towards amber and not all the way', () => {
  const layer = new PlanLayer();
  layer.setRough(ply([{ views: 2, angle: 40 }, { views: 9, angle: 40 }, { views: 9, angle: 3 }]), { few_views: 4, narrow_deg: 10 });
  const colour = layer.rough!.geometry.getAttribute('color');
  const grey = colour.getX(1);
  assert.equal(colour.getZ(1), grey, 'a well seen part keeps its own colour');
  for (const weak of [0, 2]) {
    assert.ok(colour.getX(weak) > grey && colour.getX(weak) < 1, 'redder, and still its own');
    assert.ok(colour.getZ(weak) < grey && colour.getZ(weak) > 0, 'less blue, and still its own');
    assert.ok(colour.getX(weak) > colour.getY(weak) && colour.getY(weak) > colour.getZ(weak));
  }
  // Tinted again for another theme, not on top of the last tint.
  const once = [colour.getX(0), colour.getY(0), colour.getZ(0)];
  layer.setColours({ weak: '#ffb000', stand: '#5ee0a0', photo: '#7cc4ff', seen: '#ffffff' });
  assert.deepEqual([colour.getX(0), colour.getY(0), colour.getZ(0)], once);
  layer.dispose();
});
