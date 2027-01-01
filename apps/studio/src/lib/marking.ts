// Marking a surveyed point by hand (ADR-0050): what the marking routes answer, and the pixel
// maths. An image pixel is a fractional position in the photograph at its full size, turned as
// the `region` route cuts it, the origin at the top left corner of the top left pixel: the first
// pixel's centre is 0.5, 0.5. It is the frame of `observations.csv`.
// Nothing here takes, or is given, a surveyed position.

export type Px = [number, number];

export interface MarkPointRow {
  label: string;
  role: 'control' | 'check' | 'aside' | null;
  hand: number;
  file: number;
  usable: boolean;
}

export interface MarksOverview {
  reconstruction: string | null;
  /** In the order to mark them. */
  points: MarkPointRow[];
  unused: { label: string; run_id: string; photo_id: string; why: string }[];
  error: string | null;
}

export interface Mark {
  run_id: string | null;
  photo_id: string | null;
  name: string;
  x: number;
  y: number;
  by: 'hand' | 'file';
  residual_px: number | null;
  flagged: boolean;
  unused: string | null;
  shown: 'none' | 'line' | 'ring' | null;
  after_figure: boolean;
  /** The program found its place, at a printed target's centre (ADR-0053). */
  centred?: boolean;
}

export type Guide = { kind: 'line'; points: Px[] } | { kind: 'ring'; centre: Px; radius: number };

export interface Offered {
  run_id: string;
  photo_id: string;
  name: string;
  width: number;
  height: number;
  guide: Guide | null;
}

export interface PointView {
  label: string;
  reconstruction: string | null;
  marks: Mark[];
  quality: {
    photographs: number;
    angle_deg: number | null;
    spread_units: number | null;
    spread_m: number | null;
    why: string | null;
    warning: string | null;
  };
  photographs: Offered[];
  error: string | null;
}

export interface Size {
  width: number;
  height: number;
}

export interface Crop {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** The side of the crop that is zoomed, in image pixels, and CSS pixels per image pixel. */
export const ZOOM_SIDE = 512;
export const ZOOM = 4;

const clamp = (v: number, low: number, high: number) => Math.min(high, Math.max(low, v));

/** A square of `side` about `centre`, moved to stay inside the photograph, on whole pixels. */
export function zoomCrop(centre: Px, size: Size, side = ZOOM_SIDE): Crop {
  const w = Math.min(side, size.width);
  const h = Math.min(side, size.height);
  return {
    x: clamp(Math.round(centre[0] - w / 2), 0, size.width - w),
    y: clamp(Math.round(centre[1] - h / 2), 0, size.height - h),
    w,
    h
  };
}

/** The box of an element as `getBoundingClientRect` gives it, in CSS pixels. The device's pixel
 *  ratio plays no part: the pointer and the box are both in CSS pixels. */
export interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

/** The image pixel under a pointer, inside the region the box shows. */
export function toImage(clientX: number, clientY: number, box: Box, region: Crop): Px {
  return [
    clamp(region.x + ((clientX - box.left) / box.width) * region.w, region.x, region.x + region.w),
    clamp(region.y + ((clientY - box.top) / box.height) * region.h, region.y, region.y + region.h)
  ];
}

/** Where an image pixel stands in the box, in CSS pixels from its top left corner. */
export function toView(p: Px, box: { width: number; height: number }, region: Crop): Px {
  return [((p[0] - region.x) / region.w) * box.width, ((p[1] - region.y) / region.h) * box.height];
}

export const inCrop = (p: Px, r: Crop) => p[0] >= r.x && p[0] <= r.x + r.w && p[1] >= r.y && p[1] <= r.y + r.h;

const STEPS: Record<string, Px> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

/** `p` moved by an arrow key, `step` image pixels, kept inside the photograph; null for another key. */
export function nudge(p: Px, key: string, step: number, size: Size): Px | null {
  const d = STEPS[key];
  if (!d) return null;
  return [clamp(p[0] + d[0] * step, 0, size.width), clamp(p[1] + d[1] * step, 0, size.height)];
}

/** The pending mark after a click in the zoomed view. Nothing is pending before the crop is seen,
 *  and the later clicks of a double click (`detail` above 1) place nothing. */
export function clicked(pending: Px | null, at: Px, loaded: boolean, detail: number): Px | null {
  return loaded && detail <= 1 ? [Math.round(at[0] * 100) / 100, Math.round(at[1] * 100) / 100] : pending;
}

/** The pending mark after an arrow key, begun at `from` where nothing is pending yet; null for
 *  another key, and where nothing can be begun. */
export function nudged(pending: Px | null, from: Px, key: string, step: number, size: Size, loaded: boolean): Px | null {
  return pending || loaded ? nudge(pending ?? from, key, step, size) : null;
}

/** The pending mark once the centre asked about at `asked` is answered: the centre, or null where
 *  none was found or the pending mark is no longer the one asked about. */
export function answered(pending: Px | null, asked: Px, found: Px | null, size: Size): Px | null {
  return found && pending === asked ? stored(found, size) : null;
}

/** What Enter or "Save mark" stores: the pending mark, on a crop that is seen. */
export const saveable = (pending: Px | null, loaded: boolean) => (loaded ? pending : null);

/** What Escape does. */
export const escaping = (pending: Px | null, zoomed: boolean) => (pending ? 'discard' : zoomed ? 'leave' : 'close');

/** Whether a key asks to remove the mark: only from inside the panel, and not while typing. */
export const removalKey = (key: string, inside: boolean, field: boolean) => inside && !field && (key === 'Delete' || key === 'Backspace');

/** Whether the role of this session may change the points, from the status the marking route
 *  answered with: only a refusal says it may not. */
export const mayChange = (status: number | null) => status !== 403;

/** What is stored: a hundredth of a pixel, inside the photograph. */
export function stored(p: Px, size: Size): Px {
  const two = (v: number, most: number) => clamp(Math.round(v * 100) / 100, 0, most);
  return [two(p[0], size.width), two(p[1], size.height)];
}

/** Whether a segment comes into the rectangle (Liang and Barsky). */
function crosses(a: Px, b: Px, r: Crop): boolean {
  let low = 0;
  let high = 1;
  const d = [b[0] - a[0], b[1] - a[1]];
  const sides = [[-d[0], a[0] - r.x], [d[0], r.x + r.w - a[0]], [-d[1], a[1] - r.y], [d[1], r.y + r.h - a[1]]];
  for (const [p, q] of sides) {
    if (p === 0) {
      if (q < 0) return false;
    } else if (p < 0) low = Math.max(low, q / p);
    else high = Math.min(high, q / p);
  }
  return low <= high;
}

/** Whether a guide can be seen in a crop: the line crosses it, or the ring's outline does. */
export function guideShows(guide: Guide, r: Crop): boolean {
  if (guide.kind === 'line') return guide.points.some((p, i) => i > 0 && crosses(guide.points[i - 1], p, r));
  const [cx, cy] = guide.centre;
  const nearest = Math.hypot(cx - clamp(cx, r.x, r.x + r.w), cy - clamp(cy, r.y, r.y + r.h));
  const farthest = Math.hypot(Math.max(cx - r.x, r.x + r.w - cx), Math.max(cy - r.y, r.y + r.h - cy));
  return nearest <= guide.radius && farthest >= guide.radius;
}

export const photoKey = (p: { run_id: string | null; photo_id: string | null }) => `${p.run_id}/${p.photo_id}`;

/** The hand mark of a photograph, the only one a page changes. */
export const handMark = (view: PointView, key: string) => view.marks.find((m) => m.by === 'hand' && photoKey(m) === key) ?? null;

/** The mark drawn on a photograph: the hand's, else the file's. */
export const markOn = (view: PointView, key: string) =>
  handMark(view, key) ?? view.marks.find((m) => photoKey(m) === key && !m.unused) ?? null;

/** The offered photograph `by` steps from the shown one; the first or last where the shown one is
 *  offered no longer. */
export function step(offered: Offered[], key: string | null, by: 1 | -1): Offered | null {
  if (!offered.length) return null;
  const at = offered.findIndex((p) => photoKey(p) === key);
  if (at < 0) return offered[by > 0 ? 0 : offered.length - 1];
  return offered[(at + by + offered.length) % offered.length];
}

/** The label to open at: the first in the order to mark with fewer than two marks, else the first. */
export function firstToMark(points: MarkPointRow[]): string | null {
  return (points.find((p) => p.hand + p.file < 2) ?? points[0])?.label ?? null;
}

export function marksCount(row: Pick<MarkPointRow, 'hand' | 'file'>): string {
  const out = [row.hand ? `${row.hand} by hand` : '', row.file ? `${row.file} from the file` : ''].filter(Boolean);
  return out.join(', ') || 'none';
}

const two = (v: number) => Number(v.toPrecision(2)).toLocaleString('en-US', { useGrouping: false, maximumSignificantDigits: 2 });

export const sentence = (s: string) => `${s[0].toUpperCase()}${s.slice(1)}.`;

/** More than one mark is flagged: the server cannot say which of them is wrong, and nor does the page. */
export const oneIsOff = (view: PointView) => view.marks.filter((m) => m.flagged).length > 1;

/** What the server says the marks fix, in words. A distance is said only where the server gives one
 *  in metres. */
export function qualityLines(view: PointView): string[] {
  const q = view.quality;
  const out = [q.photographs ? `Marked in ${q.photographs} photograph${q.photographs === 1 ? '' : 's'}.` : 'Not marked yet.'];
  if (q.angle_deg !== null) out.push(`Widest angle between them: ${two(q.angle_deg)} degrees.`);
  if (q.spread_m !== null) {
    const m = q.spread_m;
    out.push(`These marks fix the point to about ${m < 1 ? `${two(m * 1000)} mm` : `${two(m)} m`} if every mark is within 1 px of the target.`);
  }
  if (q.photographs && q.why) out.push(sentence(`no position: ${q.why}`));
  if (oneIsOff(view)) out.push('One of these marks is off.');
  if (q.warning) out.push(sentence(q.warning));
  return out;
}

/** The frame a photograph is marked in, where only its stored width and height are known: the
 *  `region` route cuts the whole of the frame and refuses one turned the other way. `cuts` asks it
 *  for the whole photograph at a size and says whether it answered. */
export async function frameSize(stored: Size, cuts: (size: Size) => Promise<boolean>): Promise<Size> {
  if (stored.width === stored.height || (await cuts(stored))) return stored;
  return { width: stored.height, height: stored.width };
}

/** One thing to mark, as the panel lists it: a surveyed point, or one end of a scale bar. */
export interface MarkItem {
  id: string;
  title: string;
  note: string;
}

/** What the marking panel is given to work on: which things, and the routes that mark them. */
export interface MarkSource {
  dialog: string;
  noun: 'point' | 'end';
  /** Said of an item the list does not hold. */
  unlisted: string;
  /** The items in order, and the one to open at where none is asked for. */
  list(signal: AbortSignal): Promise<{ items: MarkItem[]; first: string | null }>;
  view(id: string, signal: AbortSignal): Promise<PointView>;
  put(id: string, mark: { run_id: string; photo_id: string; x: number; y: number; centred?: boolean }): Promise<PointView>;
  remove(id: string, runId: string, photoId: string): Promise<PointView>;
}

const ROLE = { control: 'Control point, places the model', check: 'Check point, held back', aside: 'Set aside, not used' };

export const pointItems = (points: MarkPointRow[]): MarkItem[] =>
  points.map((p, i) => ({
    id: p.label,
    title: p.label,
    note: `${p.role ? ROLE[p.role] : 'No role yet'}. Point ${i + 1} of ${points.length}, in the order to mark them.`
  }));

export interface MarkBarRow {
  id: string;
  name: string;
  aside: boolean;
  ends: Record<'a' | 'b', { usable: number }>;
}

const ENDS = ['a', 'b'] as const;

/** The ends of the bars in the order to go through them: A, B, then the next bar. */
export function barEnds(bars: MarkBarRow[]): (MarkItem & { bar: string; end: 'a' | 'b' })[] {
  return bars
    .flatMap((bar) => ENDS.map((end) => ({ bar, end })))
    .map(({ bar, end }, i) => ({
      id: `${bar.id}/${end}`,
      bar: bar.id,
      end,
      title: `${bar.name}, end ${end.toUpperCase()}`,
      note: `${bar.aside ? 'Set aside by you. ' : ''}End ${i + 1} of ${bars.length * 2}, bar by bar.`
    }));
}

/** The end to open at: of `bar`, or of all bars, the first seen in fewer than two photographs. */
export function firstEnd(bars: MarkBarRow[], bar: string | null): string | null {
  const of = bars.filter((b) => bar === null || b.id === bar);
  const ends = barEnds(of.length ? of : bars);
  const rows = new Map(bars.map((b) => [b.id, b]));
  return (ends.find((e) => rows.get(e.bar)!.ends[e.end].usable < 2) ?? ends[0])?.id ?? null;
}

