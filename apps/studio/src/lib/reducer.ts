// The project's state as the event stream builds it: a pure reducer over a plain object, so it
// runs under node in tests and inside a $state proxy in the app. The scene is not touched here;
// it follows the state.
import type { Camera, Gap, GapsDoc, JobStage, JobState, Rebuild, Sequenced, Snapshot } from './api.ts';
import { camKey, heldKey } from './model.ts';

export interface Held {
  photo_id: string;
  run_id?: string;
  reason: string;
  /** Why, in the engine's words, when the reason alone does not say (a preview error). */
  detail?: string;
}

export interface JobView {
  id: string;
  state: JobState;
  progress: number;
  stages: JobStage[];
  /** Why it failed, in the words to show. */
  error?: string;
}

export interface ProjectState {
  /** The highest engine sequence number reflected in this state; 0 when the engine sends none. */
  seq: number;
  received: number;
  cams: Record<string, Camera>;
  /** Camera keys in the order the photographs arrived. */
  order: string[];
  /** The photograph placed last: the one hung as its photo while the capture runs. */
  latest: string | null;
  held: Held[];
  /** Photographs whose model is in a frame of its own, so it is not drawn with the phone's. */
  unaligned: number;
  gaps: Gap[];
  leftOut: Record<string, number>;
  /** Runs in order of first appearance; the index picks the run's colour. */
  runs: string[];
  runsEnded: number;
  surface: { version: number; file: string; views: number; triangles?: number } | null;
  floorZ: number | null;
  scaleState: string;
  frameName: string;
  latPlaced: number[];
  latGaps: number[];
  engineLatency: Snapshot['latency'] | null;
  job: JobView | null;
  rebuilding: Rebuild | null;
}

/** Matched points: large, append-only between resets, so they live outside the reactive state. */
export interface PointBuffer {
  xyz: number[];
  rgb: number[];
  /** Bumped when the buffer is replaced rather than appended to. */
  generation: number;
}

/** What the caller must do after an event that the state alone cannot express. */
export interface Effects {
  points?: boolean;
  /** The model moved as a whole: fetch the snapshot again. */
  resync?: boolean;
  datasheet?: boolean;
  /** A photograph was newly placed: the view may refit. */
  placed?: boolean;
}

export function emptyState(): ProjectState {
  return {
    seq: 0,
    received: 0,
    cams: {},
    order: [],
    latest: null,
    held: [],
    unaligned: 0,
    gaps: [],
    leftOut: {},
    runs: [],
    runsEnded: 0,
    surface: null,
    floorZ: null,
    scaleState: 'unknown',
    frameName: '',
    latPlaced: [],
    latGaps: [],
    engineLatency: null,
    job: null,
    rebuilding: null
  };
}

export function emptyPoints(): PointBuffer {
  return { xyz: [], rgb: [], generation: 0 };
}

export function runIndex(s: ProjectState, runId: string) {
  let i = s.runs.indexOf(runId);
  if (i < 0) {
    s.runs.push(runId);
    i = s.runs.length - 1;
  }
  return i;
}

function putCam(s: ProjectState, cam: Camera, latest: boolean) {
  const key = camKey(cam);
  if (!(key in s.cams)) s.order.push(key);
  s.cams[key] = cam;
  runIndex(s, cam.run_id);
  if (latest && cam.position) s.latest = key;
}

function appendPoints(p: PointBuffer, xyz: number[], rgb: number[]) {
  const n = Math.floor(xyz.length / 3);
  for (let i = 0; i < n * 3; i++) {
    p.xyz.push(xyz[i]);
    p.rgb.push(rgb[i] ?? 200);
  }
}

function replacePoints(p: PointBuffer, xyz: number[], rgb: number[]) {
  p.xyz = [];
  p.rgb = [];
  p.generation += 1;
  appendPoints(p, xyz, rgb);
}

/** The engine's snapshot replaces everything it covers; the gap list arrives on its own. */
/** Adds a held photograph, or gives one already held its newest reason. */
function holdOrUpdate(s: ProjectState, h: Held): void {
  const i = s.held.findIndex((x) => heldKey(x) === heldKey(h));
  if (i < 0) s.held.push(h);
  else s.held[i] = h;
}

export function applySnapshot(s: ProjectState, p: PointBuffer, snap: Snapshot) {
  s.scaleState = snap.scale_state;
  s.frameName = snap.frame.up ? `${snap.frame.name}, ${snap.frame.up} up` : snap.frame.name;
  s.engineLatency = snap.latency ?? null;
  s.rebuilding = snap.rebuilding ?? null;
  s.cams = {};
  s.order = [];
  s.runs = [];
  s.latest = null;
  for (const c of snap.cameras) putCam(s, c, true);
  // Every photograph the engine holds is in the snapshot, placed or not.
  s.received = Math.max(s.received, snap.cameras.length);
  // The snapshot's held list is the engine's record; events add to it between snapshots.
  // A flagged photograph is drawn at its phone pose and still held, with its reason; the live view
  // filters placed ones out of "Not placed" when it shows the list.
  for (const h of snap.held ?? []) holdOrUpdate(s, h);
  s.unaligned = (snap.unaligned ?? []).reduce((n, u) => n + u.photos.length, 0);
  if (snap.surface) s.surface = { ...s.surface, ...snap.surface };
  if (typeof snap.floor_z === 'number') s.floorZ = snap.floor_z;
  replacePoints(p, snap.points.xyz, snap.points.rgb);
  if (typeof snap.seq === 'number') s.seq = snap.seq;
}

export function applyGaps(s: ProjectState, doc: GapsDoc) {
  // An older list never replaces a newer one that an event already brought.
  if (typeof doc.seq === 'number' && doc.seq < s.seq && s.gaps.length) return;
  s.gaps = doc.gaps;
  s.leftOut = doc.left_out ?? {};
}

/** Applies one event; an event the state already reflects (by sequence number) is skipped. */
export function applyEvent(s: ProjectState, p: PointBuffer, e: Sequenced): Effects {
  if (typeof e.seq === 'number') {
    if (e.seq <= s.seq) return {};
    s.seq = e.seq;
  }
  switch (e.type) {
    case 'photo_received':
      s.received += 1;
      return {};
    case 'photo_placed':
      putCam(s, e.data.camera, true);
      if (typeof e.data.latency_ms === 'number') s.latPlaced.push(e.data.latency_ms);
      return { placed: true };
    case 'photo_confirmed':
      putCam(s, e.data.camera, false);
      s.held = s.held.filter((h) => heldKey(h) !== heldKey(e.data.camera));
      return {};
    case 'points_added':
      appendPoints(p, e.data.xyz, e.data.rgb);
      return { points: true };
    case 'points_reset':
      replacePoints(p, e.data.points.xyz, e.data.points.rgb);
      for (const c of e.data.cameras) if (c.position) putCam(s, c, false);
      return { points: true };
    case 'surface_updated':
      s.surface = { version: e.data.version, file: e.data.file, views: e.data.views, triangles: e.data.triangles };
      if (typeof e.data.floor_z === 'number') s.floorZ = e.data.floor_z;
      return {};
    case 'photo_registered': {
      // Photographs without device poses: the images place them, and a reset moves them all.
      if (e.data.reset || !e.data.camera) return { resync: true };
      const cam = e.data.camera;
      const fresh = !(camKey(cam) in s.cams);
      putCam(s, cam, true);
      if (fresh) appendPoints(p, e.data.new_points.xyz, e.data.new_points.rgb);
      s.held = s.held.filter((h) => heldKey(h) !== heldKey(cam));
      return { placed: fresh, points: fresh };
    }
    case 'photo_held':
      holdOrUpdate(s, e.data);
      return {};
    case 'gaps_updated':
      s.gaps = e.data.gaps;
      s.leftOut = e.data.left_out ?? {};
      if (typeof e.data.latency_ms === 'number') s.latGaps.push(e.data.latency_ms);
      return {};
    case 'preview_rebuild':
      s.rebuilding = e.data.done < e.data.total ? e.data : null;
      return {};
    case 'run_ended':
      s.runsEnded += 1;
      return { datasheet: true };
    case 'job_status': {
      const d = e.data;
      // A job started from another window, or before this page opened, shows here too.
      if (!s.job || s.job.id === d.job_id) {
        const why = d.error ?? s.job?.error;
        s.job = { id: d.job_id, state: d.state, progress: d.progress, stages: d.stages ?? s.job?.stages ?? [], ...(why ? { error: why } : {}) };
      }
      return { datasheet: d.state === 'done' };
    }
  }
  return {};
}
