// Two passes' models in one renderer with one camera: both are held and one is drawn, so that a
// flip from A to B moves nothing on screen but the model.
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { disposeObject, modelBox, parseCloud, parseGlb } from './scene.ts';
import { fitDistance, viewDirection, FROM, type Shot } from './sceneFit.ts';
import type { PassCamera } from './pass.ts';
import { fitMatrix, type Alignment, type CompareKind, type Side } from './compare.ts';

const FOV = 50;
const SIDES: Side[] = ['a', 'b'];

interface Pose {
  position: THREE.Vector3;
  target: THREE.Vector3;
  near: number;
  far: number;
}

/** A glTF texture is an ImageBitmap, which holds its pixels until it is closed. */
function free(object: THREE.Object3D) {
  object.traverse((o) => {
    const material = (o as THREE.Mesh).material as THREE.MeshBasicMaterial | undefined;
    (material?.map?.image as ImageBitmap | undefined)?.close?.();
  });
  disposeObject(object);
}

export class CompareScene {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(FOV, 1, 0.01, 2000);
  private controls: OrbitControls;
  private groups: Record<Side, THREE.Group> = { a: new THREE.Group(), b: new THREE.Group() };
  private side: Side = 'a';
  /** Both models are in A's frame, so one camera pose holds for both. */
  private lined = false;
  private framed = false;
  /** Each pass's photographs, in its own frame, and whether that frame's up is known. */
  private taken: Partial<Record<Side, { shots: Shot[]; upKnown: boolean }>> = {};
  /** Without a fit, each model keeps its own view. */
  private poses: Partial<Record<Side, Pose>> = {};
  private raf = 0;
  private ro: ResizeObserver;
  private dirty = true;
  private disposed = false;

  constructor(
    private host: HTMLElement,
    private surface: string
  ) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setClearColor(0x000000, 0);
    host.appendChild(this.renderer.domElement);
    this.groups.b.visible = false;
    this.scene.add(this.groups.a, this.groups.b, new THREE.AmbientLight(0xffffff, 1.0));
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(3, -3, 2.5);
    this.controls = this.makeControls();
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.resize();
    const loop = () => {
      this.raf = requestAnimationFrame(loop);
      // Drawn only when something changed: the page's own view runs behind this one.
      if (!this.controls.update() && !this.dirty) return;
      this.dirty = false;
      this.renderer.render(this.scene, this.camera);
    };
    loop();
  }

  private makeControls() {
    const controls = new OrbitControls(this.camera, this.renderer.domElement);
    controls.enableDamping = true;
    controls.zoomToCursor = true;
    controls.addEventListener('change', () => (this.dirty = true));
    return controls;
  }

  private resize() {
    const w = this.host.clientWidth || 1;
    const h = this.host.clientHeight || 1;
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = '100%';
    this.renderer.domElement.style.height = '100%';
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.dirty = true;
  }

  /** Puts B into A's frame; without a fit each model stays in its own. Before the first model. */
  setFrame(fit: Alignment['fit'], up: number[] | null) {
    this.lined = !!fit;
    this.framed = false;
    this.poses = {};
    const b = this.groups.b;
    b.matrixAutoUpdate = false;
    b.matrix.identity();
    if (fit) b.matrix.set(...(fitMatrix(fit) as Parameters<THREE.Matrix4['set']>));
    b.matrixWorldNeedsUpdate = true;
    if (!up) return;
    // OrbitControls reads the camera's up once, when it is made.
    this.controls.dispose();
    this.camera.up.set(up[0], up[1], up[2]).normalize();
    this.controls = this.makeControls();
  }

  /** Where a pass was photographed from: its model opens seen from there. Before its model. */
  setCameras(side: Side, cameras: PassCamera[], upKnown: boolean) {
    // Camera to world, OpenCV axes: the third column is where it looked.
    const shots = cameras.map((c): Shot => ({ position: c.position, forward: [c.rotation[0][2], c.rotation[1][2], c.rotation[2][2]] }));
    this.taken[side] = { shots, upKnown };
  }

  /** Takes a side's model; false when the view was closed or `wanted` turned false meanwhile. */
  async add(side: Side, kind: CompareKind, buf: ArrayBuffer, wanted: () => boolean) {
    const object = kind === 'points' ? parseCloud(buf, this.surface) : await parseGlb(buf, this.surface);
    if (this.disposed || !wanted()) {
      free(object);
      return false;
    }
    this.remove(side);
    this.groups[side].add(object);
    if (this.lined ? !this.framed : side === this.side && !this.poses[side]) this.frame(side);
    // Drawn once with both, so that the hidden one is on the GPU before the first flip.
    for (const s of SIDES) this.groups[s].visible = true;
    this.renderer.render(this.scene, this.camera);
    for (const s of SIDES) this.groups[s].visible = s === this.side;
    this.dirty = true;
    return true;
  }

  /** Releases a side's model; the view stays where it is. */
  remove(side: Side) {
    for (const child of [...this.groups[side].children]) {
      this.groups[side].remove(child);
      free(child);
    }
    this.dirty = true;
  }

  show(side: Side) {
    if (side === this.side) return;
    if (!this.lined && this.poses[this.side]) this.poses[this.side] = this.pose();
    this.side = side;
    for (const s of SIDES) this.groups[s].visible = s === side;
    if (!this.lined) {
      const kept = this.poses[side];
      if (kept) this.stand(kept);
      else this.frame(side);
    }
    this.dirty = true;
  }

  /** Frames the model on screen. */
  fit() {
    this.frame(this.side);
  }

  private pose(): Pose {
    const { near, far } = this.camera;
    return { position: this.camera.position.clone(), target: this.controls.target.clone(), near, far };
  }

  private stand(p: Pose) {
    this.camera.position.copy(p.position);
    this.controls.target.copy(p.target);
    this.camera.near = p.near;
    this.camera.far = p.far;
    this.camera.updateProjectionMatrix();
    // Damping left over from the other model's view does not move this one.
    this.controls.enableDamping = false;
    this.controls.update();
    this.controls.enableDamping = true;
  }

  private frame(side: Side) {
    const box = modelBox(this.groups[side]);
    if (!box) return;
    const centre = box.getCenter(new THREE.Vector3());
    const r = Math.max(1e-3, box.getSize(new THREE.Vector3()).length() / 2);
    const up = this.camera.up;
    const bounds = { min: box.min.toArray() as [number, number, number], max: box.max.toArray() as [number, number, number] };
    // Lined up, both models stand in A's frame and are seen from where A was photographed.
    const taken = this.taken[this.lined ? 'a' : side];
    const found = taken && viewDirection(taken.shots, bounds, taken.upKnown ? (up.toArray() as [number, number, number]) : null);
    // Else from above and to the front, whichever way is up.
    const turn = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), up);
    const from = found ? new THREE.Vector3(...found) : new THREE.Vector3(...FROM).normalize().applyQuaternion(turn);
    const d = fitDistance(
      bounds,
      from.toArray() as [number, number, number],
      up.toArray() as [number, number, number],
      (this.camera.fov * Math.PI) / 180,
      this.camera.aspect
    );
    this.stand({ position: centre.clone().addScaledVector(from, d), target: centre, near: r / 500, far: r * 100 });
    this.framed = true;
    this.poses[side] = this.pose();
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.raf);
    this.ro.disconnect();
    this.controls.dispose();
    for (const s of SIDES) this.remove(s);
    this.renderer.dispose();
    // The browser allows few contexts at once: this one is given back now, not when collected.
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
  }
}
