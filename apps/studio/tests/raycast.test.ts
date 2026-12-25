import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { Bins, nearestHit } from '../src/lib/raycast.ts';

/** A bumpy sheet of 2 * n * n triangles. */
function sheet(n: number, side: THREE.Side = THREE.FrontSide) {
  const geometry = new THREE.PlaneGeometry(10, 10, n, n);
  const pos = geometry.getAttribute('position');
  for (let i = 0; i < pos.count; i += 1) pos.setZ(i, Math.sin(pos.getX(i) * 3) * Math.cos(pos.getY(i) * 2));
  return new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ side }));
}

function rays(count: number) {
  let s = 7;
  const next = () => ((s = (s * 16807) % 2147483647) / 2147483647) * 12 - 6;
  return Array.from({ length: count }, () => {
    const from = new THREE.Vector3(next(), next(), next() * 1.5);
    const to = new THREE.Vector3(next() / 2, next() / 2, 0);
    return new THREE.Raycaster(from, to.sub(from).normalize());
  });
}

test('the nearest triangle is the one three finds, from either side and under a turned parent', () => {
  for (const side of [THREE.FrontSide, THREE.BackSide, THREE.DoubleSide]) {
    const root = new THREE.Group();
    root.position.set(0.5, -1, 0.25);
    root.rotation.set(0.3, -0.2, 1);
    root.scale.setScalar(0.8);
    root.add(sheet(60, side));
    root.updateMatrixWorld(true);
    let hits = 0;
    for (const ray of rays(120)) {
      const want = ray.intersectObject(root, true)[0];
      const got = nearestHit(ray, root);
      assert.equal(!!got, !!want);
      if (!got || !want) continue;
      hits += 1;
      assert.ok(Math.abs(got.distance - want.distance) < 1e-6, `${got.distance} ${want.distance}`);
      assert.ok(got.point.distanceTo(want.point) < 1e-6);
      assert.equal(got.corners.length, 3);
    }
    assert.ok(hits > 20, `${hits} hits`);
  }
});

test('a pick looks at a small part of a mesh of a million triangles', () => {
  const mesh = sheet(708);
  mesh.updateMatrixWorld(true);
  const pos = mesh.geometry.getAttribute('position');
  const bins = new Bins(pos, mesh.geometry.index);
  const down = new THREE.Ray(new THREE.Vector3(1.2, -0.7, 5), new THREE.Vector3(0, 0, -1));
  assert.ok(bins.nearest(down, THREE.FrontSide));
  assert.ok(bins.triangles > 1_000_000);
  assert.ok(bins.tested < bins.triangles * 0.01, `${bins.tested} of ${bins.triangles}`);
});
