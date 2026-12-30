// What the Live view draws of a full pass. A pass of photographs alone solved its own cameras in a
// frame of its own: its cameras and points replace the preview's, and what only the preview knows
// is moved over by `from_preview`, or not drawn. A phone's pass shares the preview's frame and
// draws as the preview does.
import type { Camera, Gap, JobStage } from './api.ts';
import type { Stand } from './sceneFit.ts';
import { camKey, heldKey } from './model.ts';
import type { PointBuffer } from './reducer.ts';
import type { PassPhotographs } from './results.ts';

/** `target = scale * rotation * source + translation`, preview's frame onto the pass's. */
export interface Similarity {
  scale: number;
  rotation: number[][];
  translation: number[];
  rms: number;
  matched: number;
}

export interface PassCamera {
  run_id: string;
  photo_id: string;
  position: [number, number, number];
  /** Camera to world, 3x3, OpenCV camera axes as the preview's cameras. */
  rotation: number[][];
  width: number;
  height: number;
  fx: number;
  fy: number;
  cx: number;
  cy: number;
  model: string;
  upright: boolean;
}

export interface PassView {
  reconstruction: string;
  frame: { name: string; up: string | null };
  /** Whether the pass solved its cameras in a frame that is not the preview's. */
  own_frame: boolean;
  cameras: PassCamera[];
  /** `[x, y, z, r, g, b]` each. */
  points: number[][] | null;
  from_preview: Similarity | null;
  photographs?: PassPhotographs | null;
}

/** The pass whose frame the view is in; null when the preview's layers are to be drawn as they are. */
export const ownPass = (pass: PassView | null) => (pass?.own_frame && pass.cameras.length ? pass : null);

function quaternion(m: number[][]) {
  // The largest component first, so that no square root is taken of a rounding error.
  const t = [m[0][0] + m[1][1] + m[2][2], m[0][0], m[1][1], m[2][2]];
  const big = t.indexOf(Math.max(...t));
  if (big === 0) {
    const w = Math.sqrt(1 + t[0]) / 2;
    return { x: (m[2][1] - m[1][2]) / (4 * w), y: (m[0][2] - m[2][0]) / (4 * w), z: (m[1][0] - m[0][1]) / (4 * w), w };
  }
  const i = big - 1;
  const j = (i + 1) % 3;
  const k = (i + 2) % 3;
  const v = [0, 0, 0];
  v[i] = Math.sqrt(1 + m[i][i] - m[j][j] - m[k][k]) / 2;
  v[j] = (m[j][i] + m[i][j]) / (4 * v[i]);
  v[k] = (m[k][i] + m[i][k]) / (4 * v[i]);
  return { x: v[0], y: v[1], z: v[2], w: (m[k][j] - m[j][k]) / (4 * v[i]) };
}

export function passCamera(c: PassCamera): Camera {
  const [x, y, z] = c.position;
  return {
    run_id: c.run_id,
    photo_id: c.photo_id,
    registered: true,
    placed_by: 'images',
    position: { x, y, z },
    orientation: quaternion(c.rotation),
    direction: 'camera_to_world',
    intrinsics: { fx: c.fx, fy: c.fy, cx: c.cx, cy: c.cy, width: c.width, height: c.height },
    upright: c.upright
  };
}

function move(t: Similarity, x: number, y: number, z: number): [number, number, number] {
  return t.rotation.map((r, i) => t.scale * (r[0] * x + r[1] * y + r[2] * z) + t.translation[i]) as [number, number, number];
}

/** A full pass stands and the preview placed none of the photographs: the pages say the pass's
    facts, and no preview numbers as if they were the model's. */
export const noPreview = (pass: PassView | null, previewPlaced: number, rebuilding: boolean) => !!pass?.cameras.length && !previewPlaced && !rebuilding;

/** The timeline without a preview: the pass's photographs, run by run in the catalog's order, those
    it did not place among them. */
export function passWalk(pass: PassView, runs: string[]): Camera[] {
  // No camera to draw: only the thumbnail and the name are read.
  const bare = { registered: false, position: null, orientation: null, direction: 'camera_to_world', intrinsics: { fx: 0, fy: 0, cx: 0, cy: 0, width: 0, height: 0 }, upright: true } as const;
  const unplaced = (pass.photographs?.unplaced ?? []).map((u): Camera => ({ ...bare, run_id: u.run_id, photo_id: u.photo_id }));
  const at = (c: Camera) => `${String(runs.indexOf(c.run_id!) + 1).padStart(6, '0')}/${c.run_id}/${c.photo_id}`;
  return [...pass.cameras.map(passCamera), ...unplaced].sort((a, b) => at(a).localeCompare(at(b)));
}

export function drawnCameras(pass: PassView | null, preview: Camera[]): Camera[] {
  return ownPass(pass)?.cameras.map(passCamera) ?? preview;
}

// Counted down, so a buffer made here is never taken for one of the preview's, which count up.
let generation = 0;

export function drawnPoints(pass: PassView | null, preview: PointBuffer): PointBuffer {
  const own = ownPass(pass);
  if (!own) return preview;
  const xyz: number[] = [];
  const rgb: number[] = [];
  if (own.points) {
    for (const p of own.points) {
      xyz.push(p[0], p[1], p[2]);
      rgb.push(p[3], p[4], p[5]);
    }
  } else if (own.from_preview) {
    for (let i = 0; i + 2 < preview.xyz.length; i += 3) {
      xyz.push(...move(own.from_preview, preview.xyz[i], preview.xyz[i + 1], preview.xyz[i + 2]));
      rgb.push(preview.rgb[i], preview.rgb[i + 1], preview.rgb[i + 2]);
    }
  }
  generation -= 1;
  return { xyz, rgb, generation };
}

export function drawnGaps(pass: PassView | null, gaps: Gap[]): { gaps: Gap[]; hidden: boolean } {
  const own = ownPass(pass);
  if (!own) return { gaps, hidden: false };
  const t = own.from_preview;
  if (!t) return { gaps: [], hidden: true };
  return {
    gaps: gaps.map((g) =>
      g.region ? { ...g, region: { ...g.region, centre: move(t, ...g.region.centre), radius: g.region.radius * t.scale } } : g
    ),
    hidden: false
  };
}

/** Whether the pass was given this photograph and could not place it. */
export const passMissed = (pass: PassView | null, key: string) => !!pass?.photographs?.unplaced.some((u) => heldKey(u) === key);

/** What the pass's photograph panel says beside "placed": why not, or how surely. */
export function passStanding(pass: PassView | null, key: string): { missed: boolean; said: string; relaxed: boolean } {
  const found = pass?.photographs?.unplaced.find((u) => heldKey(u) === key);
  return {
    missed: !!found,
    said: found?.said ?? '',
    relaxed: !!pass?.photographs?.relaxed?.some((u) => heldKey(u) === key)
  };
}

/** The camera to stand at for a chosen photograph in a full pass's model; null leaves the view.
    A pass with a frame of its own has only its own cameras: the preview's pose would be elsewhere. */
export function standCamera(pass: PassView | null, preview: Camera | null, key: string): Camera | null {
  const own = ownPass(pass);
  if (own) {
    const found = own.cameras.find((c) => camKey(c) === key);
    return found ? passCamera(found) : null;
  }
  return !passMissed(pass, key) && preview?.position ? preview : null;
}

/** A camera as the choice of a first view reads it; null without a pose or a lens. */
export function standOf(c: Camera): Stand | null {
  const k = c.intrinsics;
  if (!c.position || !c.orientation || !k?.fx || !k.fy) return null;
  const { x, y, z, w } = c.orientation;
  // OpenCV camera axes in the world: the columns of the camera-to-world rotation.
  return {
    key: camKey(c),
    position: [c.position.x, c.position.y, c.position.z],
    right: [1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)],
    down: [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)],
    forward: [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)],
    half: [k.width / k.fx / 2, k.height / k.fy / 2]
  };
}

/** The photograph Fit stands at in a splat: the chosen one when the pass placed it. */
export function fitPhoto(pass: PassView | null, preview: Camera | null, chosen: string | null, walk: string | null) {
  return chosen && standCamera(pass, preview, chosen) ? chosen : walk;
}

/** Whether the splat can be looked at from a photograph: the cameras drawn are in its frame.
    `poses` is the datasheet's `mesh.poses`, what there is to go by without the pass's answer. */
export function splatStands(pass: PassView | null, poses: string | null | undefined): boolean {
  if (!pass) return !!poses;
  return !pass.own_frame || pass.cameras.length > 0;
}

/** Texture coordinates of a camera's image corners (top left, top right, bottom right, bottom left)
    on a thumbnail that is turned `turn` degrees clockwise from the camera's pixels. */
export function textureCorners(turn = 0): number[][] {
  const corners = [[0, 1], [1, 1], [1, 0], [0, 0]];
  const k = turn / 90;
  return corners.map((_, i) => corners[(i + k) % 4]);
}

const STAGE_MAKES: Record<string, string> = {
  'mesh/tsdf': 'the mesh',
  'mesh/textured': 'the textured mesh',
  'sfm/colmap': 'the camera model',
  'mesh/openmvs': 'the mesh',
  'splat/brush': 'the splat',
  'datasheet/full': 'the datasheet'
};

/** What a job waits for when no node of its server could ever run a stage of it. */
export function waitingFor(stages: JobStage[]): string[] {
  return stages
    .filter((s) => s.blocked)
    .map((s) => {
      const what = STAGE_MAKES[s.stage] ?? s.stage;
      const why = s.reason?.replace(/^waiting: /, '').replaceAll(s.stage, what);
      return `Waiting: ${why ?? `no node here can make ${what}`}`;
    });
}
