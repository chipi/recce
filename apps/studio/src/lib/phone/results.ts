// The phone's results page, without its drawing: which products a pass offers, what it says of the
// pass in a line, the photographs it did not place, and where a cloud or a splat lies.
import type { PassCamera } from '../pass.ts';
import { FROM, viewDirection, type Shot } from '../sceneFit.ts';
import type { Outcome } from '../placement.ts';
import { fromGps } from '../stats.ts';

export type ProductId = 'mesh' | 'points' | 'splat';

export interface PhoneProduct {
  id: ProductId;
  state: 'ready' | 'running' | 'failed';
  /** The light copy; null until it has been made. */
  bytes: number | null;
  full_bytes: number | null;
  /** The original, as the files route takes it. */
  path: string | null;
  error?: string;
  /** The datasheet's kind of a ready product. */
  kind?: string;
  /** `path` is the lighter copy the Studio draws, not the file as built. */
  viewing?: boolean;
  /** Carried over from an earlier pass. */
  carried?: boolean;
  /** The step of a failed product. */
  step?: string;
}

export interface Unplaced {
  run_id: string;
  photo_id: string;
  name?: string;
  said?: string;
}

export interface Photographs {
  made_at: string | null;
  sent: number;
  /** Absent for a pass at the phone's poses: it matched nothing. */
  placed?: number;
  added: number;
  removed: number;
  unplaced: Unplaced[];
}

export interface PhoneSummary {
  name: string;
  pass: { reconstruction: string; made_at: string | null } | null;
  running: boolean;
  products: PhoneProduct[];
  warnings: string[];
  outcome?: Outcome | null;
  photographs?: Photographs | null;
  /** The pass in a line, where it says nothing of single photographs: shown as it is. */
  line?: string | null;
  viewpoint?: PassCamera | null;
  up?: boolean;
  preview?: { photos?: number; registered?: number } | null;
}

const LABELS: Record<ProductId, string> = { mesh: 'Mesh', points: 'Points', splat: 'Splat' };
// The Studio's names, by the datasheet's kind and by the pass's step.
const KINDS: Record<string, string> = { mesh: 'Mesh', mesh_textured: 'Textured mesh', mesh_dense: 'Dense mesh' };
const STEPS: Record<string, string> = { fused: 'Mesh', textured: 'Textured mesh', dense: 'Dense mesh', splat: 'Splat' };
export const noun = (offer: { label: string }) => offer.label.toLowerCase();

export interface Offer extends PhoneProduct {
  label: string;
  /** Why it cannot be shown, when it cannot. */
  note: string;
}

export function offers(summary: PhoneSummary): Offer[] {
  return (['mesh', 'points', 'splat'] as const).flatMap((id) => {
    const p = summary.products.find((x) => x.id === id);
    if (!p) return [];
    const label = KINDS[p.kind ?? ''] ?? LABELS[id];
    const note =
      p.state === 'running'
        ? `${label} ${id === 'points' ? 'are' : 'is'} being made`
        : p.state === 'failed'
          ? `${STEPS[p.step ?? ''] ?? label} failed: ${p.error || 'no reason given'}`
          : '';
    return [{ ...p, label, note }];
  });
}

export const firstShown = (list: Offer[]) => list.find((o) => o.state === 'ready')?.id ?? null;

export const megabytes = (bytes: number) => `${Math.max(1, Math.round(bytes / 1e6))} MB`;

const whole = (offer: Offer) => `${offer.viewing ? 'viewing copy of the' : 'full'} ${noun(offer)}`;

export function fullLabel(offer: Offer) {
  const size = offer.full_bytes ? ` · ${megabytes(offer.full_bytes)}` : '';
  return `Load the ${whole(offer)}${size}`;
}

/** A light copy says it is one: its holes can be closed and its thin walls gone. */
export function lightLabel(offer: Offer) {
  const size = offer.full_bytes ? `, ${megabytes(offer.full_bytes)}` : '';
  return offer.path ? `Light copy · load the ${whole(offer)}${size}` : 'Light copy';
}

/** What to say when the Studio cannot give the light copy. */
export const refusedWords = (reason: string) => `The light copy could not be made: ${reason}`;

/** The phone's pages have none of the Studio's bars, keys or commands. */
export const isBare = (path: string) => path.startsWith('/phone/');

export const carriedWords = (offer: Offer) => (offer.carried ? `${offer.label} from an earlier pass` : '');

/** What a pass that offers no product is; `cameras` is how many it solved. */
export function bareWords(cameras: number) {
  if (!cameras) return 'This pass has no product to show. Add one in the Studio.';
  return `Cameras only: where ${photos(cameras)} ${cameras === 1 ? 'was' : 'were'} taken, and the points they share. No mesh or splat was made. Add one in the Studio.`;
}

/** The direction a model is first seen from: the side the photographs were taken from. */
export function openFrom(cameras: PassCamera[], box: Box, upKnown: boolean): [number, number, number] {
  // OpenCV axes: the third column of camera-to-world looks forward.
  const shots: Shot[] = cameras.map((c) => ({ position: c.position, forward: [c.rotation[0][2], c.rotation[1][2], c.rotation[2][2]] }));
  return viewDirection(shots, box, upKnown ? [0, 0, 1] : null) ?? FROM;
}

/** What the pass says it does not know, as the datasheet words it. */
export function limitsOf(sheet: object | null): string[] {
  const said = (sheet as { limits?: unknown } | null)?.limits;
  const limits = Array.isArray(said) ? said : [];
  return limits.filter((l): l is string => typeof l === 'string' && !!l);
}

export const limitsWords = (n: number) => `${n} ${n === 1 ? 'thing' : 'things'} this model does not know`;

export function sizeWords(state: string | undefined, checked = false, gps = false) {
  // Markers are trusted to have been printed at 100% and to lie flat: nothing checked that.
  if (state === 'scaled-by-markers') return 'sized from markers';
  if (checked || state === 'metric-checked') return 'size checked';
  if (state === 'from-reference') return 'size from a given distance';
  if (state === 'from-bars') return 'size from scale bars';
  if (state === 'from-points') return 'size from control points';
  if (state === 'metric-from-priors') return gps ? "size from the photographs' GPS" : "size from the phone's positions";
  return 'size unknown';
}

export function placedWords(
  photographs: Pick<Photographs, 'placed' | 'sent'> | null | undefined,
  registration?: { photos?: number; registered?: number }
) {
  const placed = photographs?.placed ?? registration?.registered;
  const of = photographs?.sent ?? registration?.photos;
  if (typeof placed !== 'number' || typeof of !== 'number') return '';
  return `${placed} of ${of} photographs placed`;
}

interface Sheet {
  scale?: { state?: string; gps?: { usable?: boolean } };
  registration?: unknown;
}

export function summaryLine(
  sheet: Sheet | null,
  sized: { state: string; checked: boolean; gps?: boolean } | null,
  photographs: Photographs | null | undefined,
  said?: string | null
) {
  if (said) return said;
  if (!sheet) return '';
  const registration = sheet.registration as { photos?: number; registered?: number } | undefined;
  const size = sizeWords(sized?.state ?? sheet.scale?.state, sized?.checked, fromGps(sized, sheet));
  return [placedWords(photographs, registration), size].filter(Boolean).join(' · ');
}

export function madeWords(madeAt: string | null | undefined, timeZone?: string) {
  if (!madeAt) return '';
  const at = new Date(madeAt);
  if (Number.isNaN(at.getTime())) return '';
  const day = at.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone });
  const time = at.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', timeZone });
  return `${day} ${time}`;
}

const photos = (n: number) => `${n} ${n === 1 ? 'photograph' : 'photographs'}`;

export function warningLines(summary: PhoneSummary) {
  const added = summary.photographs?.added ?? 0;
  const removed = summary.photographs?.removed ?? 0;
  const since = [added ? `${photos(added)} added` : '', removed ? `${removed} deleted or rejected` : ''].filter(Boolean);
  return [
    ...(since.length ? [`Out of date: ${since.join(', ')} since`] : []),
    ...(summary.pass && summary.running ? ['A job is running: these are the last results'] : []),
    ...summary.warnings
  ];
}

export function unplacedRows(photographs: Photographs | null | undefined) {
  return (photographs?.unplaced ?? []).map((u) => ({
    key: `${u.run_id}/${u.photo_id}`,
    run: u.run_id,
    photo: u.photo_id,
    name: u.name || u.photo_id,
    said: u.said || 'The pass does not say why.'
  }));
}

export function noPassLines(summary: PhoneSummary) {
  const preview = placedWords(null, summary.preview ?? undefined);
  return [
    'No full pass yet',
    ...(summary.running ? ['A full pass is running'] : []),
    ...(preview ? [`Preview: ${preview}`] : [])
  ];
}

export type Box = { min: [number, number, number]; max: [number, number, number] };

const SIZES: Record<string, number> = { float: 4, float32: 4, uchar: 1, uint8: 1, char: 1, int8: 1, short: 2, ushort: 2, int: 4, uint: 4, double: 8, float64: 8 };

/** The extent of a binary PLY's vertices without its stray ones: per axis the middle 90%. */
export function plyBox(buf: ArrayBuffer): Box | null {
  const head = new TextDecoder().decode(new Uint8Array(buf, 0, Math.min(buf.byteLength, 65536)));
  const end = head.indexOf('end_header\n');
  if (end < 0) return null;
  let count = 0;
  let stride = 0;
  const at: Record<string, number> = {};
  for (const line of head.slice(0, end).split('\n')) {
    const [word, type, name] = line.split(/\s+/);
    if (word === 'element' && type === 'vertex') count = Number(name);
    if (word !== 'property') continue;
    if (!SIZES[type]) return null;
    if (type === 'float' || type === 'float32') at[name] = stride;
    stride += SIZES[type];
  }
  const start = end + 'end_header\n'.length;
  if (at.x === undefined || at.y === undefined || at.z === undefined || !count) return null;
  if (start + count * stride > buf.byteLength) return null;
  const data = new DataView(buf, start);
  const step = Math.max(1, Math.floor(count / 20000));
  const axes: number[][] = [[], [], []];
  for (let i = 0; i < count; i += step) {
    const xyz = [at.x, at.y, at.z].map((o) => data.getFloat32(i * stride + o, true));
    if (xyz.every(Number.isFinite)) xyz.forEach((v, axis) => axes[axis].push(v));
  }
  return middle(axes);
}

function middle(axes: number[][]): Box | null {
  if (!axes[0].length) return null;
  for (const a of axes) a.sort((p, q) => p - q);
  const q = (f: number) => axes.map((a) => a[Math.floor(f * (a.length - 1))]) as [number, number, number];
  return { min: q(0.05), max: q(0.95) };
}

interface Gltf {
  nodes?: { mesh?: number; children?: number[]; translation?: number[]; scale?: number[]; rotation?: number[]; matrix?: number[] }[];
  meshes?: { primitives: { attributes: { POSITION: number } }[] }[];
  accessors: { bufferView: number; byteOffset?: number; componentType: number; count: number }[];
  bufferViews: { byteOffset?: number; byteStride?: number }[];
}

/** The same extent of a GLB's mesh, in the scene's z-up frame; null for a layout this does not
    read (turned or nested nodes), where the scene's own Fit serves. */
export function glbBox(buf: ArrayBuffer): Box | null {
  if (buf.byteLength < 20) return null;
  const head = new DataView(buf);
  if (head.getUint32(0, true) !== 0x46546c67) return null;
  const length = head.getUint32(12, true);
  const doc = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 20, length))) as Gltf;
  const base = 20 + length + 8;
  const axes: number[][] = [[], [], []];
  for (const node of doc.nodes ?? []) {
    if (node.rotation || node.matrix?.some((v, i) => v !== (i % 5 ? 0 : 1))) return null;
    if (node.children?.length && (node.translation || node.scale)) return null;
    if (node.mesh === undefined) continue;
    for (const primitive of doc.meshes?.[node.mesh]?.primitives ?? []) {
      const a = doc.accessors[primitive.attributes.POSITION];
      const view = doc.bufferViews[a.bufferView];
      const wide = a.componentType === 5126 ? 4 : a.componentType === 5123 ? 2 : 0;
      if (!wide) return null;
      const stride = view.byteStride ?? 3 * wide;
      const start = base + (view.byteOffset ?? 0) + (a.byteOffset ?? 0);
      const step = Math.max(1, Math.floor(a.count / 20000));
      for (let i = 0; i < a.count; i += step) {
        const [x, y, z] = [0, 1, 2].map((axis) => {
          const at = start + i * stride + axis * wide;
          const raw = wide === 4 ? head.getFloat32(at, true) : head.getUint16(at, true);
          return raw * (node.scale?.[axis] ?? 1) + (node.translation?.[axis] ?? 0);
        });
        // glTF is y up.
        axes[0].push(x);
        axes[1].push(-z);
        axes[2].push(y);
      }
    }
  }
  return middle(axes);
}

/** The segment `StudioScene.frameSegment` frames the box with: all of it, on a narrow screen too. */
export function framing(box: Box): [[number, number, number], [number, number, number]] {
  const centre = box.min.map((v, i) => (v + box.max[i]) / 2) as [number, number, number];
  const half = Math.max(0.15, Math.hypot(...box.max.map((v, i) => v - box.min[i])) * 0.27);
  return [
    [centre[0] - half, centre[1], centre[2]],
    [centre[0] + half, centre[1], centre[2]]
  ];
}

export function isDoubleTap(last: { x: number; y: number; t: number } | null, now: { x: number; y: number; t: number }) {
  return !!last && now.t - last.t < 320 && Math.hypot(now.x - last.x, now.y - last.y) < 32;
}
