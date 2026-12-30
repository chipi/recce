// How the 3D view frames what it shows: the box to frame, and how far back the camera stands.

type V3 = [number, number, number];

const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a: V3, b: V3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: V3, b: V3): V3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (a: V3): V3 => {
  const n = Math.hypot(...a) || 1;
  return [a[0] / n, a[1] / n, a[2] / n];
};

/** What is left out on each side of each axis: stray fragments and far points. */
export const TRIM = 0.02;
/** The share of the view's width and height the framed box may fill. */
export const FILL = 0.9;

/** The box of the middle of the points on each axis; null with fewer than eight. */
export function trimmedBox(xs: number[], ys: number[], zs: number[], trim = TRIM): { min: V3; max: V3 } | null {
  if (xs.length < 8) return null;
  const q = (a: number[], f: number) => [...a].sort((p, r) => p - r)[Math.round(f * (a.length - 1))];
  return {
    min: [q(xs, trim), q(ys, trim), q(zs, trim)],
    max: [q(xs, 1 - trim), q(ys, 1 - trim), q(zs, 1 - trim)]
  };
}

/**
 * The vertical field of view, radians, that holds a whole photograph seen along its axis, in a view
 * of `aspect`. The principal point need not be the middle, so each side reaches as far as the
 * farther edge. `turned`: the photograph's width runs up the view.
 */
export function photoFov(
  k: { fx: number; fy: number; cx: number; cy: number; width: number; height: number },
  aspect: number,
  turned: boolean
): number {
  let [wide, high] = [Math.max(k.cx, k.width - k.cx) / k.fx, Math.max(k.cy, k.height - k.cy) / k.fy];
  if (turned) [wide, high] = [high, wide];
  return 2 * Math.atan(Math.max(high, wide / aspect));
}

/**
 * How far from the box's centre, along `dir`, a camera looking back at the centre must stand for
 * every corner to lie within `fill` of the view. A sphere around the box stands too far back for
 * a flat model seen at a slant, and a fixed share of that distance cuts its near edge off.
 */
export function fitDistance(box: { min: V3; max: V3 }, dir: V3, up: V3, vfov: number, aspect: number, fill = FILL): number {
  const centre: V3 = [(box.min[0] + box.max[0]) / 2, (box.min[1] + box.max[1]) / 2, (box.min[2] + box.max[2]) / 2];
  const back = unit(dir);
  const right = unit(cross(up, back));
  const above = cross(back, right);
  const tanV = Math.tan(vfov / 2) * fill;
  const tanH = Math.tan(vfov / 2) * aspect * fill;
  let far = 0;
  for (const x of [box.min[0], box.max[0]])
    for (const y of [box.min[1], box.max[1]])
      for (const z of [box.min[2], box.max[2]]) {
        const c = sub([x, y, z], centre);
        const toward = dot(c, back);
        far = Math.max(far, toward + Math.abs(dot(c, right)) / tanH, toward + Math.abs(dot(c, above)) / tanV);
      }
  return far;
}

/** The direction a view opens from when the photographs name no side, for a z-up model. */
export const FROM: V3 = [0.9, -1.3, 1.2];
/** With fewer photographs a side is chance. */
export const FEW = 3;
/** The least length of the photographs' mean direction that names a side. Unit directions spread
    evenly over an arc of 2a have a mean of length sin(a)/a: 0.5 is an arc of about 217 degrees, so
    a half circle (0.64) is a side and three quarters of one (0.3) goes round. */
export const ONE_SIDE = 0.5;
/** Degrees above the horizon: a level photograph of a wall is still looked at a little from above,
    and a steep one not so steeply that the wall is a line. */
export const LOW = 20;
export const HIGH = 60;
/** With no up there is no horizon; the view's own axis is still kept clear of, where orbiting locks. */
export const POLE = 80;

/** A photograph: where it was taken, and the unit vector it looked along where that is known. */
export interface Shot {
  position: V3;
  forward?: V3 | null;
}

/**
 * The direction, from the model's centre, to open the view from: the side the photographs were
 * taken from. Null keeps FROM. A photograph says where its viewer stood by looking back along
 * itself, which holds inside a room, where the position alone says nothing.
 */
export function viewDirection(shots: Shot[], box: { min: V3; max: V3 }, up: V3 | null): V3 | null {
  if (shots.length < FEW) return null;
  const centre: V3 = [(box.min[0] + box.max[0]) / 2, (box.min[1] + box.max[1]) / 2, (box.min[2] + box.max[2]) / 2];
  const sum: V3 = [0, 0, 0];
  for (const s of shots) {
    const back = s.forward ? unit([-s.forward[0], -s.forward[1], -s.forward[2]]) : unit(sub(s.position, centre));
    for (let i = 0; i < 3; i += 1) sum[i] += back[i];
  }
  const mean = sum.map((v) => v / shots.length) as V3;
  const axis = unit(up ?? [0, 0, 1]);
  const rise = dot(mean, axis);
  const flat = (v: V3): V3 => sub(v, axis.map((a) => a * dot(v, axis)) as V3);
  const side = flat(mean);
  const length = Math.hypot(...side);
  // A ceiling, or an underside: lower than all of the model and looking up at it.
  const floor = axis.reduce((low, a, i) => low + a * (a > 0 ? box.min[i] : box.max[i]), 0);
  const below = !!up && rise < 0 && shots.every((s) => dot(s.position, axis) < floor);
  if ((up ? length : Math.hypot(...mean)) < ONE_SIDE && !below) return null;

  const usual = flat(FROM);
  const azimuth = unit(length < (up ? ONE_SIDE : 1e-6) ? usual : side);
  let lift: number;
  if (below && length < ONE_SIDE) lift = -Math.atan2(dot(FROM, axis), Math.hypot(...usual));
  else {
    const [least, most] = !up ? [-POLE, POLE] : below ? [-HIGH, -LOW] : [LOW, HIGH];
    lift = Math.min(Math.max(Math.atan2(rise, length), (least * Math.PI) / 180), (most * Math.PI) / 180);
  }
  return azimuth.map((a, i) => a * Math.cos(lift) + axis[i] * Math.sin(lift)) as V3;
}

/** The frame last framed, and the preview's placed photographs at its last refit. */
export interface Framed {
  frame: string;
  placed: number;
}

/**
 * What the view does with the cameras and points it was just given. `frame` names the frame they are
 * in: 'preview', or the reconstruction of a pass that solved its own. In another frame the view
 * stands nowhere, so it frames the whole again. The preview's is framed again as it doubles, up to
 * 64 photographs; after that it is the person's.
 */
export function refit(last: Framed, frame: string, placed: number): { how: 'whole' | 'grown' | 'once'; framed: Framed } {
  if (frame !== last.frame) return { how: 'whole', framed: { frame, placed: last.placed } };
  if (frame === 'preview' && placed >= 2 && last.placed < 64 && placed >= last.placed * 2) return { how: 'grown', framed: { frame, placed } };
  return { how: 'once', framed: last };
}

const apart = (a: V3, b: V3) => Math.hypot(...sub(a, b));
const median = (a: number[]) => [...a].sort((p, q) => p - q)[a.length >> 1] ?? 0;

/** Cameras whose nearest neighbour is looked for: the usual distance is told by a sample, and all
    against all is too slow to do again as each camera arrives. */
const CAMERAS_SAMPLED = 200;

/** How deep each camera is drawn where cameras are all there is to see: most of the way to its
    nearest neighbour, and always a visible share of the whole, whose diagonal is `diag`. */
export function cameraSize(positions: V3[], diag: number): number {
  const step = Math.max(1, Math.floor(positions.length / CAMERAS_SAMPLED));
  const nearest: number[] = [];
  for (let i = 0; i < positions.length; i += step) {
    nearest.push(positions.reduce((best, q, j) => (i === j ? best : Math.min(best, apart(positions[i], q))), Infinity));
  }
  const usual = positions.length > 1 ? median(nearest) * 0.8 : Infinity;
  return Math.min(Math.max(usual, diag * 0.012), diag * 0.04);
}

/** A photograph to look from: its axes are unit vectors, `half` the half width and height of its
    lens at distance 1. */
export interface Stand {
  key: string;
  position: V3;
  right: V3;
  down: V3;
  forward: V3;
  half: [number, number];
}

/** Keeps the photograph first chosen for a product, so that those arriving do not move the view
    under a person's eyes. A null, with nothing to choose from yet, is asked again. */
export function keptStand() {
  let kept: { product: string; key: string } | null = null;
  return (product: string, choose: () => string | null): string | null => {
    if (kept?.product !== product) {
      const key = choose();
      if (!key) return null;
      kept = { product, key };
    }
    return kept.key;
  };
}

/** Points looked at to judge a photograph; more change no choice and cost each one. */
const SAMPLED = 1500;
/** A photograph stands among the others when its fourth neighbour is at most this many times the
    usual distance away. */
const AMONG = 2;
/** What a photograph counts for that does not look at the subject's middle: not nothing, so that
    photographs from inside, all looking outwards, are still told apart. */
const ASIDE = 0.1;

/**
 * The photograph to first see a splat from, by key: one that holds much of the subject, with the
 * middle of it near the middle of its picture, from no farther than is usual, and stands among its
 * neighbours. A splat
 * reads well only from near its photographs, and a lone one has few around it. `xyz` is the points
 * the cameras were solved on, three numbers each. Null without points.
 */
export function bestStand(stands: Stand[], xyz: number[]): string | null {
  const count = Math.floor(xyz.length / 3);
  const step = Math.max(1, Math.floor(count / SAMPLED));
  const xs: number[] = [], ys: number[] = [], zs: number[] = [];
  for (let i = 0; i < count; i += step) {
    xs.push(xyz[i * 3]);
    ys.push(xyz[i * 3 + 1]);
    zs.push(xyz[i * 3 + 2]);
  }
  const box = trimmedBox(xs, ys, zs);
  if (!box) return null;
  const subject: V3[] = xs
    .map((x, i): V3 => [x, ys[i], zs[i]])
    .filter((p) => p.every((v, axis) => v >= box.min[axis] && v <= box.max[axis]));

  const middle = [0, 1, 2].map((axis) => median(subject.map((p) => p[axis]))) as V3;
  /** 1 in the middle of the picture, 0 at its edge and outside it. */
  const inPicture = (p: V3, s: Stand, z: number) => {
    const v = sub(p, s.position);
    const off = Math.max(Math.abs(dot(v, s.right) / z / s.half[0]), Math.abs(dot(v, s.down) / z / s.half[1]));
    return off < 1 ? 1 - off * off : 0;
  };

  const reach = stands.map((s) => {
    const others = stands.filter((o) => o !== s).map((o) => apart(s.position, o.position));
    return others.sort((a, b) => a - b)[Math.min(3, others.length - 1)] ?? 0;
  });
  const usualReach = median(reach);
  const seen = stands
    .filter((_, i) => reach[i] <= usualReach * AMONG)
    .map((s) => {
      let held = 0;
      const depths: number[] = [];
      for (const p of subject) {
        const z = dot(sub(p, s.position), s.forward);
        const at = z > 0 ? inPicture(p, s, z) : 0;
        if (!at) continue;
        held += at;
        depths.push(z);
      }
      const z = dot(sub(middle, s.position), s.forward);
      const centred = z > 0 ? inPicture(middle, s, z) : 0;
      return { key: s.key, held: held * (ASIDE + centred * centred), depth: median(depths) };
    })
    .filter((s) => s.held > 0);
  const usualDepth = median(seen.map((s) => s.depth));
  let best: { key: string; score: number } | null = null;
  for (const s of seen) {
    const score = s.held * Math.min(1, usualDepth / s.depth);
    if (!best || score > best.score) best = { key: s.key, score };
  }
  return best?.key ?? null;
}
