// Numbers the panels show, as pure functions of the project state.
import type { Camera, EngineStat, Gap } from './api.ts';

export interface Stat {
  n: number;
  median: number;
  p95: number;
  max: number;
}

/** Median, 95th percentile and maximum of a sample (nearest rank). */
export function stat(v: number[]): Stat | null {
  if (!v.length) return null;
  const a = [...v].sort((x, y) => x - y);
  const q = (p: number) => a[Math.min(a.length - 1, Math.floor(p * a.length))];
  return { n: a.length, median: q(0.5), p95: q(0.95), max: a[a.length - 1] };
}

/** The engine's own latency record, seconds, as the same shape in milliseconds. */
export function fromEngine(s: EngineStat | null | undefined): Stat | null {
  return s ? { n: s.n, median: s.median_s * 1000, p95: s.p95_s * 1000, max: s.max_s * 1000 } : null;
}

export function median(v: number[]): number | null {
  if (!v.length) return null;
  const a = [...v].sort((x, y) => x - y);
  return a[Math.floor(a.length / 2)];
}

export function isMetric(scaleState: string) {
  return scaleState.startsWith('metric') || ['scaled-by-markers', 'from-markers', 'from-reference', 'from-bars', 'from-points'].includes(scaleState);
}

/** Whether a `metric-from-priors` size is the files' GPS: the scale answer says, else the datasheet. */
export function fromGps(sized: { gps?: boolean } | null | undefined, sheet?: { scale?: { gps?: { usable?: boolean } } } | null) {
  return sized ? !!sized.gps : !!sheet?.scale?.gps?.usable;
}

/** RC-05 section 7.7, the scale chip's short form. */
export function scaleShort(scaleState: string, gps = false) {
  if (scaleState === 'metric-from-priors') return gps ? "Size from the photographs' GPS" : "Size from the phone's positions";
  if (scaleState === 'scaled-by-markers' || scaleState === 'from-markers') return 'Sized from markers';
  if (scaleState === 'from-reference') return 'From your distance';
  if (scaleState === 'from-bars') return 'From scale bars';
  if (scaleState === 'from-points') return 'From control points';
  if (scaleState.startsWith('metric')) return 'In metres';
  if (scaleState === 'unknown') return 'Scale not read yet';
  return 'Size unknown';
}

const BAR_STEPS = [0.01, 0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 20, 50, 100];

/** The longest round length that fits in `maxPx`, and its width in pixels. */
export function scaleBar(metresPerPx: number, maxPx = 120): { px: number; label: string } | null {
  if (!(metresPerPx > 0)) return null;
  const max = metresPerPx * maxPx;
  const m = [...BAR_STEPS].reverse().find((v) => v <= max) ?? BAR_STEPS[0];
  return { px: m / metresPerPx, label: m < 1 ? `${Math.round(m * 100)} cm` : `${m} m` };
}

/** The photograph taken nearest the gap: where to stand (RC-05 section 7.4). */
export function standFor(g: Gap, cams: Camera[]): { cam: Camera; distance: number } | null {
  const c = g.region?.centre;
  if (!c) return null;
  let best: { cam: Camera; distance: number } | null = null;
  for (const cam of cams) {
    const p = cam.position;
    if (!p) continue;
    const d = Math.hypot(p.x - c[0], p.y - c[1], p.z - c[2]);
    if (!best || d < best.distance) best = { cam, distance: d };
  }
  return best;
}

/** A nested document as dotted key, readable value rows. */
export function flat(o: unknown, prefix = ''): [string, string][] {
  if (o === null || typeof o !== 'object' || Array.isArray(o)) {
    if (!prefix) return [];
    const v = Array.isArray(o) ? o.map((x) => (typeof x === 'object' ? JSON.stringify(x) : String(x))).join('; ') : String(o);
    return [[prefix, v]];
  }
  return Object.entries(o as Record<string, unknown>).flatMap(([k, v]) => flat(v, prefix ? `${prefix}.${k}` : k));
}

/** "today, 14:05", "yesterday", "3 days ago" or a date. */
export function when(iso: string, now = Date.now()) {
  const d = new Date(iso);
  // Calendar days, not 24 hours: last night at 23:00 is yesterday this morning.
  const midnight = (t: number) => new Date(new Date(t).toDateString()).getTime();
  const days = Math.round((midnight(now) - midnight(d.getTime())) / 86400000);
  if (days < 1) return `today, ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
  if (days < 2) return 'yesterday';
  if (days < 14) return `${days} days ago`;
  return d.toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' });
}

export function rebuildWords({ done, total }: { done: number; total: number }) {
  return `Rebuilding the preview: ${done} of ${total} ${total === 1 ? 'photograph' : 'photographs'}`;
}

/** A count for a narrow column; give the exact number beside it, in a title. */
export const shortCount = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} M` : n.toLocaleString());
