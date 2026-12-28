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
