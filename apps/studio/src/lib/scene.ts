// The 3D scene (RC-05 section 6, ADR-0001): z up; the device's surface, the walk as a path of
// photo markers, the latest and the picked camera drawn as their photographs, gap pins.
// Every setter is idempotent: the caller pushes the whole current value and the scene works out
// what changed. Whatever the scene removes it disposes.
import * as THREE from 'three';
import { photoFov, cameraSize, fitDistance, trimmedBox, viewDirection, FROM, type Shot } from './sceneFit.ts';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { PLYLoader } from 'three/examples/jsm/loaders/PLYLoader.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { Camera, Gap } from './api.ts';
import type { PointBuffer } from './reducer.ts';
import { camKey, gridShown, isConfirmed } from './model.ts';
import { textureCorners } from './pass.ts';
import { clipNear, isClick, pickSurface, type Pick, type Point2 } from './measure.ts';
import { prepare } from './raycast.ts';
import { PlanLayer, type PlanColours, type WeakRule } from './planLayer.ts';
import { openingDirection, type PlanDrawing } from './plan.ts';
import type { V3 } from './nextPass.ts';

THREE.Object3D.DEFAULT_UP.set(0, 0, 1);
const FOV = 50;
/** A camera's drawn depth per unit of `scale`. */
const FRUSTUM = 0.4;

/** Colours from the theme's tokens; three.js cannot read CSS variables. */
export interface SceneTheme {
  accent: string;
  fresh: string;
  gridMajor: string;
  gridMinor: string;
  surface: string;
  unconfirmed: string;
  pinStroke: string;
  pinText: string;
  runs: string[];
  gap: (kind: string) => string;
  plan?: PlanColours;
}

export interface Layers {
  surface: boolean;
  /** Coverage: the status dots, the walk and the hanging photo. */
  cameras: boolean;
  gaps: boolean;
  points: boolean;
  /** Every photograph as a small camera with its picture, for exploring the model. */
  frusta?: boolean;
  /** The floor grid; unset leaves it to the view (`gridShown` in model.ts). */
  grid?: boolean;
  /** The surveyed check points, drawn over the view (CheckMarks); unset: shown where given. */
  checks?: boolean;
}

const DEFAULT_THEME: SceneTheme = {
  accent: '#7cc4ff',
  fresh: '#ffb36b',
  gridMajor: '#2c3442',
  gridMinor: '#1b2029',
  surface: '#9aa3b2',
  unconfirmed: '#8a93a3',
  pinStroke: '#0c0f14',
  pinText: '#0c0f14',
  runs: ['#7cc4ff'],
  gap: () => '#9aa3b2'
};

/** Frees a removed object's GPU memory: geometries, materials and their textures. */
export function disposeObject(o: THREE.Object3D, keep?: Set<THREE.Texture>) {
  o.traverse((x) => {
    const m = x as THREE.Mesh;
    m.geometry?.dispose();
    const mats = Array.isArray(m.material) ? m.material : m.material ? [m.material] : [];
    for (const mat of mats) {
      const map = (mat as THREE.MeshBasicMaterial).map;
      if (map && !keep?.has(map)) map.dispose();
      mat.dispose();
    }
  });
}

function clearGroup(g: THREE.Group, keep?: Set<THREE.Texture>) {
  for (const ch of [...g.children]) {
    g.remove(ch);
    disposeObject(ch, keep);
  }
}

interface Marker {
  cam: Camera;
  mesh: THREE.Mesh;
  runIndex: number;
  sig: string;
}

const camSig = (c: Camera, run: number) =>
  `${run}|${isConfirmed(c)}|${c.position?.x},${c.position?.y},${c.position?.z}|${c.orientation?.x},${c.orientation?.w}|${c.depth_m}|${c.intrinsics?.fx}|${c.turn}`;

/** A glTF model as the views draw it: z up, unlit. `surface` colours one without colours. */
export async function parseGlb(buf: ArrayBuffer, surface: string) {
  const gltf = await new GLTFLoader().parseAsync(buf, '');
  const root = gltf.scene;
  // glTF is y up; the scene is z up.
  root.rotation.x = Math.PI / 2;
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (!mesh.isMesh) return;
    const hasColour = !!mesh.geometry.getAttribute('color');
    const old = mesh.material;
    // A textured mesh keeps its photograph; it is drawn unlit, like the vertex colours.
    const map = ((Array.isArray(old) ? old[0] : old) as THREE.MeshStandardMaterial).map ?? null;
    // Only the side that faced the phone is drawn: from outside a room the near walls vanish
    // and the inside shows, like a dollhouse.
    mesh.material = map
      ? new THREE.MeshBasicMaterial({ map, side: THREE.FrontSide })
      : new THREE.MeshBasicMaterial({ vertexColors: hasColour, color: hasColour ? 0xffffff : surface, side: THREE.FrontSide });
    for (const m of Array.isArray(old) ? old : [old]) {
      if (map) (m as THREE.MeshStandardMaterial).map = null; // still in use
      m.dispose();
    }
  });
  return root;
}

/** A point cloud (.ply bytes, z up) as the views draw it. */
export function parseCloud(buf: ArrayBuffer, surface: string) {
  const geometry = new PLYLoader().parse(buf);
  const colours = geometry.hasAttribute('color');
  return new THREE.Points(geometry, new THREE.PointsMaterial({ size: 2, sizeAttenuation: false, vertexColors: colours, color: colours ? 0xffffff : surface }));
}

/** A model's extent without its stray fragments: per axis, the middle of its vertices. */
export function modelBox(root: THREE.Object3D): THREE.Box3 | null {
  const xs: number[] = [], ys: number[] = [], zs: number[] = [];
  const v = new THREE.Vector3();
  root.updateWorldMatrix(true, true);
  root.traverse((o) => {
    const drawn = o as THREE.Mesh;
    const pos = drawn.geometry?.getAttribute('position') as THREE.BufferAttribute | undefined;
    if (!pos) return;
    const step = Math.max(1, Math.floor(pos.count / 20000));
    for (let i = 0; i < pos.count; i += step) {
      v.fromBufferAttribute(pos, i).applyMatrix4(drawn.matrixWorld);
      xs.push(v.x); ys.push(v.y); zs.push(v.z);
    }
  });
  const got = trimmedBox(xs, ys, zs);
  return got && new THREE.Box3(new THREE.Vector3(...got.min), new THREE.Vector3(...got.max));
}

export class StudioScene {
  /** Nothing is drawn while another view covers this one. */
  paused = false;
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private markers = new Map<string, Marker>();
  private markerGeo = new THREE.SphereGeometry(1, 12, 8);
  private markerGroup = new THREE.Group();
  private pathGroup = new THREE.Group();
  private photoGroup = new THREE.Group();
  private frustumGroup = new THREE.Group();
  private frustumTextures = new Map<string, THREE.Texture>();
  private frustumSig = '';
  private gapGroup = new THREE.Group();
  /** Where measured shapes are drawn (shapeScene.ts), which owns what it puts here. */
  readonly extras = new THREE.Group();
  private planLayer = new PlanLayer();
  private flying: { from: THREE.Vector3; to: THREE.Vector3; aim: THREE.Vector3; at: THREE.Vector3; start: number } | null = null;
  private grid: THREE.GridHelper;
  private floorKnown = false;
  private surface: THREE.Object3D | null = null;
  private mesh: THREE.Object3D | null = null;
  // A Gaussian splat or the dense point cloud from the full pass, drawn in place of the mesh
  // while shown.
  private splat: { remove: () => void; object: THREE.Object3D } | null = null;
  private points: THREE.Points;
  private posAttr: THREE.BufferAttribute;
  private colAttr: THREE.BufferAttribute;
  private capacity = 0;
  private count = 0;
  private pointsGeneration = -1;
  private raf = 0;
  private ro: ResizeObserver;
  private fitted = false;
  private surfaceFramed = false;
  private scale = 0.25;
  private isBare = false;
  private latest: string | null = null;
  private picked: string | null = null;
  private cursorKey: string | null = null;
  private visibleKeys: Set<string> | null = null;
  private photosSig = '';
  private pathsDirty = false;
  private layers: Layers = { surface: true, cameras: true, gaps: true, points: false };
  private theme: SceneTheme = DEFAULT_THEME;
  private raycaster = new THREE.Raycaster();
  // Photo textures by camera key, the last few only: a photo picked again draws at once.
  private textures = new Map<string, THREE.Texture>();
  private pins = new Map<string, { sprite: THREE.Sprite; sig: string }>();
  private outline: THREE.Mesh | null = null;
  private gapsSig = '';
  private lastGaps: Gap[] = [];
  private lastSelected: string | null = null;
  /** Fetches a camera's thumbnail as a URL; set by the page, which holds the token. */
  thumbLoader: ((cam: Camera) => Promise<string | null>) | null = null;
  /** Told when a photo marker is clicked (null: empty space). */
  onPick: ((key: string | null) => void) | null = null;
  /** Told when the view moves or resizes, for the scale bar. */
  onViewChange: (() => void) | null = null;
  /** While measuring, a click picks on the surface instead of picking a photograph. */
  measuring = false;
  onMeasureClick: ((pick: Pick | null) => void) | null = null;
  /** Told after a frame in which the camera or the view's size differed, for what is drawn over it. */
  onFrame: (() => void) | null = null;
  private frameSig = '';
  private pressed = new Set<number>();
  /** The person has moved the view since it was last framed. */
  moved = false;
  /** The frame's z is up, so the cameras' side has a horizon. */
  upKnown = false;
  /** The way up the view holds: the pass's z, or the one its control points give. */
  private vertical = new THREE.Vector3(0, 0, 1);
  /** A pointer is down on the view. */
  get held() {
    return this.pressed.size > 0;
  }

  constructor(private host: HTMLElement) {
    // Transparent, so the view's own background (a token, per theme) shows behind the model.
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setClearColor(0x000000, 0);
    host.appendChild(this.renderer.domElement);

    this.camera = new THREE.PerspectiveCamera(FOV, 1, 0.01, 2000);
    this.camera.position.set(3, -3, 2.5);
    this.controls = this.makeControls();

    this.grid = new THREE.GridHelper(20, 20, 0x2c3442, 0x1b2029);
    this.grid.rotation.x = Math.PI / 2; // GridHelper lies in xz; the grid lies in z = floor
    this.grid.visible = false; // until a floor is set
    this.scene.add(this.grid);
    this.scene.add(new THREE.AmbientLight(0xffffff, 1.0));
    this.scene.add(this.markerGroup, this.pathGroup, this.photoGroup, this.gapGroup, this.frustumGroup, this.planLayer.group, this.extras);

    const geo = new THREE.BufferGeometry();
    this.posAttr = new THREE.BufferAttribute(new Float32Array(0), 3);
    this.colAttr = new THREE.BufferAttribute(new Float32Array(0), 3);
    geo.setAttribute('position', this.posAttr);
    geo.setAttribute('color', this.colAttr);
    this.points = new THREE.Points(geo, new THREE.PointsMaterial({ size: 3, sizeAttenuation: false, vertexColors: true }));
    this.points.frustumCulled = false;
    this.scene.add(this.points);
    this.grow(4096);

    // A click (not a drag) picks the photo marker under the pointer, or a point to measure from.
    let down: { x: number; y: number } | null = null;
    const pressed = this.pressed;
    let most = 0;
    const el = this.renderer.domElement;
    el.addEventListener('pointerdown', (e) => {
      pressed.add(e.pointerId);
      most = Math.max(most, pressed.size);
      down = e.button === 0 && pressed.size === 1 ? { x: e.clientX, y: e.clientY } : null;
    });
    const release = (e: PointerEvent) => {
      pressed.delete(e.pointerId);
      const at = { x: e.clientX, y: e.clientY };
      if (e.type === 'pointerup' && down && isClick(down, at, e.pointerType === 'touch', most)) {
        if (this.measuring) this.onMeasureClick?.(this.surfaceAt(at.x, at.y));
        else this.pickAt(at.x, at.y);
      }
      down = null;
      if (!pressed.size) most = 0;
    };
    el.addEventListener('pointerup', release);
    el.addEventListener('pointercancel', release);
    // A double-click on the model makes that point the centre the view turns around. While
    // measuring, two quick clicks are two points.
    el.addEventListener('dblclick', (e) => !this.measuring && this.orbitAround(e.clientX, e.clientY));

    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.resize();
    const loop = () => {
      this.raf = requestAnimationFrame(loop);
      if (this.paused) return;
      if (this.pathsDirty) this.redrawPaths();
      this.fly();
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
      if (this.onFrame) {
        const sig = `${this.camera.matrixWorld.elements}|${this.camera.projectionMatrix.elements}|${el.clientWidth}x${el.clientHeight}`;
        if (sig !== this.frameSig) {
          this.frameSig = sig;
          this.onFrame();
        }
      }
    };
    loop();
  }

  private makeControls() {
    const controls = new OrbitControls(this.camera, this.renderer.domElement);
    controls.enableDamping = true;
    // Exploring a model: the wheel zooms toward what is under the pointer, not the orbit centre.
    controls.zoomToCursor = true;
    controls.addEventListener('change', () => this.onViewChange?.());
    controls.addEventListener('start', () => {
      this.moved = true;
      this.flying = null;
    });
    return controls;
  }

  /** Cameras and points are all there is to see: the cameras are drawn to be read in the whole. */
  set bare(on: boolean) {
    if (on === this.isBare) return;
    this.isBare = on;
    this.sizeTo();
  }

  private setUp(up: THREE.Vector3) {
    if (this.camera.up.distanceToSquared(up) < 1e-6) return;
    // OrbitControls reads the camera's up once, when it is made.
    const target = this.controls.target.clone();
    this.controls.dispose();
    this.camera.up.copy(up);
    this.controls = this.makeControls();
    this.controls.target.copy(target);
  }

  setVertical(up: V3 | null) {
    const next = up ? new THREE.Vector3(...up).normalize() : new THREE.Vector3(0, 0, 1);
    if (next.distanceToSquared(this.vertical) < 1e-10) return;
    this.vertical.copy(next);
    this.showGrid();
    this.level();
  }

  /** A direction given with z up, turned to the view's up. */
  private upright(dir: [number, number, number]): THREE.Vector3 {
    return new THREE.Vector3(...dir).applyQuaternion(new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), this.vertical));
  }

  /** The view's own lens and upright again, after a photograph's. */
  level() {
    this.setUp(this.vertical);
    this.camera.fov = FOV;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.onViewChange?.();
  }

  /**
   * Stands where the photograph was taken, looks the way it looked, with a lens that holds the
   * whole photograph. `upright` says the frame's z is up: the view is then level, and a camera
   * held sideways gives its width to the view's height. Otherwise the photograph's own up is up.
   */
  viewFromPhoto(key: string, upright: boolean): boolean {
    const cam = this.markers.get(key)?.cam;
    if (!cam?.position || !cam.orientation) return false;
    const { x, y, z, w } = cam.orientation;
    const q = new THREE.Quaternion(x, y, z, w);
    // OpenCV camera axes: x right, y down, z forward.
    const forward = new THREE.Vector3(0, 0, 1).applyQuaternion(q);
    const right = new THREE.Vector3(1, 0, 0).applyQuaternion(q);
    const down = new THREE.Vector3(0, 1, 0).applyQuaternion(q);
    const at = new THREE.Vector3(cam.position.x, cam.position.y, cam.position.z);
    // Orbiting turns around what the photograph shows, at about its distance.
    const d = cam.depth_m || this.depthAhead(at, forward) || this.scale * 8;
    this.setUp(upright ? this.vertical : down.clone().negate());
    const k = cam.intrinsics;
    if (k?.fx && k.fy) {
      const turned = upright && Math.abs(right.dot(this.vertical)) > Math.abs(down.dot(this.vertical));
      this.camera.fov = (photoFov(k, this.camera.aspect, turned) * 180) / Math.PI;
    }
    this.camera.position.copy(at);
    this.controls.target.copy(at).addScaledVector(forward, d);
    this.camera.near = d / 200;
    this.camera.far = d * 500;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.onViewChange?.();
    return true;
  }

  /** The median distance, along the view, of the matched points in front of a camera. */
  private depthAhead(at: THREE.Vector3, forward: THREE.Vector3): number {
    const pos = this.posAttr.array as Float32Array;
    const v = new THREE.Vector3();
    const found: number[] = [];
    for (let i = 0; i < this.count; i += 1) {
      v.fromArray(pos, i * 3).sub(at);
      const along = v.dot(forward);
      // Within about 35 degrees of the axis.
      if (along > 0 && along * along > 0.67 * v.lengthSq()) found.push(along);
    }
    return found.sort((a, b) => a - b)[found.length >> 1] ?? 0;
  }

  private resize() {
    const w = this.host.clientWidth || 1;
    const h = this.host.clientHeight || 1;
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = '100%';
    this.renderer.domElement.style.height = '100%';
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.onViewChange?.();
  }

  // Theme

  setTheme(t: SceneTheme) {
    this.theme = t;
    // GridHelper colours its lines per vertex: the centre lines in the first colour, the rest in the second.
    const colour = this.grid.geometry.getAttribute('color') as THREE.BufferAttribute;
    const major = new THREE.Color(t.gridMajor);
    const minor = new THREE.Color(t.gridMinor);
    for (let i = 0, j = 0, k = -10; i <= 20; i++, k++) {
      const c = k === 0 ? major : minor;
      for (let n = 0; n < 4; n++, j++) colour.setXYZ(j, c.r, c.g, c.b);
    }
    colour.needsUpdate = true;
    for (const m of this.markers.values()) this.styleMarker(m);
    this.pathsDirty = true;
    if (t.plan) this.planLayer.setColours(t.plan);
    this.restyle();
  }

  /** Photos and pins carry colours and sizes baked in: draw them again. */
  private restyle() {
    this.photosSig = '';
    this.redrawPhotos();
    this.gapsSig = '';
    for (const p of this.pins.values()) p.sig = '';
    this.redrawGaps();
  }

  private runColour(i: number) {
    return this.theme.runs[i % this.theme.runs.length];
  }

  // Points

  private grow(min: number) {
    if (min <= this.capacity) return;
    let cap = Math.max(this.capacity, 4096);
    while (cap < min) cap *= 2;
    const p = new Float32Array(cap * 3);
    const c = new Float32Array(cap * 3);
    p.set(this.posAttr.array.subarray(0, this.count * 3));
    c.set(this.colAttr.array.subarray(0, this.count * 3));
    this.posAttr = new THREE.BufferAttribute(p, 3);
    this.colAttr = new THREE.BufferAttribute(c, 3);
    this.posAttr.setUsage(THREE.DynamicDrawUsage);
    this.colAttr.setUsage(THREE.DynamicDrawUsage);
    this.points.geometry.setAttribute('position', this.posAttr);
    this.points.geometry.setAttribute('color', this.colAttr);
    this.capacity = cap;
  }

  /** Draws what the buffer holds: appends what is new, or starts over when it was replaced. */
  syncPoints(buf: PointBuffer) {
    if (buf.generation !== this.pointsGeneration) {
      this.count = 0;
      this.pointsGeneration = buf.generation;
      // An empty buffer returns below: what was drawn must go now.
      this.points.geometry.setDrawRange(0, 0);
    }
    const n = Math.floor(buf.xyz.length / 3);
    if (n === this.count) return;
    if (n < this.count) this.count = 0;
    this.grow(n);
    const pos = this.posAttr.array as Float32Array;
    const col = this.colAttr.array as Float32Array;
    for (let i = this.count * 3; i < n * 3; i++) {
      pos[i] = buf.xyz[i];
      col[i] = buf.rgb[i] / 255;
    }
    this.count = n;
    this.points.geometry.setDrawRange(0, n);
    this.posAttr.needsUpdate = true;
    this.colAttr.needsUpdate = true;
    this.points.geometry.boundingSphere = null;
  }

  get pointCount() {
    return this.count;
  }

  // Layers: the only place that sets what is visible

  setLayers(l: Layers) {
    this.layers = l;
    // Matched points stand in for the surface until there is one.
    this.points.visible = l.points || (!this.surface && !this.mesh);
    if (this.surface) this.surface.visible = l.surface && !this.mesh;
    if (this.mesh) this.mesh.visible = l.surface && !this.splat;
    this.markerGroup.visible = l.cameras;
    this.photoGroup.visible = l.cameras;
    this.gapGroup.visible = l.gaps;
    this.frustumGroup.visible = !!l.frusta;
    this.showGrid();
    if (l.frusta) this.redrawFrusta();
    this.applyCursor();
    this.applyPlan();
  }

  // The plan before the next pass

  /** While the plan is open the view holds it alone: the rough surface in place of any product,
      and none of the coverage's or the cameras' drawings. */
  private applyPlan() {
    const on = this.planLayer.on;
    if (this.splat) this.splat.object.visible = !this.covered;
    if (this.covered) {
      this.points.visible = false;
      if (this.surface) this.surface.visible = false;
      if (this.mesh) this.mesh.visible = false;
    }
    if (on) for (const g of [this.markerGroup, this.pathGroup, this.photoGroup, this.gapGroup, this.frustumGroup]) g.visible = false;
  }

  /** The rough surface lies where a product would. */
  private get covered() {
    return this.planLayer.on && !!this.planLayer.rough;
  }

  setPlan(drawing: PlanDrawing | null) {
    this.planLayer.show(drawing);
    this.setLayers(this.layers);
  }

  setRough(buf: ArrayBuffer | null, rule: WeakRule | null) {
    this.planLayer.setRough(buf, rule);
    this.setLayers(this.layers);
  }

  /** Where a point of the model is drawn, in the view's pixels; null when behind the camera. */
  projectPoint(at: V3): { x: number; y: number } | null {
    this.camera.updateMatrixWorld();
    const p = new THREE.Vector3(...at).applyMatrix4(this.camera.matrixWorldInverse);
    if (p.z > -this.camera.near) return null;
    p.applyMatrix4(this.camera.projectionMatrix);
    const { clientWidth: w, clientHeight: h } = this.renderer.domElement;
    return { x: ((p.x + 1) / 2) * w, y: ((1 - p.y) / 2) * h };
  }

  /** The direction the view looks from, away from what it turns around. */
  viewingFrom(): V3 {
    return this.camera.position.clone().sub(this.controls.target).normalize().toArray() as V3;
  }

  flyTo(target: V3, position: V3, animate = true) {
    this.level();
    const aim = new THREE.Vector3(...target);
    const to = new THREE.Vector3(...position);
    const d = to.distanceTo(aim);
    this.camera.near = d / 200;
    this.camera.far = d * 500;
    this.camera.updateProjectionMatrix();
    this.flying = { from: this.camera.position.clone(), to, aim: this.controls.target.clone(), at: aim, start: animate ? performance.now() : -Infinity };
    this.fitted = true;
    this.moved = true;
  }

  private fly() {
    const f = this.flying;
    if (!f) return;
    const t = Math.min(1, (performance.now() - f.start) / 600);
    const eased = t * t * (3 - 2 * t);
    this.camera.position.lerpVectors(f.from, f.to, eased);
    this.controls.target.lerpVectors(f.aim, f.at, eased);
    if (t === 1) {
      this.flying = null;
      this.onViewChange?.();
    }
  }

  /** Frames the plan from the photographs' side, well above: with the rough surface where there is
      one. Round a subject the photographs' ring alone: the room behind would make it a speck. */
  framePlan(photos: V3[], also: V3[], upKnown: boolean, round = false) {
    const box = this.planLayer.rough && !round ? modelBox(this.planLayer.rough) : null;
    const all = box?.clone() ?? new THREE.Box3();
    for (const p of [...photos, ...also]) all.expandByPoint(new THREE.Vector3(...p));
    if (all.isEmpty()) return;
    this.level();
    const centre = all.getCenter(new THREE.Vector3());
    const from = new THREE.Vector3(...openingDirection(photos, (box ?? all).getCenter(new THREE.Vector3()).toArray() as V3, upKnown));
    const d = Math.max(
      0.3,
      fitDistance(
        { min: all.min.toArray() as V3, max: all.max.toArray() as V3 },
        from.toArray() as V3,
        this.camera.up.toArray() as V3,
        (this.camera.fov * Math.PI) / 180,
        this.camera.aspect
      )
    );
    this.controls.target.copy(centre);
    this.camera.position.copy(centre).addScaledVector(from, d);
    this.camera.near = d / 500;
    this.camera.far = d * 100;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.fitted = true;
  }

  // Cameras

  /** Matches the markers to the cameras given, in arrival order; `latest` hangs as its photo. */
  syncCameras(cams: Camera[], runIndexOf: (runId: string) => number, latest: string | null) {
    const seen = new Set<string>();
    let changed = false;
    for (const cam of cams) {
      if (!cam.position || !cam.orientation) continue;
      const key = camKey(cam);
      seen.add(key);
      const run = runIndexOf(cam.run_id);
      const sig = camSig(cam, run);
      const old = this.markers.get(key);
      if (old && old.sig === sig) continue;
      changed = true;
      if (old) {
        Object.assign(old, { cam, runIndex: run, sig });
        this.styleMarker(old);
      } else {
        const mesh = new THREE.Mesh(this.markerGeo, new THREE.MeshBasicMaterial());
        mesh.userData.key = key;
        const m: Marker = { cam, mesh, runIndex: run, sig };
        this.styleMarker(m);
        this.markers.set(key, m);
        this.markerGroup.add(mesh);
      }
    }
    for (const [key, m] of this.markers) {
      if (seen.has(key)) continue;
      this.markerGroup.remove(m.mesh);
      (m.mesh.material as THREE.Material).dispose();
      this.markers.delete(key);
      changed = true;
    }
    if (changed) {
      this.sizeTo();
      this.pathsDirty = true;
      this.applyCursor();
    }
    this.latest = latest;
    this.redrawPhotos();
    if (this.layers.frusta) this.redrawFrusta();
  }

  /**
   * Every placed photograph as a small camera: four thin edges from the centre to an image plane
   * that shows the photograph, in the run's colour when the images confirmed it, grey when only
   * the phone placed it. Sized with the scene; thumbnails load once and stay.
   */
  private redrawFrusta() {
    const sig = [...this.markers.values()].map((m) => m.sig).join('|') + `@${this.scale}`;
    if (sig === this.frustumSig) return;
    this.frustumSig = sig;
    clearGroup(this.frustumGroup, new Set(this.frustumTextures.values()));
    const depth = this.scale * FRUSTUM;
    // Thumbnails come a few at a time; the cameras nearest the view's centre get theirs first.
    const target = this.controls.target;
    const order = [...this.markers].sort(
      ([, a], [, b]) => a.mesh.position.distanceToSquared(target) - b.mesh.position.distanceToSquared(target)
    );
    for (const [key, m] of order) {
      const cam = m.cam;
      const k = cam.intrinsics;
      if (!k || !cam.orientation || !cam.position) continue;
      const corner = (u: number, v: number) => new THREE.Vector3(((u - k.cx) / k.fx) * depth, ((v - k.cy) / k.fy) * depth, depth);
      const c = [corner(0, 0), corner(k.width, 0), corner(k.width, k.height), corner(0, k.height)];
      const o = new THREE.Vector3();
      const edges = [o, c[0], o, c[1], o, c[2], o, c[3], c[0], c[1], c[1], c[2], c[2], c[3], c[3], c[0]];
      const colour = isConfirmed(cam) ? this.runColour(m.runIndex) : this.theme.unconfirmed;
      const g = new THREE.Group();
      g.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(edges),
        new THREE.LineBasicMaterial({ color: colour, transparent: true, opacity: 0.85 })));
      const plane = new THREE.BufferGeometry().setFromPoints([c[0], c[1], c[2], c[0], c[2], c[3]]);
      const uv = textureCorners(cam.turn);
      plane.setAttribute('uv', new THREE.Float32BufferAttribute([0, 1, 2, 0, 2, 3].flatMap((i) => uv[i]), 2));
      // See-through until its photograph arrives, so a crowd of cameras does not hide the model.
      const mat = new THREE.MeshBasicMaterial({ color: 0x9aa3b2, side: THREE.DoubleSide, transparent: true, opacity: 0.12 });
      g.add(new THREE.Mesh(plane, mat));
      const hit = this.frustumTextures.get(key);
      const apply = (t: THREE.Texture) => {
        mat.map = t;
        mat.color.set(0xffffff);
        mat.opacity = 1;
        mat.transparent = false;
        mat.needsUpdate = true;
      };
      if (hit) apply(hit);
      else
        void this.thumbLoader?.(cam).then((url) => {
          if (!url) return;
          new THREE.TextureLoader().load(url, (tex) => {
            tex.colorSpace = THREE.SRGBColorSpace;
            this.frustumTextures.set(key, tex);
            apply(tex);
          });
        });
      g.position.set(cam.position.x, cam.position.y, cam.position.z);
      const q = cam.orientation;
      // The pose is camera-to-world (OpenCV axes), as for the hanging photo: the group's frame is the camera's.
      g.quaternion.set(q.x, q.y, q.z, q.w);
      this.frustumGroup.add(g);
    }
  }

  /** Confirmed by the images: filled in the run's colour. Placed by the device only: a grey ring. */
  private styleMarker(m: Marker) {
    const { cam, mesh } = m;
    mesh.position.set(cam.position!.x, cam.position!.y, cam.position!.z);
    const mat = mesh.material as THREE.MeshBasicMaterial;
    const confirmed = isConfirmed(cam);
    mat.color.set(confirmed ? this.runColour(m.runIndex) : this.theme.unconfirmed);
    mat.wireframe = !confirmed;
    mesh.scale.setScalar(this.scale * (confirmed ? 0.09 : 0.07));
  }

  /** Once a frame at most, however many cameras arrived in it. */
  private redrawPaths() {
    this.pathsDirty = false;
    clearGroup(this.pathGroup);
    const byRun = new Map<number, THREE.Vector3[]>();
    // Markers keep arrival order, which is the walk.
    for (const m of this.markers.values()) {
      if (!byRun.has(m.runIndex)) byRun.set(m.runIndex, []);
      byRun.get(m.runIndex)!.push(m.mesh.position);
    }
    for (const [run, pts] of byRun) {
      if (pts.length < 2) continue;
      const line = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(pts),
        new THREE.LineBasicMaterial({ color: this.runColour(run), transparent: true, opacity: 0.5 })
      );
      this.pathGroup.add(line);
    }
  }

  /** The latest (or the timeline's) photo and the picked one hang as photographs. */
  private redrawPhotos() {
    const now = this.cursorKey ?? this.latest;
    const keys = [...new Set([this.picked, now].filter((k): k is string => !!k && this.markers.has(k)))];
    const sig = keys.map((k) => `${k}:${this.markers.get(k)!.sig}:${k === this.picked}`).join('|') + `@${this.scale}`;
    if (sig === this.photosSig) return;
    this.photosSig = sig;
    clearGroup(this.photoGroup, new Set(this.textures.values()));
    for (const k of keys) this.photoGroup.add(this.cameraAsPhoto(k, this.markers.get(k)!, k === this.picked));
  }

  private texture(key: string, cam: Camera, apply: (t: THREE.Texture) => void) {
    const hit = this.textures.get(key);
    if (hit) {
      // Most recently used last.
      this.textures.delete(key);
      this.textures.set(key, hit);
      apply(hit);
      return;
    }
    void this.thumbLoader?.(cam).then((url) => {
      if (!url) return;
      new THREE.TextureLoader().load(url, (tex) => {
        tex.colorSpace = THREE.SRGBColorSpace;
        this.textures.set(key, tex);
        while (this.textures.size > 12) {
          const [oldKey, old] = this.textures.entries().next().value!;
          this.textures.delete(oldKey);
          old.dispose();
        }
        apply(tex);
      });
    });
  }

  /**
   * A camera is its photo (RC-05 section 6): the photograph hangs where it was taken, with no
   * outline of its own; four hairline rays run from its corners and fade towards the camera's
   * centre, where the marker is the dot. No pyramid edges. The picked photo gets a thin accent
   * edge, the one joining now a thin edge in the new colour, and both stronger rays.
   */
  private cameraAsPhoto(key: string, m: Marker, picked: boolean) {
    const cam = m.cam;
    // The photograph stands just short of its own median depth, so it meets what it shows without
    // sinking into the surface there; the picked one draws over everything.
    const d = (cam.depth_m && cam.depth_m > 0 ? cam.depth_m : this.scale) * 0.85;
    const over = picked;
    const k = cam.intrinsics;
    // OpenCV camera axes: x right, y down, z forward.
    const corner = (u: number, v: number) => new THREE.Vector3(((u - k.cx) / k.fx) * d, ((v - k.cy) / k.fy) * d, d);
    const c = [corner(0, 0), corner(k.width, 0), corner(k.width, k.height), corner(0, k.height)];
    const group = new THREE.Group();
    const edge = new THREE.Color(picked ? this.theme.accent : this.theme.fresh);

    const pos: number[] = [];
    const col: number[] = [];
    for (const p of c) {
      pos.push(p.x, p.y, p.z, 0, 0, 0);
      col.push(edge.r, edge.g, edge.b, 0.55, edge.r, edge.g, edge.b, 0);
    }
    const rays = new THREE.BufferGeometry();
    rays.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    rays.setAttribute('color', new THREE.Float32BufferAttribute(col, 4));
    group.add(
      new THREE.LineSegments(rays, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, depthTest: !over }))
    );
    group.add(
      new THREE.LineLoop(
        new THREE.BufferGeometry().setFromPoints(c),
        new THREE.LineBasicMaterial({ color: edge, transparent: true, opacity: 0.9, depthTest: !over })
      )
    );

    const quad = new THREE.BufferGeometry().setFromPoints(c);
    quad.setAttribute('uv', new THREE.Float32BufferAttribute(textureCorners(cam.turn).flat(), 2));
    quad.setIndex([0, 1, 2, 0, 2, 3]);
    const planeMat = new THREE.MeshBasicMaterial({
      color: edge,
      transparent: true,
      opacity: 0.08,
      side: THREE.DoubleSide,
      depthWrite: false,
      depthTest: !over
    });
    const plane = new THREE.Mesh(quad, planeMat);
    plane.renderOrder = over ? 9 : 2;
    group.add(plane);
    this.texture(key, cam, (tex) => {
      planeMat.map = tex;
      planeMat.color.set('#ffffff');
      // A picked photo is solid; the one joining now lets the room show through a little.
      planeMat.opacity = picked ? 1 : 0.85;
      planeMat.needsUpdate = true;
    });
    group.position.set(cam.position!.x, cam.position!.y, cam.position!.z);
    group.quaternion.set(cam.orientation!.x, cam.orientation!.y, cam.orientation!.z, cam.orientation!.w);
    return group;
  }

  pick(key: string | null) {
    if (key === this.picked) return;
    this.picked = key;
    this.redrawPhotos();
  }

  /**
   * The timeline's cursor: only these photographs are drawn and the last hangs as its photo.
   * null follows the live capture again.
   */
  setCursor(keys: string[] | null) {
    this.visibleKeys = keys === null ? null : new Set(keys);
    this.cursorKey = keys?.length ? keys[keys.length - 1] : null;
    this.applyCursor();
    this.redrawPhotos();
  }

  private applyCursor() {
    for (const [k, m] of this.markers) m.mesh.visible = this.visibleKeys === null || this.visibleKeys.has(k);
    // The whole walk would give away what the cursor has not reached yet.
    this.pathGroup.visible = this.layers.cameras && this.visibleKeys === null && !this.planLayer.on;
  }

  private pickAt(x: number, y: number) {
    const r = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((x - r.left) / r.width) * 2 - 1, -((y - r.top) / r.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    // Markers are tiny; test against a sphere three times their size.
    let best: { key: string; d: number } | null = null;
    for (const m of this.markers.values()) {
      if (!m.mesh.visible || !this.markerGroup.visible) continue;
      const hit = this.raycaster.ray.intersectSphere(new THREE.Sphere(m.mesh.position, m.mesh.scale.x * 3), new THREE.Vector3());
      if (hit) {
        const d = hit.distanceTo(this.camera.position);
        if (!best || d < best.d) best = { key: m.mesh.userData.key, d };
      }
    }
    this.onPick?.(best?.key ?? null);
  }

  /** Marker size and the fallback photo depth follow the size of what is drawn. */
  private sizeTo() {
    const b = new THREE.Box3();
    for (const m of this.markers.values()) b.expandByPoint(m.mesh.position);
    let scale: number;
    if (this.isBare) {
      // A pass of photographs is in units of its own, often far larger than a room.
      const whole = this.cloudBox()?.union(b) ?? b;
      const diag = whole.isEmpty() ? 0 : whole.getSize(new THREE.Vector3()).length();
      if (!(diag > 0)) return;
      scale = cameraSize([...this.markers.values()].map((m) => m.mesh.position.toArray() as [number, number, number]), diag) / FRUSTUM;
    } else {
      let diag = b.isEmpty() ? 0 : b.getSize(new THREE.Vector3()).length() * 2;
      if (this.surface) diag = Math.max(diag, new THREE.Box3().setFromObject(this.surface).getSize(new THREE.Vector3()).length());
      if (!(diag > 0)) return;
      scale = Math.min(0.5, Math.max(0.08, diag * 0.04));
    }
    // Only a real change redraws: the walk grows a little with every photograph.
    if (Math.abs(scale - this.scale) / this.scale < 0.1) return;
    this.scale = scale;
    for (const m of this.markers.values()) this.styleMarker(m);
    this.restyle();
    if (this.layers.frusta) this.redrawFrusta();
  }

  setFloor(z: number | null | undefined) {
    this.floorKnown = typeof z === 'number';
    if (typeof z === 'number') this.grid.position.z = z;
    this.showGrid();
  }

  private showGrid() {
    // The floor grid lies across the pass's z: it is not drawn under another up.
    this.grid.visible = gridShown(this.layers.grid, this.floorKnown, this.splat !== null) && this.vertical.z > 0.999;
  }

  /** The matched points' extent while no model is drawn, without the few that lie far off: with
   * them a model that was still loading was drawn as a speck. */
  private cloudBox(): THREE.Box3 | null {
    const pos = this.posAttr.array as Float32Array;
    const xs: number[] = [], ys: number[] = [], zs: number[] = [];
    const step = Math.max(1, Math.floor(this.count / 20000));
    for (let i = 0; i < this.count; i += step) {
      xs.push(pos[i * 3]); ys.push(pos[i * 3 + 1]); zs.push(pos[i * 3 + 2]);
    }
    const got = trimmedBox(xs, ys, zs);
    if (!got) return null;
    return new THREE.Box3(new THREE.Vector3(...got.min), new THREE.Vector3(...got.max));
  }

  private shots(): Shot[] {
    return [...this.markers.values()].map((m) => {
      const q = m.cam.orientation!;
      // OpenCV camera axes: z forward.
      const forward = new THREE.Vector3(0, 0, 1).applyQuaternion(new THREE.Quaternion(q.x, q.y, q.z, q.w));
      return { position: m.mesh.position.toArray() as Shot['position'], forward: forward.toArray() as Shot['position'] };
    });
  }

  /** Frames the model once there is something to see; later calls only refit when asked. It is
   * seen from where it was photographed; `usual` asks for the fixed direction instead, and
   * `kept` for the one it is seen from now, once it has been framed. */
  fit(force = false, seenFrom: 'photographs' | 'usual' | 'kept' = 'photographs') {
    if (this.fitted && !force) return;
    const kept = seenFrom === 'kept' && this.fitted ? this.camera.position.clone().sub(this.controls.target) : null;
    const model = this.mesh ?? this.surface;
    let subject = model && modelBox(model);
    let box = subject;
    if (!box) {
      subject = this.cloudBox();
      // Where the photographs were taken from is part of the picture, and has no far strays.
      box = subject?.clone() ?? null;
      if (box) for (const m of this.markers.values()) box.expandByPoint(m.mesh.position);
    }
    if (!box) {
      box = new THREE.Box3();
      for (const m of this.markers.values()) box.expandByPoint(m.mesh.position);
      const pos = this.posAttr.array as Float32Array;
      for (let i = 0; i < this.count; i++) box.expandByPoint(new THREE.Vector3(pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]));
    }
    if (box.isEmpty()) return;
    this.level();
    const centre = box.getCenter(new THREE.Vector3());
    const r = Math.max(0.3, box.getSize(new THREE.Vector3()).length() / 2);
    const seen = subject ?? box;
    const side = seenFrom === 'usual' || kept
      ? null
      : viewDirection(
          this.shots(),
          { min: seen.min.toArray() as [number, number, number], max: seen.max.toArray() as [number, number, number] },
          this.upKnown ? (this.vertical.toArray() as V3) : null
        );
    const from = (kept ?? (side ? new THREE.Vector3(...side) : this.upright(FROM))).normalize();
    const d = Math.max(
      0.3,
      fitDistance(
        { min: box.min.toArray() as [number, number, number], max: box.max.toArray() as [number, number, number] },
        from.toArray() as [number, number, number],
        this.camera.up.toArray() as [number, number, number],
        (this.camera.fov * Math.PI) / 180,
        this.camera.aspect
      )
    );
    this.controls.target.copy(centre);
    this.camera.position.copy(centre).add(from.multiplyScalar(d));
    this.camera.near = r / 500;
    this.camera.far = r * 100;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.fitted = true;
    if (!kept) this.moved = false;
  }

  // Measuring

  /** The surface a point can be picked on: the mesh shown, or the loaded one under a splat. */
  private get pickable(): THREE.Object3D | null {
    // Nothing is measured on a surface this rough.
    if (this.covered) return null;
    if (this.splat) return this.mesh;
    return this.layers.surface ? (this.mesh ?? this.surface) : null;
  }

  /** The surface shapes are coloured on: the one spots are picked on. */
  get surfaceShown(): THREE.Object3D | null {
    return this.pickable;
  }

  get measurable() {
    return this.pickable !== null;
  }

  /** Bins the model for picking, so the first click does not wait for it. */
  preparePicking() {
    if (this.pickable) prepare(this.pickable);
  }

  surfaceAt(clientX: number, clientY: number): Pick | null {
    const root = this.pickable;
    if (!root) return null;
    const r = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    return pickSurface(this.raycaster, root, this.camera.fov, r.height);
  }

  /** Where a segment of the model is drawn, in the view's pixels; null when it is all behind. */
  onScreen(a: [number, number, number], b: [number, number, number]): [Point2, Point2] | null {
    this.camera.updateMatrixWorld();
    const into = (p: [number, number, number]) => new THREE.Vector3(...p).applyMatrix4(this.camera.matrixWorldInverse);
    const cut = clipNear(into(a), into(b), this.camera.near);
    if (!cut) return null;
    const { clientWidth: w, clientHeight: h } = this.renderer.domElement;
    const [p, q] = cut.map((v) => {
      v.applyMatrix4(this.camera.projectionMatrix);
      return { x: ((v.x + 1) / 2) * w, y: ((1 - v.y) / 2) * h };
    });
    return [p, q];
  }

  /** Brings a measurement into the middle of the view, at a distance that shows all of it. */
  frameSegment(a: [number, number, number], b: [number, number, number]) {
    const p = new THREE.Vector3(...a);
    const q = new THREE.Vector3(...b);
    const target = p.clone().add(q).multiplyScalar(0.5);
    const away = this.camera.position.clone().sub(this.controls.target).normalize();
    const vfov = (this.camera.fov * Math.PI) / 180;
    const hfov = 2 * Math.atan(Math.tan(vfov / 2) * this.camera.aspect);
    const d = Math.max((p.distanceTo(q) * 0.9) / Math.tan(Math.min(vfov, hfov) / 2), this.camera.near * 20);
    this.controls.target.copy(target);
    this.camera.position.copy(target).addScaledVector(away, d);
    this.controls.update();
    this.moved = true;
  }

  /** Turn around the model's point under the pointer from now on. */
  orbitAround(clientX: number, clientY: number) {
    const root = this.covered ? this.planLayer.rough : (this.mesh ?? this.surface);
    if (!root) return;
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - rect.left) / rect.width) * 2 - 1, -((clientY - rect.top) / rect.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    const hit = this.raycaster.intersectObject(root, true)[0];
    if (!hit) return;
    const shift = hit.point.clone().sub(this.controls.target);
    this.controls.target.add(shift);
    this.camera.position.add(shift);
    this.controls.update();
  }

  /** Looks at the model from a direction (world vector), keeping its framing. */
  viewFrom(dir: [number, number, number]) {
    this.fit(true, 'usual');
    const r = this.camera.position.distanceTo(this.controls.target);
    this.camera.position.copy(this.controls.target).add(this.upright(dir).normalize().multiplyScalar(r));
    this.controls.update();
    this.moved = true;
  }

  /** Frames the model, seen from a direction given in the model's own frame, so that it fills
   * `fill` of the view. */
  lookFrom(dir: V3, fill = 0.94) {
    this.fit(true, 'usual');
    const model = this.mesh ?? this.surface;
    const box = model && modelBox(model);
    const from = new THREE.Vector3(...dir).normalize();
    const d = box
      ? fitDistance({ min: box.min.toArray() as V3, max: box.max.toArray() as V3 }, from.toArray() as V3, this.camera.up.toArray() as V3, (this.camera.fov * Math.PI) / 180, this.camera.aspect, fill)
      : this.camera.position.distanceTo(this.controls.target);
    this.camera.position.copy(this.controls.target).add(from.multiplyScalar(Math.max(0.3, d)));
    this.controls.update();
  }

  /** Two points across the model's widest level side, for a length it does not know. */
  across(): [V3, V3] | null {
    const root = this.mesh ?? this.surface;
    const box = root && modelBox(root);
    if (!box) return null;
    const centre = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3());
    const up = this.vertical;
    const level = [0, 1, 2].map((i) => size.getComponent(i) * (1 - Math.abs(up.getComponent(i))));
    const axis = level.indexOf(Math.max(...level));
    const [a, b] = [-0.4, 0.4].map((k) => {
      const p = centre.clone();
      p.setComponent(axis, p.getComponent(axis) + k * size.getComponent(axis));
      return p.toArray() as V3;
    });
    return [a, b];
  }

  /** Brings a point into the middle of the view from where the view already looks. */
  lookAt(centre: [number, number, number], radius = 0.5) {
    const target = new THREE.Vector3(...centre);
    const dir = this.camera.position.clone().sub(this.controls.target).normalize();
    this.controls.target.copy(target);
    this.camera.position.copy(target).add(dir.multiplyScalar(Math.max(1.5, radius * 6)));
    this.controls.update();
    this.moved = true;
  }

  /** Metres per screen pixel at the point the view orbits, for the scale bar. */
  metresPerPixel() {
    const d = this.camera.position.distanceTo(this.controls.target);
    return (2 * d * Math.tan((this.camera.fov * Math.PI) / 360)) / (this.host.clientHeight || 1);
  }

  get markerKeys() {
    return [...this.markers.keys()];
  }

  // Gaps

  /** Numbered pins in list order; only pins whose number, kind or selection changed are redrawn. */
  setGaps(gaps: Gap[], selected: string | null) {
    this.lastGaps = gaps;
    this.lastSelected = selected;
    this.redrawGaps();
  }

  private redrawGaps() {
    const shown = this.lastGaps.filter((g) => g.status?.state !== 'closed' && g.region?.shape === 'sphere');
    const sig =
      shown.map((g, i) => `${g.id}:${i}:${g.kind}:${g.region!.centre.join(',')}:${g.region!.radius}`).join('|') +
      `|${this.lastSelected}|${this.scale}`;
    if (sig === this.gapsSig) return;
    this.gapsSig = sig;
    const keep = new Set<string>();
    shown.forEach((g, i) => {
      const on = g.id === this.lastSelected;
      const pinSig = `${i + 1}:${g.kind}:${on}`;
      keep.add(g.id);
      let pin = this.pins.get(g.id);
      if (!pin || pin.sig !== pinSig) {
        if (pin) {
          this.gapGroup.remove(pin.sprite);
          disposeObject(pin.sprite);
        }
        pin = { sprite: this.makePin(i + 1, this.theme.gap(g.kind), on), sig: pinSig };
        this.pins.set(g.id, pin);
        this.gapGroup.add(pin.sprite);
      }
      pin.sprite.position.set(...g.region!.centre);
      pin.sprite.scale.setScalar(this.scale * (on ? 1.4 : 0.9));
    });
    for (const [id, pin] of this.pins) {
      if (keep.has(id)) continue;
      this.gapGroup.remove(pin.sprite);
      disposeObject(pin.sprite);
      this.pins.delete(id);
    }
    if (this.outline) {
      this.gapGroup.remove(this.outline);
      disposeObject(this.outline);
      this.outline = null;
    }
    const sel = shown.find((g) => g.id === this.lastSelected);
    if (sel) {
      this.outline = new THREE.Mesh(
        new THREE.SphereGeometry(sel.region!.radius, 24, 16),
        new THREE.MeshBasicMaterial({ color: this.theme.gap(sel.kind), wireframe: true, transparent: true, opacity: 0.35 })
      );
      this.outline.position.set(...sel.region!.centre);
      this.gapGroup.add(this.outline);
    }
  }

  /** A numbered disc that always faces the viewer and draws over what it marks. */
  private makePin(n: number, colour: string, on: boolean) {
    const size = 128;
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = size;
    const g = canvas.getContext('2d')!;
    g.fillStyle = colour;
    g.beginPath();
    g.arc(size / 2, size / 2, size / 2 - 6, 0, Math.PI * 2);
    g.fill();
    g.lineWidth = on ? 10 : 6;
    g.strokeStyle = on ? '#ffffff' : this.theme.pinStroke;
    g.stroke();
    g.fillStyle = this.theme.pinText;
    g.font = '600 64px "IBM Plex Mono", ui-monospace, monospace';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillText(String(n), size / 2, size / 2 + 3);
    const tex = new THREE.CanvasTexture(canvas);
    tex.colorSpace = THREE.SRGBColorSpace;
    const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, transparent: true }));
    sprite.renderOrder = 10;
    return sprite;
  }

  // Surfaces

  /** The preview's surface from the device's depth; replaces and frees the previous one. */
  async setSurfaceGlb(buf: ArrayBuffer) {
    const root = await parseGlb(buf, this.theme.surface);
    if (this.surface) {
      this.scene.remove(this.surface);
      disposeObject(this.surface);
    }
    this.surface = root;
    this.scene.add(root);
    this.setLayers(this.layers);
    this.sizeTo();
    // The surface is larger than the walk: frame it once when it first arrives, then leave the
    // view to the person.
    this.fit(!this.surfaceFramed);
    this.surfaceFramed = true;
  }

  get hasSurface() {
    return this.surface !== null;
  }

  /** The full pass's mesh: it takes the surface's place. */
  async setMeshGlb(buf: ArrayBuffer) {
    const root = await parseGlb(buf, this.theme.surface);
    if (this.mesh) {
      this.scene.remove(this.mesh);
      disposeObject(this.mesh);
    }
    this.mesh = root;
    this.scene.add(root);
    this.setLayers(this.layers);
    this.fit(true);
  }

  /** Shows a splat (.ply bytes) in place of the mesh; `null` goes back to the mesh. */
  async setSplat(buf: ArrayBuffer | null) {
    if (this.splat) {
      this.splat.remove();
      this.splat = null;
    }
    if (this.mesh) this.mesh.visible = this.layers.surface;
    this.showGrid();
    this.applyPlan();
    if (!buf) return;
    const GS = await import('@mkkellogg/gaussian-splats-3d');
    const url = URL.createObjectURL(new Blob([buf]));
    const viewer = new GS.DropInViewer({ gpuAcceleratedSort: false, sharedMemoryForWorkers: false });
    try {
      await viewer.addSplatScene(url, { format: GS.SceneFormat.Ply, showLoadingUI: false, progressiveLoad: false });
    } finally {
      URL.revokeObjectURL(url);
    }
    // Brush trains in the model's own frame, which is the scene's (z up): no turn, unlike glTF.
    this.scene.add(viewer);
    if (this.mesh) this.mesh.visible = false;
    this.splat = {
      object: viewer,
      remove: () => {
        this.scene.remove(viewer);
        void viewer.dispose();
      }
    };
    this.showGrid();
    this.applyPlan();
  }

  /** Shows the dense point cloud (.ply bytes, z up) in place of the mesh. */
  async setCloud(buf: ArrayBuffer) {
    const object = parseCloud(buf, this.theme.surface);
    await this.setSplat(null);
    this.scene.add(object);
    if (this.mesh) this.mesh.visible = false;
    this.splat = {
      object,
      remove: () => {
        this.scene.remove(object);
        disposeObject(object);
      }
    };
    this.showGrid();
    this.applyPlan();
  }

  /** Replaces the mesh shown (another product of the same pass). */
  async swapMeshGlb(buf: ArrayBuffer) {
    await this.setSplat(null);
    const root = await parseGlb(buf, this.theme.surface);
    if (this.mesh) {
      this.scene.remove(this.mesh);
      disposeObject(this.mesh);
    }
    this.mesh = root;
    this.scene.add(root);
    this.setLayers(this.layers);
  }

  /** The 3D view as a JPEG for the project's card and its pass: the canvas only, on the page's background. */
  snapshot(width = 640): Promise<Blob | null> {
    const src = this.renderer.domElement;
    if (!src.width || !src.height) return Promise.resolve(null);
    const out = document.createElement('canvas');
    out.width = width;
    out.height = Math.round((width * src.height) / src.width);
    const ctx = out.getContext('2d');
    if (!ctx) return Promise.resolve(null);
    ctx.fillStyle = getComputedStyle(this.host).backgroundColor || '#0d1014';
    if (ctx.fillStyle === 'rgba(0, 0, 0, 0)') ctx.fillStyle = getComputedStyle(document.body).backgroundColor;
    ctx.fillRect(0, 0, out.width, out.height);
    ctx.drawImage(src, 0, 0, out.width, out.height);
    return new Promise((resolve) => out.toBlob(resolve, 'image/jpeg', 0.85));
  }

  dispose() {
    this.scene.remove(this.planLayer.group);
    this.planLayer.dispose();
    this.splat?.remove();
    cancelAnimationFrame(this.raf);
    this.ro.disconnect();
    this.controls.dispose();
    disposeObject(this.scene);
    for (const t of this.textures.values()) t.dispose();
    this.textures.clear();
    this.markerGeo.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}
