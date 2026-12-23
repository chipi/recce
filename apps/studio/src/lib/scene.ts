// The 3D scene (RC-05 section 6, ADR-0001): z up; the device's surface, the walk as a path of
// photo markers, the latest and the picked camera drawn as their photographs, gap pins.
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { Camera, Gap, Snapshot } from './api';

THREE.Object3D.DEFAULT_UP.set(0, 0, 1);

// One colour per run, in order of first appearance: the first run is the accent.
export const RUN_COLOURS = ['#7cc4ff', '#f0b46b', '#b58cff', '#7be0b0'];
export const UNCONFIRMED = '#8a93a3';

// Pins are coloured by kind: each kind asks for a different thing on site.
export const GAP_KINDS: Record<string, { colour: string; label: string }> = {
  not_seen: { colour: '#ff8a3d', label: 'Not seen yet: go there' },
  no_depth: { colour: '#9aa3b2', label: 'No depth back: glass, dark or glossy' },
  few_photos: { colour: '#ffcf5c', label: 'Seen by one photo only' },
  grazing: { colour: '#e07be0', label: 'Seen only at a steep angle' },
  far: { colour: '#5ce0e6', label: 'Seen only from far away' },
  pose_disagreement: { colour: '#ff4d4d', label: 'Photos and tracking disagree' },
  photo_not_joined: { colour: '#ff4d4d', label: 'Photo did not join' },
  thin_angle: { colour: '#e07be0', label: 'Seen from too narrow an angle' }
};

export function gapColour(kind: string) {
  return GAP_KINDS[kind]?.colour ?? '#9aa3b2';
}

/** A numbered disc that always faces the viewer and draws over what it marks. */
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

/** A photo id repeats in every run (000001.png), so a camera is keyed by run and photo. */
export function camKey(cam: { run_id: string; photo_id: string }) {
  return `${cam.run_id}/${cam.photo_id}`;
}

interface Marker {
  cam: Camera;
  mesh: THREE.Mesh;
  runIndex: number;
}

export class StudioScene {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private markers = new Map<string, Marker>();
  private markerGroup = new THREE.Group();
  private pathGroup = new THREE.Group();
  private frustumGroup = new THREE.Group();
  private gapGroup = new THREE.Group();
  private grid: THREE.GridHelper;
  private surface: THREE.Object3D | null = null;
  private mesh: THREE.Object3D | null = null;
  private points: THREE.Points;
  private posAttr: THREE.BufferAttribute;
  private colAttr: THREE.BufferAttribute;
  private capacity = 0;
  private count = 0;
  private raf = 0;
  private ro: ResizeObserver;
  private fitted = false;
  private surfaceFramed = false;
  private scale = 0.25;
  private latest: string | null = null;
  private picked: string | null = null;
  private shownFrusta = '';
  private raycaster = new THREE.Raycaster();
  /** Fetches a camera's thumbnail; set by the page, which holds the token. */
  thumbLoader: ((cam: Camera) => Promise<string | null>) | null = null;
  /** Told when a photo marker is clicked (null: empty space). */
  onPick: ((key: string | null) => void) | null = null;

  constructor(private host: HTMLElement) {
    // Transparent, so the view's own background (a token, per theme) shows behind the model.
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setClearColor(0x000000, 0);
    host.appendChild(this.renderer.domElement);

    this.camera = new THREE.PerspectiveCamera(50, 1, 0.01, 2000);
    this.camera.position.set(3, -3, 2.5);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;

    this.grid = new THREE.GridHelper(20, 20, 0x2c3442, 0x1b2029);
    this.grid.rotation.x = Math.PI / 2; // GridHelper lies in xz; the grid lies in z = floor
    this.scene.add(this.grid);
    this.scene.add(new THREE.AmbientLight(0xffffff, 1.0));
    this.scene.add(this.markerGroup, this.pathGroup, this.frustumGroup, this.gapGroup);

    const geo = new THREE.BufferGeometry();
    this.posAttr = new THREE.BufferAttribute(new Float32Array(0), 3);
    this.colAttr = new THREE.BufferAttribute(new Float32Array(0), 3);
    geo.setAttribute('position', this.posAttr);
    geo.setAttribute('color', this.colAttr);
    this.points = new THREE.Points(geo, new THREE.PointsMaterial({ size: 3, sizeAttenuation: false, vertexColors: true }));
    this.points.frustumCulled = false;
    this.scene.add(this.points);
    this.grow(4096);

    // A click (not a drag) picks the photo marker under the pointer.
    let down: { x: number; y: number } | null = null;
    const el = this.renderer.domElement;
    el.addEventListener('pointerdown', (e) => (down = { x: e.clientX, y: e.clientY }));
    el.addEventListener('pointerup', (e) => {
      if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 5) this.pickAt(e.clientX, e.clientY);
      down = null;
    });

    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.resize();
    const loop = () => {
      this.raf = requestAnimationFrame(loop);
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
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

  replacePoints(xyz: number[], rgb: number[]) {
    this.count = 0;
    this.points.geometry.setDrawRange(0, 0);
    this.appendPoints(xyz, rgb);
  }

  get pointCount() {
    return this.count;
  }

  /** Matched points are the images' check; once there is a surface they are off unless asked. */
  set showPoints(on: boolean) {
    this.points.visible = on;
  }

  hasCamera(cam: Camera) {
    return this.markers.has(camKey(cam));
  }

  /** Adds or updates a photo marker; a photo with no position yet is not drawn. */
  addCamera(cam: Camera, runIndex = 0, latest = false) {
    if (!cam.position || !cam.orientation) return;
    const key = camKey(cam);
    const old = this.markers.get(key);
    if (old) {
      old.cam = cam;
      this.styleMarker(old);
    } else {
      const mesh = new THREE.Mesh(new THREE.SphereGeometry(1, 12, 8), new THREE.MeshBasicMaterial());
      mesh.userData.key = key;
      const m: Marker = { cam, mesh, runIndex };
      this.styleMarker(m);
      this.markers.set(key, m);
      this.markerGroup.add(mesh);
    }
    if (latest) this.latest = key;
    this.redrawPaths();
    this.redrawFrusta();
  }

  /** Confirmed by the images: filled in the run's colour. Placed by the device only: grey ring. */
  private styleMarker(m: Marker) {
    const { cam, mesh } = m;
    mesh.position.set(cam.position!.x, cam.position!.y, cam.position!.z);
    const mat = mesh.material as THREE.MeshBasicMaterial;
    const confirmed = cam.confirmed ?? cam.registered;
    mat.color.set(confirmed ? RUN_COLOURS[m.runIndex % RUN_COLOURS.length] : UNCONFIRMED);
    mat.wireframe = !confirmed;
    mesh.scale.setScalar(this.scale * (confirmed ? 0.09 : 0.07));
  }

  private redrawPaths() {
    for (const ch of [...this.pathGroup.children]) this.pathGroup.remove(ch);
    const byRun = new Map<number, Marker[]>();
    for (const m of this.markers.values()) {
      if (!byRun.has(m.runIndex)) byRun.set(m.runIndex, []);
      byRun.get(m.runIndex)!.push(m);
    }
    for (const [run, list] of byRun) {
      if (list.length < 2) continue;
      list.sort((a, b) => a.cam.photo_id.localeCompare(b.cam.photo_id, undefined, { numeric: true }));
      const pts = list.map((m) => m.mesh.position.clone());
      const line = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(pts),
        new THREE.LineBasicMaterial({ color: RUN_COLOURS[run % RUN_COLOURS.length], transparent: true, opacity: 0.5 })
      );
      this.pathGroup.add(line);
    }
  }

  /** The latest (or the timeline's) photo and the picked one hang as photographs. */
  private redrawFrusta() {
    const now = this.cursorKey ?? this.latest;
    const keys = [...new Set([this.picked, now].filter((k): k is string => !!k && this.markers.has(k)))];
    const sig = keys.map((k) => `${k}:${this.markers.get(k)!.cam.confirmed}:${k === this.picked}`).join('|') + `@${this.scale}`;
    if (sig === this.shownFrusta) return;
    this.shownFrusta = sig;
    for (const ch of [...this.frustumGroup.children]) this.frustumGroup.remove(ch);
    for (const k of keys) this.frustumGroup.add(this.cameraAsPhoto(this.markers.get(k)!, k === this.picked));
  }

  /**
   * A camera is its photo (RC-05 section 6): the photograph hangs where it was taken, with no
   * outline of its own; four hairline rays run from its corners and fade towards the camera's
   * centre, where the marker is the dot. No pyramid edges. The picked photo gets a thin accent
   * edge, the one joining now a thin edge in the new colour, and both stronger rays.
   */
  private cameraAsPhoto(m: Marker, picked: boolean) {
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
    const edge = new THREE.Color(picked ? this.colours.accent : this.colours.fresh);

    const rayAlpha = 0.55;
    const pos: number[] = [];
    const col: number[] = [];
    for (const p of c) {
      pos.push(p.x, p.y, p.z, 0, 0, 0);
      col.push(edge.r, edge.g, edge.b, rayAlpha, edge.r, edge.g, edge.b, 0);
    }
    const rays = new THREE.BufferGeometry();
    rays.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    rays.setAttribute('color', new THREE.Float32BufferAttribute(col, 4));
    group.add(new THREE.LineSegments(rays, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, depthTest: !over })));

    const outline = new THREE.LineLoop(
      new THREE.BufferGeometry().setFromPoints(c),
      new THREE.LineBasicMaterial({ color: edge, transparent: true, opacity: 0.9, depthTest: !over })
    );
    group.add(outline);

    const quad = new THREE.BufferGeometry().setFromPoints(c);
    quad.setAttribute('uv', new THREE.Float32BufferAttribute([0, 1, 1, 1, 1, 0, 0, 0], 2));
    quad.setIndex([0, 1, 2, 0, 2, 3]);
    const planeMat = new THREE.MeshBasicMaterial({ color: edge, transparent: true, opacity: 0.08, side: THREE.DoubleSide, depthWrite: false, depthTest: !over });
    const plane = new THREE.Mesh(quad, planeMat);
    plane.renderOrder = over ? 9 : 2;
    group.add(plane);
    if (this.thumbLoader) {
      void this.thumbLoader(cam).then((url) => {
        if (!url) return;
        new THREE.TextureLoader().load(url, (tex) => {
          tex.colorSpace = THREE.SRGBColorSpace;
          planeMat.map = tex;
          planeMat.color.set('#ffffff');
          // A picked photo is solid; the one joining now lets the room show through a little.
          planeMat.opacity = picked ? 1 : 0.85;
          planeMat.needsUpdate = true;
        });
      });
    }
    group.position.set(cam.position!.x, cam.position!.y, cam.position!.z);
    group.quaternion.set(cam.orientation!.x, cam.orientation!.y, cam.orientation!.z, cam.orientation!.w);
    return group;
  }

  pick(key: string | null) {
    this.picked = key;
    this.redrawFrusta();
  }

  /** Scene colours from the theme's tokens; three.js cannot read CSS variables itself. */
  private colours = { accent: '#7cc4ff', fresh: '#ffb36b', gridMajor: '#2c3442', gridMinor: '#1b2029', surface: '#9aa3b2' };

  setTheme(t: { accent: string; fresh: string; gridMajor: string; gridMinor: string; surface: string }) {
    this.colours = t;
    const mats = (Array.isArray(this.grid.material) ? this.grid.material : [this.grid.material]) as THREE.LineBasicMaterial[];
    // GridHelper colours its lines per vertex: the centre lines in the first colour, the rest in the second.
    const geo = this.grid.geometry;
    const colour = geo.getAttribute('color') as THREE.BufferAttribute;
    const major = new THREE.Color(t.gridMajor);
    const minor = new THREE.Color(t.gridMinor);
    const half = 10;
    for (let i = 0, j = 0, k = -half; i <= 20; i++, k++) {
      const c = k === 0 ? major : minor;
      for (let n = 0; n < 4; n++, j++) colour.setXYZ(j, c.r, c.g, c.b);
    }
    colour.needsUpdate = true;
    for (const m of mats) m.needsUpdate = true;
    this.shownFrusta = '';
    this.redrawFrusta();
  }

  /**
   * The timeline's cursor: only the first `n` photographs in arrival order are drawn, and the
   * n-th hangs as its photograph. null follows the live capture again.
   */
  private cursorKey: string | null = null;
  setCursor(keys: string[] | null) {
    if (keys === null) {
      this.cursorKey = null;
      for (const m of this.markers.values()) m.mesh.visible = true;
    } else {
      const on = new Set(keys);
      for (const [k, m] of this.markers) m.mesh.visible = on.has(k);
      this.cursorKey = keys.length ? keys[keys.length - 1] : null;
    }
    // The whole walk would give away what the cursor has not reached yet.
    this.pathGroup.visible = keys === null && this.markerGroup.visible;
    this.shownFrusta = '';
    this.redrawFrusta();
  }

  /** Turns the photo markers and the walk on or off. */
  set showCameras(on: boolean) {
    this.markerGroup.visible = on;
    this.pathGroup.visible = on && this.cursorKey === null;
  }

  set showGaps(on: boolean) {
    this.gapGroup.visible = on;
  }

  set showSurface(on: boolean) {
    if (this.surface) this.surface.visible = on && !this.mesh;
    if (this.mesh) this.mesh.visible = on;
  }

  /** Brings a point into the middle of the view from where the view already looks. */
  lookAt(centre: [number, number, number], radius = 0.5) {
    const target = new THREE.Vector3(...centre);
    const dir = this.camera.position.clone().sub(this.controls.target).normalize();
    const dist = Math.max(1.5, radius * 6);
    this.controls.target.copy(target);
    this.camera.position.copy(target).add(dir.multiplyScalar(dist));
    this.controls.update();
  }

  /** Metres per screen pixel at the point the view orbits, for the scale bar. */
  metresPerPixel() {
    const d = this.camera.position.distanceTo(this.controls.target);
    const h = this.host.clientHeight || 1;
    return (2 * d * Math.tan((this.camera.fov * Math.PI) / 360)) / h;
  }

  private pickAt(x: number, y: number) {
    const r = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((x - r.left) / r.width) * 2 - 1, -((y - r.top) / r.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    // Markers are tiny; test against a sphere three times their size.
    let best: { key: string; d: number } | null = null;
    for (const m of this.markers.values()) {
      const s = new THREE.Sphere(m.mesh.position, m.mesh.scale.x * 3);
      const hit = this.raycaster.ray.intersectSphere(s, new THREE.Vector3());
      if (hit) {
        const d = hit.distanceTo(this.camera.position);
        if (!best || d < best.d) best = { key: m.mesh.userData.key, d };
      }
    }
    this.onPick?.(best?.key ?? null);
  }

  setSnapshot(s: Snapshot, runIndex: (runId: string) => number) {
    this.clearModel();
    this.sizeTo(s.cameras);
    const placed = s.cameras.filter((c) => c.position);
    for (const c of placed) this.addCamera(c, runIndex(c.run_id));
    this.latest = placed.length ? camKey(placed[placed.length - 1]) : null;
    this.redrawFrusta();
    this.appendPoints(s.points.xyz, s.points.rgb);
    if (typeof s.floor_z === 'number') this.grid.position.z = s.floor_z;
    this.fit();
  }

  /** Marker size and the fallback panel depth follow the size of the walk. */
  private sizeTo(cams: Camera[]) {
    const b = new THREE.Box3();
    for (const c of cams) if (c.position) b.expandByPoint(new THREE.Vector3(c.position.x, c.position.y, c.position.z));
    const diag = b.isEmpty() ? 0 : b.getSize(new THREE.Vector3()).length();
    if (diag > 0) this.scale = Math.min(0.5, Math.max(0.08, diag * 0.08));
  }

  setFloor(z: number | null | undefined) {
    if (typeof z === 'number') this.grid.position.z = z;
  }

  private clearModel() {
    for (const m of this.markers.values()) this.markerGroup.remove(m.mesh);
    this.markers.clear();
    this.redrawPaths();
    this.shownFrusta = '';
    for (const ch of [...this.frustumGroup.children]) this.frustumGroup.remove(ch);
    this.count = 0;
    this.points.geometry.setDrawRange(0, 0);
    this.fitted = false;
  }

  /** Frame the model once there is something to see; later calls only refit when asked. */
  fit(force = false) {
    if (this.fitted && !force) return;
    const box = new THREE.Box3();
    for (const m of this.markers.values()) box.expandByPoint(m.mesh.position);
    if (this.surface) box.expandByObject(this.surface);
    else {
      const pos = this.posAttr.array as Float32Array;
      for (let i = 0; i < this.count; i++) box.expandByPoint(new THREE.Vector3(pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]));
    }
    if (this.mesh) box.expandByObject(this.mesh);
    if (box.isEmpty()) return;
    const centre = box.getCenter(new THREE.Vector3());
    const r = Math.max(0.5, box.getSize(new THREE.Vector3()).length() / 2);
    this.controls.target.copy(centre);
    this.camera.position.copy(centre).add(new THREE.Vector3(0.9, -1.3, 1.2).multiplyScalar(r * 1.3));
    this.camera.near = r / 200;
    this.camera.far = r * 100;
    this.camera.updateProjectionMatrix();
    this.fitted = true;
  }

  /** Looks at the model from a direction (world vector), keeping its framing. */
  viewFrom(dir: [number, number, number]) {
    this.fit(true);
    const r = this.camera.position.distanceTo(this.controls.target);
    const d = new THREE.Vector3(...dir).normalize().multiplyScalar(r);
    this.camera.position.copy(this.controls.target).add(d);
    this.controls.update();
  }

  get markerKeys() {
    return [...this.markers.keys()];
  }

  private lastGaps: Gap[] = [];
  private lastSelected: string | null = null;

  setGaps(gaps: Gap[], selected: string | null) {
    this.lastGaps = gaps;
    this.lastSelected = selected;
    for (const ch of [...this.gapGroup.children]) this.gapGroup.remove(ch);
    gaps.filter((g) => g.status?.state !== 'closed').forEach((g, i) => {
      if (!g.region || g.region.shape !== 'sphere') return;
      const on = g.id === selected;
      const colour = gapColour(g.kind);
      const pin = makePin(i + 1, colour, on);
      pin.position.set(...g.region.centre);
      pin.scale.setScalar(this.scale * (on ? 1.4 : 0.9));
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

  private async parseGlb(buf: ArrayBuffer) {
    const gltf = await new GLTFLoader().parseAsync(buf, '');
    const root = gltf.scene;
    // glTF is y up; the scene is z up.
    root.rotation.x = Math.PI / 2;
    root.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (mesh.isMesh) {
        const hasColour = !!mesh.geometry.getAttribute('color');
        // Only the side that faced the phone is drawn: from outside a room the near walls vanish
        // and the inside shows, like a dollhouse.
        mesh.material = new THREE.MeshBasicMaterial({ vertexColors: hasColour, color: hasColour ? 0xffffff : 0x9aa3b2, side: THREE.FrontSide });
      }
    });
    return root;
  }

  /** The preview's surface from the device's depth; replaces the previous one. */
  async setSurfaceGlb(buf: ArrayBuffer) {
    const root = await this.parseGlb(buf);
    if (this.surface) this.scene.remove(this.surface);
    this.surface = root;
    this.scene.add(root);
    this.points.visible = false;
    // The surface is larger than the walk: frame it once when it first arrives, then leave the
    // view to the person.
    // Pins and markers follow the size of what is drawn, not only of the walk.
    const diag = new THREE.Box3().setFromObject(root).getSize(new THREE.Vector3()).length();
    const scale = Math.min(0.5, Math.max(0.08, diag * 0.04));
    if (scale > this.scale) {
      this.scale = scale;
      for (const m of this.markers.values()) this.styleMarker(m);
      this.shownFrusta = '';
      this.redrawFrusta();
      this.setGaps(this.lastGaps, this.lastSelected);
    }
    this.fit(!this.surfaceFramed);
    this.surfaceFramed = true;
  }

  get hasSurface() {
    return this.surface !== null;
  }

  /** The full pass's mesh: it takes the surface's place. */
  async setMeshGlb(buf: ArrayBuffer) {
    const root = await this.parseGlb(buf);
    if (this.mesh) this.scene.remove(this.mesh);
    if (this.surface) this.surface.visible = false;
    this.mesh = root;
    this.scene.add(root);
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
