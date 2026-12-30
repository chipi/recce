// The plan's 3D parts: the rough surface with its weak parts tinted, the regions, the arcs, the
// spots to stand on and the photographs. StudioScene owns one; plan.ts decides what is in it.
import * as THREE from 'three';
import { PLYLoader } from 'three/examples/jsm/loaders/PLYLoader.js';
import { arrow, isWeak, type PlanDrawing } from './plan.ts';
import type { V3 } from './nextPass.ts';

export interface PlanColours {
  weak: string;
  stand: string;
  photo: string;
  seen: string;
}

export interface WeakRule {
  few_views: number;
  narrow_deg: number;
}

/** What is drawn of a task that is not the one in focus. */
const FAINT = 0.28;

/** How much of the amber lies on a weak part: the picture under it stays readable. */
const TINT = 0.42;

/** The pass's rough surface (.ply bytes), in its own colours until it is tinted. */
export function parseRough(buf: ArrayBuffer) {
  const loader = new PLYLoader();
  loader.setCustomPropertyNameMapping({ evidence: ['views', 'angle'] });
  const geometry = loader.parse(buf);
  // Seen from either side: the surface is open, and a region is often looked at from behind.
  return new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ vertexColors: geometry.hasAttribute('color'), side: THREE.DoubleSide }));
}

export class PlanLayer {
  readonly group = new THREE.Group();
  private surface: THREE.Mesh | null = null;
  private own: THREE.TypedArray | null = null;
  private marks = new THREE.Group();
  private disc: THREE.Texture | null = null;
  private ring: THREE.Texture | null = null;
  private colours: PlanColours = { weak: '#ffb000', stand: '#5ee0a0', photo: '#7cc4ff', seen: '#ffffff' };
  private rule: WeakRule | null = null;
  private drawn: PlanDrawing | null = null;

  constructor() {
    this.group.add(this.marks);
    this.group.visible = false;
  }

  /** The plan is open. */
  get on() {
    return this.group.visible;
  }

  get rough() {
    return this.surface;
  }

  setColours(colours: PlanColours) {
    this.colours = colours;
    this.tint();
    this.redraw();
  }

  setRough(buf: ArrayBuffer | null, rule: WeakRule | null) {
    if (this.surface) {
      this.group.remove(this.surface);
      this.surface.geometry.dispose();
      (this.surface.material as THREE.Material).dispose();
      this.surface = null;
      this.own = null;
    }
    this.rule = rule;
    if (!buf) return;
    this.surface = parseRough(buf);
    const colour = this.surface.geometry.getAttribute('color');
    this.own = colour ? (colour.array as THREE.TypedArray).slice() : null;
    this.group.add(this.surface);
    this.tint();
  }

  /** The heights of the surface's vertices. */
  heights(): number[] {
    const pos = this.surface?.geometry.getAttribute('position');
    if (!pos) return [];
    const step = Math.max(1, Math.floor(pos.count / 20000));
    const out: number[] = [];
    for (let i = 0; i < pos.count; i += step) out.push(pos.getZ(i));
    return out;
  }

  private tint() {
    const colour = this.surface?.geometry.getAttribute('color') as THREE.BufferAttribute | undefined;
    const evidence = this.surface?.geometry.getAttribute('evidence');
    if (!colour || !evidence || !this.own || !this.rule) return;
    const amber = new THREE.Color(this.colours.weak);
    // The loader keeps colours as bytes: they are read and written through the attribute.
    colour.array.set(this.own);
    const mix = (own: number, to: number) => own + (to - own) * TINT;
    for (let i = 0; i < colour.count; i++) {
      if (!isWeak(evidence.getX(i), evidence.getY(i), this.rule)) continue;
      colour.setXYZ(i, mix(colour.getX(i), amber.r), mix(colour.getY(i), amber.g), mix(colour.getZ(i), amber.b));
    }
    colour.needsUpdate = true;
  }

  show(drawing: PlanDrawing | null) {
    this.drawn = drawing;
    this.group.visible = !!drawing;
    this.redraw();
  }

  private clear() {
    for (const child of [...this.marks.children]) {
      this.marks.remove(child);
      const drawn = child as THREE.Mesh;
      // A sprite's geometry is shared by every sprite there is.
      if (!(child as THREE.Sprite).isSprite) drawn.geometry?.dispose();
      (drawn.material as THREE.Material).dispose();
    }
  }

  private redraw() {
    this.clear();
    const d = this.drawn;
    if (!d) return;
    for (const m of d.marks) {
      if (m.radius === null) continue;
      const sprite = new THREE.Sprite(
        new THREE.SpriteMaterial({
          map: this.ringTexture(),
          color: m.state === 'fixed' ? this.colours.stand : this.colours.weak,
          transparent: true,
          opacity: m.state === 'fixed' || m.id === d.focus ? 1 : FAINT,
          depthTest: false
        })
      );
      sprite.position.set(...m.at);
      // A region, not a point: as large as the pass says the place is.
      sprite.scale.setScalar(m.radius * 2);
      sprite.renderOrder = 6;
      this.marks.add(sprite);
    }
    for (const arc of d.arcs) this.marks.add(this.arc(arc.points, arc.id === d.focus));
    this.dots(d.photos, this.colours.photo, 8, 7);
    this.dots(d.seen, this.colours.seen, 13, 8);
    this.dots(d.stands.map((s) => s.position), this.colours.stand, 15, 9);
    const lines = d.stands.flatMap((s) => arrow(s).flat());
    if (lines.length) {
      const line = new THREE.LineSegments(
        new THREE.BufferGeometry().setFromPoints(lines.map((p) => new THREE.Vector3(...p))),
        new THREE.LineBasicMaterial({ color: this.colours.stand, transparent: true, depthTest: false })
      );
      line.renderOrder = 9;
      this.marks.add(line);
    }
  }

  private arc(points: V3[], focus: boolean) {
    const curve = new THREE.CatmullRomCurve3(points.map((p) => new THREE.Vector3(...p)));
    const thick = curve.getLength() * (focus ? 0.007 : 0.004);
    const mesh = new THREE.Mesh(
      new THREE.TubeGeometry(curve, points.length * 2, thick, 6),
      new THREE.MeshBasicMaterial({ color: this.colours.weak, transparent: true, opacity: focus ? 0.9 : FAINT, depthTest: false })
    );
    mesh.renderOrder = 6;
    return mesh;
  }

  /** Dots of one size on screen, however near. */
  private dots(at: V3[], colour: string, pixels: number, order: number) {
    if (!at.length) return;
    const points = new THREE.Points(
      new THREE.BufferGeometry().setFromPoints(at.map((p) => new THREE.Vector3(...p))),
      new THREE.PointsMaterial({
        color: colour,
        size: pixels * Math.min(window.devicePixelRatio, 2),
        sizeAttenuation: false,
        map: this.discTexture(),
        alphaTest: 0.5,
        transparent: true,
        depthTest: false
      })
    );
    points.renderOrder = order;
    this.marks.add(points);
  }

  private discTexture() {
    return (this.disc ??= painted((g, size) => {
      g.beginPath();
      g.arc(size / 2, size / 2, size / 2 - 2, 0, Math.PI * 2);
      g.fill();
    }));
  }

  private ringTexture() {
    return (this.ring ??= painted((g, size) => {
      g.beginPath();
      g.arc(size / 2, size / 2, size / 2 - 3, 0, Math.PI * 2);
      g.globalAlpha = 0.14;
      g.fill();
      g.globalAlpha = 1;
      g.lineWidth = 3;
      g.setLineDash([12, 9]);
      g.stroke();
    }));
  }

  dispose() {
    this.clear();
    this.setRough(null, null);
    this.disc?.dispose();
    this.ring?.dispose();
  }
}

/** White, so that a material's colour is the colour drawn. */
function painted(paint: (g: CanvasRenderingContext2D, size: number) => void) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 128;
  const g = canvas.getContext('2d')!;
  g.fillStyle = g.strokeStyle = '#ffffff';
  paint(g, 128);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}
