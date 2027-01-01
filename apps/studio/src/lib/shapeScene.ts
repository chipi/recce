// The surfaces of measured shapes in the 3D scene: the model's own surface coloured inside an
// outline, a base sheet, a slope's triangle, a floor disc and the hatching over holes. Lines and
// labels are drawn over the view (live/ShapeLayer.svelte). Everything made here is disposed here;
// the model's geometry is borrowed and never disposed.
import * as THREE from 'three';
import { nearestHit } from './raycast.ts';
import type { Item, V3 } from './shapeDrawing.ts';

export interface ShapeColours {
  above: string;
  below: string;
  area: string;
  sheet: string;
  hatch: string;
}

const v = (p: V3) => new THREE.Vector3(...p);

/** Two directions across a face, at right angles to `normal`. */
function axes(normal: THREE.Vector3) {
  const least = [Math.abs(normal.x), Math.abs(normal.y), Math.abs(normal.z)];
  const other = new THREE.Vector3().setComponent(least.indexOf(Math.min(...least)), 1);
  const e1 = other.cross(normal).normalize();
  return { e1, e2: new THREE.Vector3().crossVectors(normal, e1) };
}

function frameOf(corners: V3[], up: V3) {
  const normal = v(up).normalize();
  const origin = corners.reduce((sum, p) => sum.add(v(p)), new THREE.Vector3()).divideScalar(corners.length);
  const { e1, e2 } = axes(normal);
  const uv = corners.map((p) => {
    const d = v(p).sub(origin);
    return new THREE.Vector2(d.dot(e1), d.dot(e2));
  });
  const band = Math.max(...corners.map((p) => v(p).distanceTo(origin)));
  return { origin, normal, e1, e2, uv, band };
}

function inside(corners: V3[], up: V3, two: boolean, colours: ShapeColours): THREE.ShaderMaterial {
  const f = frameOf(corners, up);
  return new THREE.ShaderMaterial({
    defines: { CORNERS: corners.length },
    uniforms: {
      corners: { value: f.uv },
      origin: { value: f.origin },
      e1: { value: f.e1 },
      e2: { value: f.e2 },
      up: { value: f.normal },
      band: { value: f.band },
      over: { value: new THREE.Color(two ? colours.above : colours.area) },
      under: { value: new THREE.Color(two ? colours.below : colours.area) }
    },
    vertexShader: `
      varying vec3 place;
      void main() {
        vec4 world = modelMatrix * vec4(position, 1.0);
        place = world.xyz;
        gl_Position = projectionMatrix * viewMatrix * world;
      }`,
    fragmentShader: `
      uniform vec2 corners[CORNERS];
      uniform vec3 origin, e1, e2, up, over, under;
      uniform float band;
      varying vec3 place;
      void main() {
        vec3 d = place - origin;
        float high = dot(d, up);
        if (abs(high) > band) discard;
        vec2 p = vec2(dot(d, e1), dot(d, e2));
        bool within = false;
        for (int i = 0; i < CORNERS; i++) {
          vec2 a = corners[i];
          vec2 b = corners[i == 0 ? CORNERS - 1 : i - 1];
          if ((a.y > p.y) != (b.y > p.y) && p.x < (b.x - a.x) * (p.y - a.y) / (b.y - a.y) + a.x) within = !within;
        }
        if (!within) discard;
        gl_FragColor = vec4(high >= 0.0 ? over : under, 0.55);
        #include <colorspace_fragment>
      }`,
    transparent: true,
    depthWrite: false,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2
  });
}

const see = (colour: string, opacity: number) => new THREE.MeshBasicMaterial({ color: colour, transparent: true, opacity, side: THREE.DoubleSide, depthWrite: false });

function sheetOf(corners: V3[], normal: V3): THREE.BufferGeometry {
  const f = frameOf(corners, normal);
  const faces = THREE.ShapeUtils.triangulateShape(f.uv.map((p) => p.clone()), []);
  const geometry = new THREE.BufferGeometry().setFromPoints(corners.map(v));
  geometry.setIndex(faces.flat());
  return geometry;
}

/** The hatching raised to the surface beside each hole, so that it lies over the hole as seen. */
function lifted(item: Extract<Item, { type: 'hatch' }>, model: THREE.Object3D | null): THREE.Vector3[] {
  const up = v(item.up).normalize();
  const far = 1e4;
  const ray = new THREE.Raycaster();
  const height = (p: V3) => {
    if (!model) return null;
    ray.set(v(p).addScaledVector(up, far), up.clone().negate());
    const hit = nearestHit(ray, model);
    return hit ? far - hit.distance : null;
  };
  return item.runs.flatMap((run) => {
    const found = run.rim.map(height).filter((h) => h !== null);
    const lift = found.length ? Math.max(...found) : 0;
    return run.segments.flatMap(([a, b]) => [v(a).addScaledVector(up, lift), v(b).addScaledVector(up, lift)]);
  });
}

export class ShapeScene {
  private group = new THREE.Group();

  constructor(parent: THREE.Object3D) {
    parent.add(this.group);
  }

  draw(items: Item[], model: THREE.Object3D | null, colours: ShapeColours) {
    this.clear();
    model?.updateMatrixWorld(true);
    for (const item of items) {
      if (item.type === 'tint' && item.corners.length >= 3) {
        const material = inside(item.corners, item.up, item.two, colours);
        model?.traverse((o) => {
          const drawn = o as THREE.Mesh;
          if (!drawn.isMesh) return;
          const over = new THREE.Mesh(drawn.geometry, material);
          over.matrixAutoUpdate = false;
          over.matrix.copy(drawn.matrixWorld);
          over.userData.borrowed = true;
          over.renderOrder = 2;
          this.group.add(over);
        });
        // A model gone meanwhile leaves the material with nothing to hold it.
        if (!model) material.dispose();
      } else if (item.type === 'sheet' && item.corners.length >= 3) {
        this.add(new THREE.Mesh(sheetOf(item.corners, item.normal), see(colours.sheet, 0.4)));
      } else if (item.type === 'triangle' && item.corners.length >= 3) {
        const mesh = new THREE.Mesh(new THREE.BufferGeometry().setFromPoints(item.corners.map(v)), see(colours.area, 0.5));
        // A slope's triangle lies in the ground it was clicked on, and is seen through it.
        (mesh.material as THREE.Material).depthTest = false;
        this.add(mesh);
      } else if (item.type === 'disc') {
        const mesh = new THREE.Mesh(new THREE.CircleGeometry(item.radius, 48), see(colours.sheet, 0.35));
        mesh.position.copy(v(item.at));
        mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), v(item.up).normalize());
        this.add(mesh);
      } else if (item.type === 'hatch') {
        const geometry = new THREE.BufferGeometry().setFromPoints(lifted(item, model));
        const material = new THREE.LineBasicMaterial({ color: colours.hatch, depthTest: false, transparent: true });
        this.add(new THREE.LineSegments(geometry, material));
      }
    }
  }

  private add(object: THREE.Object3D) {
    object.renderOrder = 3;
    this.group.add(object);
  }

  clear() {
    const materials = new Set<THREE.Material>();
    for (const child of [...this.group.children]) {
      const drawn = child as THREE.Mesh;
      this.group.remove(child);
      if (!child.userData.borrowed) drawn.geometry.dispose();
      materials.add(drawn.material as THREE.Material);
    }
    for (const m of materials) m.dispose();
  }

  dispose() {
    this.clear();
    this.group.removeFromParent();
  }
}
