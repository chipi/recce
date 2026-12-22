// The 3D scene (RC-05 section 6): z up, cameras as frusta, points coloured by the photographs.
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { Camera, Gap, Snapshot } from './api';

THREE.Object3D.DEFAULT_UP.set(0, 0, 1);

// One colour per run, in order of first appearance: the first run is the accent.
export const RUN_COLOURS = ['#7cc4ff', '#e6e9ef', '#9aa3b2', '#c9d8ff'];
const NEW = new THREE.Color('#ffb36b');
const SETTLE_MS = 1600;

interface Cam {
  group: THREE.Group;
  born: number;
  colour: THREE.Color;
  mats: THREE.Material[];
}

/** A photo id repeats in every run (000001.png), so a camera is keyed by run and photo. */
export function severityColour(level?: string) {
  if (level === 'critical') return '#ff4d4d';
  if (level === 'major') return '#ff8a3d';
  if (level === 'minor') return '#ffcf5c';
  return '#9aa3b2';
}

/** A numbered disc that always faces the viewer and draws over the points it marks. */
function makePin(n: number, colour: string, on: boolean) {
  const size = 128;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const g = canvas.getContext('2d')!;
  g.fillStyle = colour;
  g.beginPath();
  g.arc(size / 2, size / 2, size / 2 - 6, 0, Math.PI * 2);
  g.fill();
  g.lineWidth = on ? 10 : 6;
  g.strokeStyle = on ? '#ffffff' : '#0c0f14';
  g.stroke();
  g.fillStyle = '#0c0f14';
  g.font = 'bold 64px system-ui, sans-serif';
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  g.fillText(String(n), size / 2, size / 2 + 3);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, transparent: true }));
  sprite.renderOrder = 10;
  return sprite;
}

export function camKey(cam: { run_id: string; photo_id: string }) {
  return `${cam.run_id}/${cam.photo_id}`;
}

export class StudioScene {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private cams = new Map<string, Cam>();
  private frustaGroup = new THREE.Group();
  private gapGroup = new THREE.Group();
  private mesh: THREE.Object3D | null = null;
  private points: THREE.Points;
  private posAttr: THREE.BufferAttribute;
  private colAttr: THREE.BufferAttribute;
  private capacity = 0;
  private count = 0;
  private raf = 0;
  private ro: ResizeObserver;
  private fitted = false;
  private frustumDepth = 0.25;

  constructor(private host: HTMLElement) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    host.appendChild(this.renderer.domElement);

    this.scene.background = new THREE.Color('#0d1015');
    this.camera = new THREE.PerspectiveCamera(50, 1, 0.01, 2000);
    this.camera.position.set(3, -3, 2.5);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;

    const grid = new THREE.GridHelper(20, 40, 0x2c3442, 0x1b2029);
    grid.rotation.x = Math.PI / 2; // GridHelper lies in xz; the grid lies in z = 0
    this.scene.add(grid);
    this.scene.add(new THREE.AxesHelper(0.5));
    this.scene.add(new THREE.AmbientLight(0xffffff, 0.9));
    const sun = new THREE.DirectionalLight(0xffffff, 1.4);
    sun.position.set(2, -3, 5);
    this.scene.add(sun);
    this.scene.add(this.frustaGroup, this.gapGroup);

    const geo = new THREE.BufferGeometry();
    this.posAttr = new THREE.BufferAttribute(new Float32Array(0), 3);
    this.colAttr = new THREE.BufferAttribute(new Float32Array(0), 3);
    geo.setAttribute('position', this.posAttr);
    geo.setAttribute('color', this.colAttr);
    this.points = new THREE.Points(
      geo,
      new THREE.PointsMaterial({ size: 3, sizeAttenuation: false, vertexColors: true })
    );
    this.points.frustumCulled = false;
    this.scene.add(this.points);
    this.grow(4096);

    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.resize();
    const loop = () => {
      this.raf = requestAnimationFrame(loop);
      this.tick();
    };
    loop();
  }

  private resize() {
    const w = this.host.clientWidth || 1;
    const h = this.host.clientHeight || 1;
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = '100%';
    this.renderer.domElement.style.height = '100%';
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  private tick() {
    const now = performance.now();
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    for (const c of this.cams.values()) {
      const t = reduce ? 1 : Math.min(1, (now - c.born) / SETTLE_MS);
      if (t < 1 || c.mats[0].userData.settled !== true) {
        const col = NEW.clone().lerp(c.colour, t);
        for (const m of c.mats) (m as THREE.LineBasicMaterial | THREE.MeshBasicMaterial).color.copy(col);
        c.mats[0].userData.settled = t >= 1;
      }
    }
    this.controls.update();
    this.renderer.render(this.scene, this.camera);
  }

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

  appendPoints(xyz: number[], rgb: number[]) {
    const n = Math.floor(xyz.length / 3);
    if (!n) return;
    this.grow(this.count + n);
    const pos = this.posAttr.array as Float32Array;
    const col = this.colAttr.array as Float32Array;
    for (let i = 0; i < n * 3; i++) {
      pos[this.count * 3 + i] = xyz[i];
      col[this.count * 3 + i] = (rgb[i] ?? 200) / 255;
    }
    this.count += n;
    this.points.geometry.setDrawRange(0, this.count);
    this.posAttr.needsUpdate = true;
    this.colAttr.needsUpdate = true;
    this.points.geometry.boundingSphere = null;
  }

  get pointCount() {
    return this.count;
  }

  /** Fetches a camera's thumbnail; set by the page, which holds the token. */
  thumbLoader: ((cam: Camera) => Promise<string | null>) | null = null;

  hasCamera(cam: Camera) {
    return this.cams.has(camKey(cam));
  }

  addCamera(cam: Camera, fresh: boolean, runIndex = 0) {
    const placed = !cam.registered && cam.placed_by === 'prior';
    if ((!cam.registered && !placed) || this.cams.has(camKey(cam))) return;
    const d = this.frustumDepth;
    const k = cam.intrinsics;
    // A photo placed only by the device's pose is drawn grey: the images did not confirm it.
    const colour = new THREE.Color(placed ? '#6b7280' : RUN_COLOURS[runIndex % RUN_COLOURS.length]);
    // OpenCV camera axes: x right, y down, z forward.
    const corner = (u: number, v: number) =>
      new THREE.Vector3(((u - k.cx) / k.fx) * d, ((v - k.cy) / k.fy) * d, d);
    const c = [corner(0, 0), corner(k.width, 0), corner(k.width, k.height), corner(0, k.height)];
    const o = new THREE.Vector3();
    const group = new THREE.Group();

    const rays: THREE.Vector3[] = [];
    for (const p of c) rays.push(o, p);
    const rayMat = new THREE.LineBasicMaterial({ color: colour, transparent: true, opacity: 0.45 });
    group.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(rays), rayMat));

    // The image plane, drawn as a faint fill with no outline (RC-05 section 6).
    const quad = new THREE.BufferGeometry().setFromPoints(c);
    quad.setAttribute('uv', new THREE.Float32BufferAttribute([0, 1, 1, 1, 1, 0, 0, 0], 2));
    quad.setIndex([0, 1, 2, 0, 2, 3]);
    const planeMat = new THREE.MeshBasicMaterial({
      color: colour,
      transparent: true,
      opacity: 0.22,
      side: THREE.DoubleSide,
      depthWrite: false
    });
    group.add(new THREE.Mesh(quad, planeMat));
    if (this.thumbLoader) {
      void this.thumbLoader(cam).then((url) => {
        if (!url) return;
        new THREE.TextureLoader().load(url, (tex) => {
          tex.colorSpace = THREE.SRGBColorSpace;
          planeMat.map = tex;
          // The photograph shows in its own colours; a grey one (placed by prior) stays dimmer.
          planeMat.color.set(placed ? '#8a8f99' : '#ffffff');
          planeMat.opacity = placed ? 0.55 : 0.92;
          planeMat.needsUpdate = true;
        });
      });
    }

    const dotMat = new THREE.MeshBasicMaterial({ color: colour });
    group.add(new THREE.Mesh(new THREE.SphereGeometry(d * 0.06, 10, 8), dotMat));

    group.position.set(cam.position.x, cam.position.y, cam.position.z);
    group.quaternion.set(cam.orientation.x, cam.orientation.y, cam.orientation.z, cam.orientation.w);
    this.frustaGroup.add(group);
    this.cams.set(camKey(cam), {
      group,
      born: fresh ? performance.now() : -SETTLE_MS,
      colour,
      mats: [rayMat, planeMat, dotMat]
    });
  }

  setSnapshot(s: Snapshot, runIndex: (runId: string) => number) {
    this.clearModel();
    this.sizeFrusta(s.cameras);
    for (const c of s.cameras) this.addCamera(c, false, runIndex(c.run_id));
    this.appendPoints(s.points.xyz, s.points.rgb);
    this.fit();
  }

  private sizeFrusta(cams: Camera[]) {
    if (cams.length < 2) return;
    const b = new THREE.Box3();
    for (const c of cams) b.expandByPoint(new THREE.Vector3(c.position.x, c.position.y, c.position.z));
    const diag = b.getSize(new THREE.Vector3()).length();
    if (diag > 0) this.frustumDepth = Math.min(0.5, Math.max(0.08, diag * 0.08));
  }

  private clearModel() {
    for (const c of this.cams.values()) this.frustaGroup.remove(c.group);
    this.cams.clear();
    this.count = 0;
    this.points.geometry.setDrawRange(0, 0);
    this.fitted = false;
  }

  /** Frame the model once there is something to see; later calls only refit when asked. */
  fit(force = false) {
    if (this.fitted && !force) return;
    const box = new THREE.Box3();
    for (const c of this.cams.values()) box.expandByPoint(c.group.position);
    const pos = this.posAttr.array as Float32Array;
    for (let i = 0; i < this.count; i++) box.expandByPoint(new THREE.Vector3(pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]));
    if (this.mesh) box.expandByObject(this.mesh);
    if (box.isEmpty()) return;
    const centre = box.getCenter(new THREE.Vector3());
    const r = Math.max(0.5, box.getSize(new THREE.Vector3()).length() / 2);
    this.controls.target.copy(centre);
    this.camera.position.copy(centre).add(new THREE.Vector3(1.1, -1.5, 0.9).multiplyScalar(r * 1.5));
    this.camera.near = r / 200;
    this.camera.far = r * 100;
    this.camera.updateProjectionMatrix();
    this.fitted = true;
  }

  setGaps(gaps: Gap[], selected: string | null) {
    for (const ch of [...this.gapGroup.children]) {
      this.gapGroup.remove(ch);
    }
    gaps.forEach((g, i) => {
      if (!g.region || g.region.shape !== 'sphere') return;
      const on = g.id === selected;
      const colour = severityColour(g.severity?.level);
      const pin = makePin(i + 1, colour, on);
      pin.position.set(...g.region.centre);
      pin.scale.setScalar(this.frustumDepth * (on ? 1.6 : 1.1));
      this.gapGroup.add(pin);
      if (on) {
        const outline = new THREE.Mesh(
          new THREE.SphereGeometry(g.region.radius, 24, 16),
          new THREE.MeshBasicMaterial({ color: colour, wireframe: true, transparent: true, opacity: 0.35 })
        );
        outline.position.set(...g.region.centre);
        this.gapGroup.add(outline);
      }
    });
  }

  async setMeshGlb(buf: ArrayBuffer) {
    const gltf = await new GLTFLoader().parseAsync(buf, '');
    if (this.mesh) this.scene.remove(this.mesh);
    this.mesh = gltf.scene;
    this.scene.add(this.mesh);
    this.fit(true);
  }

  dispose() {
    cancelAnimationFrame(this.raf);
    this.ro.disconnect();
    this.controls.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}
