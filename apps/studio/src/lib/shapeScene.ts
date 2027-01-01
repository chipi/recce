// The surfaces of measured shapes in the 3D scene: the cells the service counted, a base sheet, a
// slope's triangle, a floor disc and the hatching over holes. Lines and labels are drawn over the
// view (live/ShapeLayer.svelte). Everything made here is disposed here.
import * as THREE from 'three';
import { tintCells, type Item, type V3 } from './shapeDrawing.ts';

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

function flatUv(corners: V3[], up: V3) {
  const normal = v(up).normalize();
  const origin = corners.reduce((sum, p) => sum.add(v(p)), new THREE.Vector3()).divideScalar(corners.length);
  const { e1, e2 } = axes(normal);
  return corners.map((p) => {
    const d = v(p).sub(origin);
    return new THREE.Vector2(d.dot(e1), d.dot(e2));
  });
}

/** The cells the service counted, each in the colour of the side of the base it stands. */
function tintOf(item: Extract<Item, { type: 'tint' }>, colours: ShapeColours): THREE.Mesh {
  const cells = tintCells(item.surface);
  const over = new THREE.Color(item.two ? colours.above : colours.area);
  const under = new THREE.Color(item.two ? colours.below : colours.area);
  const shades = new Float32Array(cells.positions.length);
  cells.above.forEach((above, i) => {
    const c = above ? over : under;
    for (let n = 0; n < 6; n += 1) shades.set([c.r, c.g, c.b], (i * 6 + n) * 3);
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(cells.positions, 3));
  geometry.setAttribute('color', new THREE.BufferAttribute(shades, 3));
  const material = new THREE.MeshBasicMaterial({
    vertexColors: true,
    transparent: true,
    opacity: 0.55,
    side: THREE.DoubleSide,
    depthWrite: false,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2
  });
  return new THREE.Mesh(geometry, material);
}

const see = (colour: string, opacity: number) => new THREE.MeshBasicMaterial({ color: colour, transparent: true, opacity, side: THREE.DoubleSide, depthWrite: false });

function sheetOf(corners: V3[], normal: V3): THREE.BufferGeometry {
  const faces = THREE.ShapeUtils.triangulateShape(flatUv(corners, normal), []);
  const geometry = new THREE.BufferGeometry().setFromPoints(corners.map(v));
  geometry.setIndex(faces.flat());
  return geometry;
}

export class ShapeScene {
  private group = new THREE.Group();

  constructor(parent: THREE.Object3D) {
    parent.add(this.group);
  }

  draw(items: Item[], colours: ShapeColours) {
    this.clear();
    for (const item of items) {
      if (item.type === 'tint') {
        this.add(tintOf(item, colours));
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
        const geometry = new THREE.BufferGeometry().setFromPoints(item.segments.flat().map(v));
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
      drawn.geometry.dispose();
      materials.add(drawn.material as THREE.Material);
    }
    for (const m of materials) m.dispose();
  }

  dispose() {
    this.clear();
    this.group.removeFromParent();
  }
}
