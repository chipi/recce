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
