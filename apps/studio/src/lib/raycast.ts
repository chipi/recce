// Picking on a mesh of a million triangles. three.js tries every one of them (about 100 ms on a
// dense pass); here they are binned once into a loose grid and a ray tries only the triangles of
// the cells whose boxes it crosses.
import * as THREE from 'three';

/** Triangles a cell holds on average. */
const PER_CELL = 64;

export interface Hit {
  distance: number;
  point: THREE.Vector3;
  corners: THREE.Vector3[];
}

type Positions = THREE.BufferAttribute | THREE.InterleavedBufferAttribute;

export class Bins {
  readonly triangles: number;
  /** Triangles tried by the last `nearest`. */
  tested = 0;
  private readonly xyz: Float32Array;
  private readonly corners: Uint32Array;
  private readonly order: Uint32Array;
  private readonly start: Uint32Array;
  private readonly boxes: Float32Array;

  constructor(positions: Positions, index: THREE.BufferAttribute | null) {
    const xyz = new Float32Array(positions.count * 3);
    for (let i = 0; i < positions.count; i += 1) xyz.set([positions.getX(i), positions.getY(i), positions.getZ(i)], i * 3);
    const n = Math.floor((index ? index.count : positions.count) / 3);
    const corners = new Uint32Array(n * 3);
    for (let i = 0; i < n * 3; i += 1) corners[i] = index ? index.getX(i) : i;

    const low = [Infinity, Infinity, Infinity];
    const high = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < xyz.length; i += 1) {
      const a = i % 3;
      if (xyz[i] < low[a]) low[a] = xyz[i];
      if (xyz[i] > high[a]) high[a] = xyz[i];
    }
    // As many cells a side as the side's share of the box: a flat model gets a flat grid.
    const span = [0, 1, 2].map((a) => Math.max(high[a] - low[a], 1e-9));
    const longest = Math.max(...span);
    const sides = span.map((s) => Math.max(s, longest / 32));
    const cell = Math.cbrt((sides[0] * sides[1] * sides[2]) / Math.max(1, n / PER_CELL));
    const count = span.map((s) => Math.min(128, Math.max(1, Math.ceil(s / cell))));
    const cells = count[0] * count[1] * count[2];

    const of = new Uint32Array(n);
    const start = new Uint32Array(cells + 1);
    const boxes = new Float32Array(cells * 6);
    for (let c = 0; c < cells; c += 1) boxes.set([Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity], c * 6);
    for (let t = 0; t < n; t += 1) {
      const [i, j, k] = [corners[t * 3] * 3, corners[t * 3 + 1] * 3, corners[t * 3 + 2] * 3];
      let c = 0;
      for (let a = 2; a >= 0; a -= 1) {
        const mid = (xyz[i + a] + xyz[j + a] + xyz[k + a]) / 3;
        c = c * count[a] + Math.min(count[a] - 1, Math.floor(((mid - low[a]) / span[a]) * count[a]));
      }
      of[t] = c;
      start[c + 1] += 1;
      // The box holds the triangles whole, so a ray that misses it misses them.
      for (let a = 0; a < 3; a += 1) {
        boxes[c * 6 + a] = Math.min(boxes[c * 6 + a], xyz[i + a], xyz[j + a], xyz[k + a]);
        boxes[c * 6 + 3 + a] = Math.max(boxes[c * 6 + 3 + a], xyz[i + a], xyz[j + a], xyz[k + a]);
      }
    }
    for (let c = 0; c < cells; c += 1) start[c + 1] += start[c];
    const order = new Uint32Array(n);
    const next = start.slice(0, cells);
    for (let t = 0; t < n; t += 1) order[next[of[t]]++] = t;

    this.triangles = n;
    this.xyz = xyz;
    this.corners = corners;
    this.order = order;
    this.start = start;
    this.boxes = boxes;
  }

  /** The nearest triangle a ray in the mesh's own space meets, drawn on `side`. */
  nearest(ray: THREE.Ray, side: THREE.Side): Hit | null {
    const { origin, direction } = ray;
    const o = [origin.x, origin.y, origin.z];
    const inv = [1 / direction.x, 1 / direction.y, 1 / direction.z];
    const crossed: [number, number][] = [];
    const b = this.boxes;
    for (let c = 0; c < this.start.length - 1; c += 1) {
      if (this.start[c] === this.start[c + 1]) continue;
      let enter = 0;
      let leave = Infinity;
      for (let a = 0; a < 3; a += 1) {
        const p = (b[c * 6 + a] - o[a]) * inv[a];
        const q = (b[c * 6 + 3 + a] - o[a]) * inv[a];
        // NaN (a flat box met edge on) leaves the interval as it is.
        if (p < q) {
          if (p > enter) enter = p;
          if (q < leave) leave = q;
        } else {
          if (q > enter) enter = q;
          if (p < leave) leave = p;
        }
      }
      if (enter <= leave * (1 + 1e-6) + 1e-9) crossed.push([enter, c]);
    }
    crossed.sort((x, y) => x[0] - y[0]);

    const corner = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
    const point = new THREE.Vector3();
    let best: Hit | null = null;
    this.tested = 0;
    for (const [enter, c] of crossed) {
      if (best && enter > best.distance) break;
      for (let at = this.start[c]; at < this.start[c + 1]; at += 1) {
        const t = this.order[at];
        for (let v = 0; v < 3; v += 1) corner[v].fromArray(this.xyz, this.corners[t * 3 + v] * 3);
        this.tested += 1;
        const [p, q, r] = corner;
        const met = side === THREE.BackSide ? ray.intersectTriangle(r, q, p, true, point) : ray.intersectTriangle(p, q, r, side === THREE.FrontSide, point);
        if (!met) continue;
        const distance = origin.distanceTo(point);
        if (!best || distance < best.distance) best = { distance, point: point.clone(), corners: corner.map((v) => v.clone()) };
      }
    }
    return best;
  }
}

const made = new WeakMap<THREE.BufferGeometry, Bins>();

function binsOf(geometry: THREE.BufferGeometry): Bins {
  let found = made.get(geometry);
  if (!found) made.set(geometry, (found = new Bins(geometry.getAttribute('position'), geometry.index)));
  return found;
}

const meshesOf = (root: THREE.Object3D) => {
  const out: THREE.Mesh[] = [];
  root.traverse((o) => {
    if ((o as THREE.Mesh).isMesh && (o as THREE.Mesh).geometry.getAttribute('position')) out.push(o as THREE.Mesh);
  });
  return out;
};

/** Bins a model's triangles ahead of the first pick on it. */
export function prepare(root: THREE.Object3D) {
  for (const mesh of meshesOf(root)) binsOf(mesh.geometry);
}

/** The nearest triangle of `root` under the ray, in world space; its matrices are up to date. */
export function nearestHit(ray: THREE.Raycaster, root: THREE.Object3D): Hit | null {
  let best: Hit | null = null;
  const local = new THREE.Ray();
  for (const mesh of meshesOf(root)) {
    local.copy(ray.ray).applyMatrix4(mesh.matrixWorld.clone().invert());
    const material = Array.isArray(mesh.material) ? mesh.material[0] : mesh.material;
    const hit = binsOf(mesh.geometry).nearest(local, material.side);
    if (!hit) continue;
    const point = hit.point.applyMatrix4(mesh.matrixWorld);
    const distance = ray.ray.origin.distanceTo(point);
    if (distance < ray.near || distance > ray.far || (best && distance >= best.distance)) continue;
    best = { distance, point, corners: hit.corners.map((v) => v.applyMatrix4(mesh.matrixWorld)) };
  }
  return best;
}
