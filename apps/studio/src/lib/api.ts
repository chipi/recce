// Client for Contract 2 (docs/wip/build-plan-e2e-2026-12-22.md): the Studio engine's HTTP API.
// Plain TypeScript, no Svelte: the token comes from a provider the app installs, so the parser
// and the types can be tested under node.
import type { RunsOn } from './runsOn.ts';
import type { CheckPoints, Role, Unit } from './checkPoints.ts';
import type { MarksOverview, PointView } from './marking.ts';
import type { Region, SheetLook, Sightings } from './checkViews.ts';
import type { BackupChoice, BackupContents, BackupStatus, Brought } from './backup.ts';
import type { Holds, NodeCommand } from './care.ts';
import type { Outcome, ProductState } from './placement.ts';
import type { Findings } from './findings.ts';
import type { NextPassAnswer } from './nextPass.ts';
import type { PassRow } from './passes.ts';
import type { Alignment } from './compare.ts';
import { readBytes, type Progress } from './products.ts';
import { shareBody, type ShareOptions } from './shares.ts';
import { errorText } from './errors.ts';
import { download } from './download.ts';
import type { BarChange, BarList } from './bars.ts';
import type { Known } from './size.ts';
import type { Measurement, Pick as SurfacePick, Reference, Scale } from './measure.ts';
import type { Shape, ShapeKind } from './bench.ts';
import type { ShapeRow } from './shapeCard.ts';
import type { Outline } from './shapeDrawing.ts';
import { photoQuery, type Counts, type Filter, type FlagBody, type PhotoDetail, type PhotoList, type PhotoKey, type Strays, type TrashBatch } from './library.ts';
import type { Inventory, VerifyResult } from './inventory.ts';
import { parseFrame, splitFrames } from './sse.ts';
import { isVideo } from './uploading.ts';

export const API_BASE: string =
  (typeof import.meta.env !== 'undefined' ? (import.meta.env.VITE_API_BASE as string | undefined) : undefined) ?? '/api/v1';

interface AuthProvider {
  token: () => string;
  /** The engine refused the token: the app asks for another. */
  refused: () => void;
}
let auth: AuthProvider = { token: () => '', refused: () => {} };
export function configureAuth(p: AuthProvider) {
  auth = p;
}

export class ApiError extends Error {
  status: number;
  /** The Studio's answer, where it says more than a sentence. */
  detail: unknown;
  constructor(status: number, message: string, detail: unknown = null) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

export function authHeaders(): Record<string, string> {
  const t = auth.token();
  return t ? { Authorization: `Bearer ${t}` } : {};
}

async function fail(res: Response): Promise<never> {
  if (res.status === 401) auth.refused();
  let detail: unknown = res.statusText;
  try {
    const j = await res.json();
    detail = j.detail ?? j.error ?? detail;
  } catch {
    /* no JSON body */
  }
  const text = typeof detail === 'string' ? detail : (detail as { message?: string })?.message ?? JSON.stringify(detail);
  throw new ApiError(res.status, errorText(res.status, text), detail);
}

/** A render node as the Recce server sees it (RFC-0020). */
export type NodeState = 'idle' | 'busy' | 'paused' | 'offline';
export type RenderNode = {
  id: string;
  name: string;
  paired_as: string;
  state: NodeState;
  /** Why an idle node takes no new work just now: "on battery", "short of memory". */
  resting?: string;
  last_seen_s: number;
  stages: string[];
  backends: string[];
  memory_gb: number | null;
  machine: { os?: string; arch?: string; cores?: number; memory_total_gb?: number; tools?: string[]; version?: string; build?: string | null; host?: string; defaults?: string[] };
  task: { job_id: string; stage: string; created_at: number; attempts: number } | null;
  /** Counts over everyone's tasks: the server's owner only. */
  done?: number;
  failed?: number;
  /** What the pairing may do; null for one made before roles. */
  role?: 'studio' | 'node' | null;
  /** Stage to the version the node runs. */
  versions?: Record<string, string>;
  /** Stages whose version is not the server's: the server gives the node no task of these. */
  behind?: string[];
  /** Measured from finished runs; the server's owner only. */
  speed?: { rating: string | null; stages: { stage: string; seconds_per_photo: number; long_side: number | null; runs: number; words: string }[] };
  /** Its own failure counts against it until then; it still gets work. */
  marked_down?: { until: number; why: string; words: string };
  /** Housekeeping, the server's owner only: whether its build takes commands, what it last said
      it holds, the commands waiting and lately done. */
  takes_commands?: boolean;
  holds?: Holds;
  commands?: NodeCommand[];
  keep_note?: string;
};
export type QueuedTask = { job_id: string; stage: string; waiting_s: number; need_gb: number; can_run: string[]; reason?: string };
/** What this Studio is to a server: its owner, or a member who was invited (RFC-0021). */
export type ServerRole = 'owner' | 'member';
/** One server's nodes and queue as it reports them to this Studio. */
export type ServerNodes = {
  id: string;
  label: string;
  role: ServerRole;
  default: boolean;
  reachable: boolean;
  error: string | null;
  nodes: RenderNode[];
  queue: QueuedTask[];
  offered_stages: string[];
};
export type NodesView = {
  servers: ServerNodes[];
  studio_build?: string | null;
  this_computer?: ThisComputer;
  /** Only where this Studio computes: per stage, what a download would give this computer. */
  programs?: Record<string, StageProgram>;
};

/** What a bug report needs (recon.service.about_api). */
export type About = {
  version: string;
  build: string | null;
  packaged: boolean;
  /** A node's or a server's installation, which carries its build's list. */
  installed: boolean;
  python: string;
  system: string;
  release: string;
  kernel: string;
  machine: string;
  licence: { package: string | null; source: string };
  api: number;
  min_app_api: number;
  this_computer: Pick<ThisComputer, 'state' | 'reason'>;
  programs: { name: string; title: string; version: string }[];
};
/** One part the Studio carries (recon.licences). */
export type LicencePart = { name: string; version: string; kind: string; licence: string; family: string; permissive: boolean | null; in: string[] };
export type LicenceFamily = { name: string; licences: string; asks: string; parts: number };
/** `package` is null for a run from source, which passes nothing on. */
export type Licences = { from: 'package' | 'installation' | 'environment'; package: string | null; source: string; families: LicenceFamily[]; components: LicencePart[] };

/** The server and node the Studio runs on its own computer (ADR-0043). */
export type ThisComputer = {
  state: 'off' | 'starting' | 'ready' | 'failed' | 'other_node';
  reason: 'not_requested' | 'other_server' | 'removed' | 'unsupported' | null;
  detail: string | null;
  server_id: string | null;
};

export type StageProgram = { program: string; state: 'installed' | 'download' | 'unsuitable' | 'unavailable'; why: string };

/** A program as the dialog offers it (ADR-0044). */
export type NeededProgram = { name: string; title: string; purpose: string; version: string; licence: string; page: string; size: number };

export type DownloadPhase = 'downloading' | 'checking' | 'installing' | 'starting';

export type Program = NeededProgram & {
  state: StageProgram['state'];
  note: string;
  warning: string;
  unpacked_size: number;
  installed: boolean;
  partial: number;
  older: { version: string; size: number }[];
  download: { phase: DownloadPhase; done: number; total: number } | null;
  error: { sentence: string; retry: boolean } | null;
};
/** What is set for the Studio as a whole, kept in its home and not in a browser. */
/** `phones_run_passes` is absent from an older Studio. */
export type StudioSettings = { rented_nodes: boolean; phones_run_passes?: boolean };
export type SetupStepId = 'catalog' | 'permissions' | 'rendering' | 'nodes' | 'phone';
export type SetupStep = { id: SetupStepId; state: 'todo' | 'done' | 'skipped' | 'not_applicable'; detail: string };
/** The setup after the first start; `role` is null while no server is linked. */
export type SetupView = { needed: boolean; role: ServerRole | null; steps: SetupStep[] };
/** A linked server. Its token stays in the Studio. */
export type LinkedServer = {
  id: string;
  label: string;
  server: string;
  role: ServerRole;
  default: boolean;
  encrypted: boolean;
  pin: string;
  member_id: string | null;
  joined_at: string;
  reachable: boolean;
  error: string | null;
  name: string | null;
  version: string | null;
  features: string[];
  warning: string | null;
  member_name?: string | null;
  allows_owner_access?: boolean;
};
export type Invitation = { id: string; name: string; created_at: string; expires_at: string; used_at: string | null; expired: boolean };
export type Member = {
  member_id: string;
  name: string;
  role: ServerRole;
  created_at: string | null;
  last_used: string | null;
  removed_at: string | null;
  allows_owner_access: boolean;
};
export type Login = {
  login_id: string;
  client_name: string;
  role: 'studio' | 'node';
  member_id: string | null;
  created_at: string | null;
  last_used: string | null;
  current: boolean;
};
export type Deleted = { jobs: number; shares: number; blobs: number; bytes: number };

/** Workflows (recon.workflows): the catalogue of steps is the engine's; a workflow says which run. */
export type SettingValue = string | number | null;
export type SettingSpec = { key: string; label: string; type: 'choice' | 'number' | 'text'; choices?: string[]; default: SettingValue; min?: number; max?: number };
export type Phase = { id: string; name: string };
export type CatalogueStep = {
  id: string;
  phase: string;
  name: string;
  sub: string;
  kind: 'always' | 'optional';
  runs_on: 'studio' | 'node' | 'phone';
  stage: string | null;
  built: boolean;
  settings: SettingSpec[];
};
export type Catalogue = { phases: Phase[]; steps: CatalogueStep[] };
/** `nodes`: null means any node that offers the stage. */
export type StepState = { on: boolean; settings: Record<string, SettingValue>; nodes: string[] | null };
export type WorkflowSteps = Record<string, StepState>;
export type UsedBy = Record<string, { id: string; name: string }[]>;
/** `used_elsewhere`: projects of other catalogs that record the workflow. */
export type WorkflowSummary = { id: string; name: string; system: boolean; version: number; description: string; used_by: UsedBy; used_elsewhere?: number };
export type Workflow = {
  id: string;
  name: string;
  system: boolean;
  version: number;
  versions: number[];
  description: string;
  based_on: unknown;
  steps: WorkflowSteps;
  /** The id of the server its render steps run on; null: the Studio's default. */
  server: string | null;
};
export type WorkflowList = { catalogue: Catalogue; workflows: WorkflowSummary[] };
export type ProjectWorkflow = { id: string; version: number; name: string; latest_version: number };

/** A notice the Studio keeps (recon.service.notices). */
export type Notice = { id: string; at: number; kind: string; level: 'info' | 'success' | 'warning' | 'error'; title: string; detail: string; link: string; read: boolean };
export type NoticeList = { notices: Notice[]; unread: number };

/** A photograph's own facts; a field its file does not carry is absent. */
export type PhotoInfo = {
  name: string; format: string; raw: boolean; width: number; height: number; megapixels: number; bytes: number;
  camera?: string; lens?: string; focal_mm?: number; aperture?: number; iso?: number; shutter?: string; taken?: string;
};

/** What a model export made (recon.export). */
export type ModelExportReport = {
  formats: string[];
  print?: {
    size_mm: number[]; pieces: number; watertight: boolean; volume_cm3: number; base: boolean; fill: string; wall_mm: number | null;
    /** The wall as made: a whole number of voxels, never thinner than asked. */
    wall_mm_actual?: number | null;
    connected_parts?: number;
    /** Null when the grid is too coarse to tell. */
    thinner_than_wall?: boolean | null;
    /** At scale 1:N: the N of 1:N, and the model's own sides at it. */
    scale_ratio?: number;
    true_size_mm?: number[];
    /** Set when no print file was written, with the reason. */
    error?: string;
  };
};

/** What to change in the next capture (recon.advice). */
export type CaptureKind = 'phone' | 'drone' | 'diver' | 'camera';
export type AdviceItem = { id: string; priority: number; short?: string; title: string; do: string; why: string; evidence?: Record<string, unknown> };
export type Advice = { kind: CaptureKind; summary: string; items: AdviceItem[]; photos: number };

/** A catalog of projects (ADR-0004); the figures are null while measured or when the folder is missing. */
export type Disk = { free_bytes: number; total_bytes: number };
export type Catalog = { id: string; name: string; path: string; exists: boolean; open: boolean; projects: number | null; bytes: number | null; disk: Disk | null; move?: Move | null };
export type CatalogsView = {
  open: string;
  catalogs: Catalog[];
  /** The list of catalogs was damaged and is made anew: said while the copy of it is kept. */
  damaged?: {
    kept: string;
    message: string;
    /** Folders beside the projects folder that look like catalogs and are not listed. */
    found: string[];
  };
};
/** What is not known yet of a place on a disk that is looked into. */
export type Unknown = 'measuring' | 'unreachable';
export type CatalogParts = { originals: number | null; results: number | null; caches: number | null; catalog: number | null };
export type LocationKind = 'catalog' | 'originals' | 'results' | 'caches';
export type Location = {
  path: string;
  default: boolean;
  state: 'ok' | 'missing' | 'copy' | 'moved' | 'read_only';
  local: boolean | null;
  disk_name: string;
  disk: Disk | null;
  bytes: number | null;
  /** The path a "moved" folder's marker still names. */
  owner?: string;
};
export type StagingItem = {
  id: string;
  kind: 'upload' | 'unimported' | 'pending' | 'video' | 'export' | 'leftover';
  name: string;
  bytes: number;
  at: string;
  /** An unfinished upload nothing was sent to for over a week. */
  expired?: boolean;
  idle_days?: number;
};
/** A forgotten folder that is connected again and holds files the catalog lacks. */
export type Returned = { id: string; kind: LocationKind; path: string; at: string; files: number; bytes: number; differs: string[]; differ: number };
/** What a forgotten folder held, as the catalog knows it. */
export type Forgotten = {
  kind: LocationKind;
  path: string;
  files: number;
  bytes: number;
  photographs: number;
  reconstructions: number;
  projects: { id: string; name: string; trashed: boolean; files: number; bytes: number; photographs: number; names: string[]; reconstructions: number }[];
};
export type BroughtBack = { copied: number; bytes: number; differs: string[]; failed: string[] };
export type Move = {
  id: string;
  catalog: string;
  kind: LocationKind;
  source: string;
  target: string;
  mode: 'rename' | 'copy';
  phase: 'planned' | 'copying' | 'verifying' | 'renaming' | 'switching' | 'switched' | 'removing' | 'done' | 'cancelled' | 'failed';
  running: boolean;
  rolled_back?: boolean;
  bytes_done: number;
  bytes_total: number;
  files_done: number;
  files_total: number;
  current: string | null;
  seconds_left: number | null;
  error: string | null;
  message: string | null;
  damaged: string[];
  kept: { path: string; why: string }[];
};
export type MoveCheck = { mode: 'rename' | 'copy' | null; bytes: number; files: number; free_bytes: number | null; refused: string | null; note: string | null };
/** A place picked by browsing, never a typed path. */
export type Target = { root: string; rel: string; new_folder: string | null };
export type DeletePreview = { folders: { path: string; bytes: number | null; state: string }[]; left_behind: { path: string; why: string }[]; protected?: string[] };
export type StorageView = {
  home: { path: string; bytes: number | null; disk: Disk | null };
  catalog: {
    id: string;
    name: string;
    path: string;
    bytes: number | null;
    disk: Disk | null;
    parts: CatalogParts | null;
    locations?: Record<LocationKind, Location>;
    staging?: { bytes: number; items: StagingItem[] };
    forgotten?: Returned[];
    /** Given while what the forgotten disks hold is not known; `forgotten` is then empty. */
    forgotten_state?: Unknown;
  };
  move?: Move | null;
};

const locationUrl = (id: string, kind: LocationKind) => (kind === 'catalog' ? `/catalogs/${enc(id)}` : `/catalogs/${enc(id)}/locations/${kind}`);
const moveInit = (kind: LocationKind, to: Target | null, check: boolean): RequestInit => ({
  method: kind === 'catalog' ? 'PATCH' : 'PUT',
  body: JSON.stringify({ to, check })
});

/** The query by which a reading route is told which pass. */
const ofPass = (pass: string | null) => (pass ? `?reconstruction=${encodeURIComponent(pass)}` : '');

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...authHeaders(), ...(init.headers as Record<string, string>) };
  if (init.body) headers['Content-Type'] = 'application/json';
  const res = await fetch(API_BASE + path, { ...init, headers });
  if (!res.ok) await fail(res);
  return (await res.json()) as T;
}

/** The address with a one-time ticket, for the browser to fetch by itself. */
async function ticketed(path: string): Promise<string> {
  const { url } = await request<{ url: string }>('/downloads', { method: 'POST', body: JSON.stringify({ path }) });
  return API_BASE.replace(/\/api\/v1$/, '') + url;
}

export type Vec3 = [number, number, number];

// A camera on the wire (Amendment 1, item 5): camera-to-world, OpenCV camera axes, world z up.
// With device poses every photograph stands at the device's pose (ADR-0001); `confirmed` says
// the tracks triangulated at the device poses confirm it (ADR-0002), `reprojection_px` their
// median error. `agreement_m` is an offset from the device, set only where the images place it.
import type { PassView } from './pass.ts';

export interface Camera {
  photo_id: string;
  run_id: string;
  registered: boolean;
  confirmed?: boolean;
  placed_by?: 'device' | 'images' | null;
  agreement_m?: number | null;
  reprojection_px?: number | null;
  /** The device's pose had limited or lost tracking: untrusted, drawn until the images place it. */
  tracking_limited?: boolean;
  depth_m?: number | null;
  component?: number | null;
  position: { x: number; y: number; z: number } | null;
  orientation: { x: number; y: number; z: number; w: number } | null;
  direction: 'camera_to_world';
  intrinsics: { fx: number; fy: number; cx: number; cy: number; width: number; height: number };
  /** Not a phone's photograph: its thumbnail is already the right way up. */
  upright?: boolean;
  /** How far the thumbnail is turned clockwise from the pixels `intrinsics` are in. */
  turn?: number;
}

export interface EngineStat {
  n: number;
  median_s: number;
  p95_s: number;
  max_s: number;
}

/** Stored photographs being fed to the preview again. */
export type Rebuild = { done: number; total: number };

export interface Snapshot {
  rebuilding?: Rebuild;
  /** The last event the engine had published when it took the snapshot. */
  seq?: number;
  scale_state: string;
  frame: { name: string; up: string | null };
  cameras: Camera[];
  points: { count: number; xyz: number[]; rgb: number[] };
  surface?: { version: number; file: string; views: number } | null;
  floor_z?: number | null;
  /** Photographs stored but never placed, from the catalog: they outlive a reload. */
  held?: { photo_id: string; run_id?: string; reason: string }[];
  /** Photographs without a device pose have a model of their own, in its own frame: not drawn. */
  unaligned?: { component: number; reason: string; photos: { run_id: string; photo_id: string }[] }[];
  latency?: {
    received_to_placed?: EngineStat | null;
    received_to_gaps_updated?: EngineStat | null;
    working_long_side?: number | null;
  };
}

export interface PointsPayload {
  count: number;
  xyz: number[];
  rgb: number[];
}

export interface Gap {
  id: string;
  kind: string;
  scope?: string;
  // Run fields (Amendment 1, item 6) are not named by the contract; these names are an assumption.
  run_id?: string;
  found_in_run?: string;
  closed_in_run?: string | null;
  status?: { state: string; closed_by_run?: string };
  severity?: { level: string; score?: number; basis?: string };
  region?: { shape: string; centre: Vec3; radius: number; units?: string };
  evidence?: { points?: number; photos?: string[]; ring?: { bins: number; seen: number[] } };
  text?: { label?: string; short?: string; title?: string; where?: string; instruction?: string; why?: string };
}

export interface GapsDoc {
  seq?: number;
  gaps: Gap[];
  left_out?: Record<string, number>;
  frame?: { scale_state?: string };
}

/** How a light group's photographs are developed; every number 0 leaves it as it is. */
export interface Recipe {
  recipe: 3;
  wb: [number, number, number] | null;
  /** An absolute white balance (Kelvin, tint) that no camera has turned into `wb` yet: what an imported preset carries. */
  light?: [number, number] | null;
  exposure: number;
  temperature: number;
  tint: number;
  contrast: number;
  highlights: number;
  shadows: number;
  whites: number;
  blacks: number;
  saturation: number;
  red: number;
  dehaze: number;
  /** Shadows, midtones, highlights, each red, green, blue. */
  grade: number[];
  /** Tone curves: 2..16 points in 0..1, sorted by x. */
  curve: CurvePoint[];
  curve_r: CurvePoint[];
  curve_g: CurvePoint[];
  curve_b: CurvePoint[];
  /** Eight colour bands each: red, orange, yellow, green, aqua, blue, purple, magenta. */
  hsl: { hue: number[]; saturation: number[]; luminance: number[] };
}

export type CurvePoint = [number, number];

export interface KelvinTint {
  kelvin: number;
  tint: number;
}

/** White balance as the server states it: beyond Kelvin and tint, the multipliers are the truth. */
export interface Balance extends KelvinTint {
  out_of_range?: boolean;
  wb?: number[];
}

export interface DevelopPreset {
  id: string;
  name: string;
  system: boolean;
  kind: 'matching' | 'look';
  recipe: Recipe;
}

export interface DevelopSample {
  photo_id: string;
  label: string;
}

export interface LightGroup {
  id: string;
  name: string;
  photos: number;
  raw: boolean;
  /** JPEG or video frames: the reduced panel. */
  reduced: boolean;
  preset: string;
  matching: Recipe;
  look: Recipe | null;
  samples: DevelopSample[];
  renditions: { matching_mb: number; count: number };
  /** Null for a `reduced` group: it has no sensor white balance to state in kelvin. */
  white_balance?: (Balance & { as_shot: Balance; look?: Balance | null }) | null;
  /** The white balance and exposure measured on the group, which its matching rendition starts at. */
  level?: { wb: [number, number, number] | null; exposure: number };
}

export interface DevelopView {
  groups: LightGroup[];
  originals_mb: number;
}

export type JobState = 'queued' | 'running' | 'done' | 'failed' | 'cancelled';

export interface JobStage {
  stage: string;
  state: 'waiting' | 'waiting for a node' | JobState;
  attempts: number;
  /** Why no node takes it, with the state 'waiting for a node'. */
  reason?: string;
  /** What a finished stage says is short of its purpose. */
  warning?: string;
  /** Why it failed; a job that is done all the same went without an extra. */
  error?: string;
  /** No node of the server could ever run it. */
  blocked?: boolean;
  /** Why the node that has it, or had it, was given it. */
  assigned_because?: string;
  /** The computer chosen for the pass, while this step waits for it. */
  waits_for_node?: string;
  /** What the only computer works or waits under: on battery, for power, short of memory. */
  condition?: string;
}

export interface Job {
  job_id?: string;
  /** Of a finished full pass, in the list. */
  outcome?: Outcome | null;
  product_states?: ProductState[];
  registration?: { photos?: number; registered?: number };
  kind?: string;
  state: JobState;
  progress: number;
  created_at?: string;
  server?: string;
  /** Whether the server it ran on still holds it. */
  on_server?: boolean;
  /** The label of the linked server at that address; null when none is linked. */
  server_label?: string | null;
  error?: string | null;
  stages?: JobStage[];
  warnings?: string[];
  result?: Record<string, unknown> | null;
  /** In the list, on a failed or cancelled job that can be tried again as it was asked. */
  retry?: { from_scratch: boolean };
}

export interface PhotoRef {
  run_id: string;
  photo_id: string;
}

export interface ProjectRow {
  id: string;
  name: string;
  /** The project cannot be opened: why, and where it is. */
  damaged?: { reason: string; path: string };
  created_at: string;
  photo_count: number;
  latest_photo?: PhotoRef | null;
  tags?: string[];
  archived?: boolean;
  /** Deleting it, or anything in it, is refused while this is on. */
  protected?: boolean;
  updated_at?: string;
  has_full_pass?: boolean;
  /** The share of its photographs the latest full pass placed. */
  placed_share?: number | null;
  /** The latest full pass's; null without one. */
  outcome?: Outcome | null;
  thumbnail?: string | null;
  /** A person chose the picture: the 3D view's own does not replace it. */
  picture_pinned?: boolean;
  workflow?: ProjectWorkflow | null;
}

export interface RunRow {
  run_id: string;
  kind: string;
  device: string | null;
  started_at: string;
  ended_at: string | null;
  photos: number;
  /** Of an open run: a photograph arrived in the last minute. */
  receiving?: boolean;
  /** What an import found in its folder; only on a run an import made. */
  import?: ImportCounts;
  /** The capture times an import split its runs by, or `undated`; only on a run an import made. */
  captured?: { from: string; to: string };
  undated?: boolean;
}

export interface ImportCounts {
  found: number;
  stored?: number;
  duplicates?: number;
  unreadable?: number;
  failed?: number;
  /** At most 100 of each; the counts above are whole. */
  unreadable_names?: string[];
  failed_names?: string[];
  /** The staging folder kept because a file failed. */
  kept_in?: string;
  /** Left out by the limit of one import. */
  not_imported?: number;
  unreadable_folders?: number;
  /** At most 100 of the unreadable, each with why. */
  not_imported_files?: NotImported[];
  /** The Studio stopped during this import; what to do about it. */
  broken_off?: string;
  /** Only on the run of a video's frames. */
  video?: VideoRead;
}

export interface VideoRead {
  name: string;
  state: 'waiting' | 'copying' | 'reading' | 'storing' | 'done' | 'done_short' | 'cancelled' | 'refused' | 'failed';
  looked: number;
  kept: number;
  settings: { frames_per_second: number; max_frames: number };
  /** The workflow has Extract frames off: the settings are the defaults. */
  defaults: boolean;
  reason?: string;
}

/** `run_id` is absent when nothing was new: `found` is then 0 and `runs` empty. */
export type ImportAnswer = { run_id?: string; found: number; runs: ImportRun[]; not_imported?: number; unreadable_folders?: number; message?: string; already?: number; deleted?: number; unreadable?: number; not_imported_files?: NotImported[]; unverified?: number; repaired?: number; not_supported?: NotSupported[]; not_supported_count?: number; workflow_chosen?: WorkflowChosen };

/** The workflow this import's photographs chose for a project that had none. */
export type WorkflowChosen = { id: string; name: string; why: string };

export type NotImported = { name: string; reason: string };
export type NotSupported = { name: string; why: string };
export type SetAsideFile = { id: number; name: string; bytes: number; reason: string; at: string; path: string };
export type SetAsideView = { items: SetAsideFile[]; count: number; bytes: number };

export type UploadAnswer = { run_id: string | null; photos: number; runs: ImportRun[]; missing: number; refused: string[]; already?: number; already_indices?: number[]; deleted?: number; deleted_indices?: number[]; unreadable?: number; not_imported_files?: NotImported[]; repaired?: number; items: { index: number | null; status: string }[]; workflow_chosen?: WorkflowChosen };

/** A paired phone; times are epoch seconds, null when never recorded. */
export type PairedPhone = { id: string; client_name: string; paired_at: number | null; last_used_at: number | null };

export interface ImportRun {
  run_id: string;
  found: number;
  /** The video this run takes its frames from; its `found` is 0 in the answer. */
  video?: string;
  /** Capture times on the camera's own clock, without a zone. */
  captured?: { from: string; to: string };
  /** The run of photographs that carry no capture time. */
  undated?: boolean;
}

export interface ImportPlace {
  root: string;
  rel: string;
  label: string;
  kind: 'card' | 'volume' | 'home' | 'folder';
  camera?: string;
  /** A disk or share that did not answer: named, not opened. */
  state?: 'unreadable';
  photographs?: number;
  raw?: number;
  videos?: number;
}

export interface BrowseAnswer {
  root: string;
  rel: string;
  path: string;
  parent: string | null;
  state: 'ok' | 'waiting_permission' | 'unreadable';
  here: { photographs: number; raw: number; videos?: number; not_supported?: number };
  under: { photographs: number; raw: number; videos?: number; not_supported?: number; complete: boolean };
  folders: { name: string; rel: string; photographs: number; raw: number; videos?: number; not_supported?: number; complete: boolean }[];
  samples: string[];
  /** The videos in this folder itself; the duration where the container says it. */
  videos?: { name: string; duration_s?: number }[];
  truncated: boolean;
}

export type PermissionState = 'allowed' | 'refused' | 'not_answered';

export interface ProjectDetail extends ProjectRow {
  runs: RunRow[];
  /** Only where there are any. */
  strays?: Strays;
  /** Reconstructions that went with a forgotten folder. */
  lost?: { id: string; kind: string; created_at: string; was_on: string }[];
  history: { at: string; who: string | null; what: string }[];
}

export interface Share {
  share_id: string;
  url: string;
  kind: string;
  created_at: string;
  reconstruction: string | null;
  revoked_at: string | null;
  /** The Recce server the share lives on; null for a share made before it was recorded. */
  server?: string | null;
  /** When the link stops working; null for one that never does. */
  expires_at?: string | null;
  expired?: boolean;
  /** Who can open the link, in words. */
  reach_words?: string;
  /** Opens of the share's page, counted by the gateway; null when the server did not say. */
  views?: number | null;
}

/** An address of the Studio as the iPhone sees it (recon.service.phone_address). */
export interface PhoneAddress {
  host: string;
  url: string;
  kind: string;
  works: boolean;
  reason: string;
  /** Covered by the app's settings and never seen to connect. */
  untried?: boolean;
}

export interface PhoneReach {
  addresses: PhoneAddress[];
  recommended: (PhoneAddress & { why: string }) | null;
  blockers: { id: string; text: string }[];
  /** About a certificate of the person's own. */
  warnings?: string[];
}

export interface PairingStart {
  code: string;
  expires_in_s: number;
  addresses: string[];
  /** Those of `addresses` an iPhone can use; absent from an older Studio. */
  usable_addresses?: string[];
  fingerprint?: string | null;
  scheme?: string;
  studio_name?: string;
  pair_url?: string;
}

export interface Datasheet {
  kind?: string;
  /** Of a full pass. */
  outcome?: Outcome | null;
  scale?: { state?: string; statement?: string; reason?: string; gps?: { usable?: boolean } };
  products?: { kind: string; file?: string; path?: string; view_path?: string; view_making?: boolean; bytes?: number; same_as?: string }[];
  /** `poses` names whose the mesh was fused at; null when the pass placed the photographs itself. */
  mesh?: { poses?: string | null };
  /** The extras the pass tried to make and lost. */
  failed?: { step: string; error: string }[];
  product_states?: ProductState[];
  [key: string]: unknown;
}

export type StudioEvent =
  | { type: 'photo_received'; data: { photo_id: string } }
  | { type: 'photo_placed'; data: { camera: Camera; latency_ms?: number } }
  | { type: 'photo_confirmed'; data: { camera: Camera } }
  | { type: 'points_added'; data: PointsPayload }
  | { type: 'points_reset'; data: { points: PointsPayload; cameras: Camera[] } }
  | {
      type: 'surface_updated';
      data: { version: number; file: string; floor_z?: number | null; triangles: number; views: number; extract_s?: number };
    }
  | {
      type: 'photo_registered';
      // reset: aligning to the priors moved the whole model; the page reloads the snapshot.
      data: { camera?: Camera; new_points: { xyz: number[]; rgb: number[] }; latency_ms?: number; reset?: boolean };
    }
  | { type: 'photo_held'; data: { photo_id: string; run_id?: string; reason: string; detail?: string } }
  | { type: 'gaps_updated'; data: { count: number; gaps: Gap[]; left_out?: Record<string, number>; photo_id?: string; latency_ms?: number } }
  | { type: 'run_ended'; data: { run_id?: string } }
  | { type: 'preview_rebuild'; data: Rebuild }
  | { type: 'job_status'; data: { job_id: string; state: JobState; progress: number; stages?: JobStage[]; error?: string } };

/** An event as it came off the stream, with the engine's sequence number when it sent one. */
export type Sequenced = StudioEvent & { seq?: number };

const enc = encodeURIComponent;
const json = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body) });

/** Two picked points as the routes take them: the coarser of each's screen and mesh detail. */
const ends = (a: SurfacePick, b: SurfacePick) => ({
  a: a.point,
  b: b.point,
  pixel: Math.max(a.pixel, b.pixel),
  detail: Math.max(a.detail, b.detail)
});

/** For routes whose answer is not read: it may be empty. */
async function send(path: string, init: RequestInit): Promise<void> {
  const headers: Record<string, string> = { ...authHeaders(), ...(init.body ? { 'Content-Type': 'application/json' } : {}) };
  const res = await fetch(API_BASE + path, { ...init, headers });
  if (!res.ok) await fail(res);
}

export const api = {
  catalogs: (signal?: AbortSignal) => request<CatalogsView>('/catalogs', { signal }),
  /** `existing`: only a folder that holds projects; nothing is made where it is gone. */
  createCatalog: (name: string, path?: string, existing?: boolean) => request<CatalogsView>('/catalogs', json({ name, path, existing })),
  openCatalog: (id: string) => request<CatalogsView>(`/catalogs/${enc(id)}/open`, { method: 'POST' }),
  renameCatalog: (id: string, name: string) => send(`/catalogs/${enc(id)}`, { method: 'PATCH', body: JSON.stringify({ name }) }),
  /** Takes it off the list; with `confirm` (its name) its folder is deleted too. */
  removeCatalog: (id: string, confirm?: string, giveUpMove?: boolean) =>
    send(`/catalogs/${enc(id)}${confirm !== undefined ? `?delete_files=true&confirm=${enc(confirm)}` : giveUpMove ? '?give_up_move=true' : ''}`, { method: 'DELETE' }),
  backupStatus: (id: string) => request<BackupStatus>(`/catalogs/${enc(id)}/backup`),
  backupContents: (id: string) => request<BackupContents>(`/catalogs/${enc(id)}/backup/contents`),
  /** Saved by the browser itself: the page never holds the file. */
  async downloadBackup(id: string, what: BackupChoice, refused: (said: string) => void) {
    download(await ticketed(`/catalogs/${enc(id)}/backup/file?what=${what}`), refused);
  },
  async importBackup(id: string, file: File): Promise<Brought> {
    const headers = { ...authHeaders(), 'Content-Type': 'application/zip' };
    const res = await fetch(`${API_BASE}/catalogs/${enc(id)}/backup/import`, { method: 'POST', body: file, headers });
    if (!res.ok) await fail(res);
    return (await res.json()) as Brought;
  },
  storage: (signal?: AbortSignal) => request<StorageView>('/storage', { signal }),
  storageOf: (id: string) => request<StorageView>(`/storage?catalog=${enc(id)}`),
  /** `to` null: back inside each project. */
  checkMove: (id: string, kind: LocationKind, to: Target | null) => request<MoveCheck>(locationUrl(id, kind), moveInit(kind, to, true)),
  startMove: (id: string, kind: LocationKind, to: Target | null) => request<Move>(locationUrl(id, kind), moveInit(kind, to, false)),
  adoptLocation: (id: string, kind: LocationKind, confirm: string) =>
    request<Location>(`${locationUrl(id, kind)}/adopt`, { method: 'POST', body: JSON.stringify({ confirm }) }),
  forgetCheck: (id: string, kind: LocationKind) =>
    request<Forgotten>(`${locationUrl(id, kind)}/forget`, { method: 'POST', body: JSON.stringify({ check: true }) }),
  forgetLocation: (id: string, kind: LocationKind, confirm: string) =>
    request<Forgotten>(`${locationUrl(id, kind)}/forget`, { method: 'POST', body: JSON.stringify({ confirm }) }),
  bringBack: (id: string, entry: string) =>
    request<BroughtBack>(`/catalogs/${enc(id)}/forgotten/${enc(entry)}/bring-back`, { method: 'POST' }),
  leaveForgotten: (id: string, entry: string) =>
    request<{ left: string }>(`/catalogs/${enc(id)}/forgotten/${enc(entry)}/leave`, { method: 'POST' }),
  deletePreview: (id: string) => request<DeletePreview>(`/catalogs/${enc(id)}/delete-preview`),
  move: (id: string) => request<Move>(`/moves/${enc(id)}`),
  cancelMove: (id: string) => request<Move>(`/moves/${enc(id)}/cancel`, { method: 'POST' }),
  resumeMove: (id: string) => request<Move>(`/moves/${enc(id)}/resume`, { method: 'POST' }),
  discardMove: (id: string) => request<Move>(`/moves/${enc(id)}/discard`, { method: 'POST' }),
  clearStaging: (id: string, ids: string[]) =>
    request<{ removed: number; bytes: number }>(`/storage/staging/clear?catalog=${enc(id)}`, { method: 'POST', body: JSON.stringify({ ids }) }),
  putAsideStaging: (catalog: string, id: string) =>
    request<{ put_aside: string }>(`/storage/staging/put-aside?catalog=${enc(catalog)}`, { method: 'POST', body: JSON.stringify({ id }) }),
  setAside: (project: string) => request<SetAsideView>(`/projects/${enc(project)}/set-aside`),
  retrySetAside: (project: string, id: number) => request<unknown>(`/projects/${enc(project)}/set-aside/${id}/retry`, { method: 'POST' }),
  deleteSetAside: (project: string, id: number) => request<unknown>(`/projects/${enc(project)}/set-aside/${id}`, { method: 'DELETE' }),
  finishStaging: (catalog: string, id: string) =>
    request<{ finishing: string }>(`/storage/staging/finish?catalog=${enc(catalog)}`, { method: 'POST', body: JSON.stringify({ id }) }),
  health: (signal?: AbortSignal) => request<{ ok: boolean; version: string }>('/health', { signal }),
  pairingStart: () => request<PairingStart>('/pairing/start', { method: 'POST' }),
  // The QR needs the bearer token, which an <img src> cannot send: fetch it and show a blob URL.
  pairingQr: async (): Promise<Blob> => {
    const res = await fetch(API_BASE + '/pairing/qr', { headers: authHeaders() });
    if (!res.ok) await fail(res);
    return await res.blob();
  },
  pairingAddresses: (signal?: AbortSignal) => request<PhoneReach>('/pairing/addresses', { signal }),
  pairings: (signal?: AbortSignal) => request<{ pairings: PairedPhone[] }>('/pairings', { signal }),
  removePairing: (id: string) => send(`/pairings/${enc(id)}`, { method: 'DELETE' }),
  projects: (signal?: AbortSignal) => request<ProjectRow[]>('/projects', { signal }),
  /** A sheet of scale markers (recon.markers), opened for printing; each sheet a new pair of IDs.
      The window is opened at once, in the click: a browser blocks one opened after a wait. */
  async markerSheet(first?: number) {
    const sheet = window.open('', '_blank');
    try {
      const q = first === undefined ? '' : `?first=${first}`;
      const url = await ticketed(`/markers/sheet.pdf${q}`);
      if (sheet) sheet.location.href = url;
      else window.location.assign(url);
    } catch (e) {
      sheet?.close();
      throw e;
    }
  },
  /** `of` 'preview': the view shows no product, and the Studio keeps a picture that does. */
  setThumbnail: (id: string, jpeg: Blob, pinned = false, of?: 'preview') =>
    fetch(`${API_BASE}/projects/${id}/thumbnail${pinned ? '?pinned=true' : of ? `?of=${of}` : ''}`, { method: 'PUT', body: jpeg, headers: { ...authHeaders(), 'Content-Type': 'image/jpeg' } }),
  clearThumbnail: (id: string) => request<{ thumbnail: null }>(`/projects/${id}/thumbnail`, { method: 'DELETE' }),
  /** The project's picture as an object URL (the bearer header rules out a plain img src). */
  async thumbnailUrl(id: string, signal?: AbortSignal): Promise<string | null> {
    const res = await fetch(`${API_BASE}/projects/${id}/thumbnail`, { headers: authHeaders(), signal });
    return res.ok ? URL.createObjectURL(await res.blob()) : null;
  },
  editProject: (id: string, edit: { name?: string; tags?: string[]; archived?: boolean; protected?: boolean; workflow?: { id: string; version?: number } }) =>
    request<ProjectRow>(`/projects/${id}`, { method: 'PATCH', body: JSON.stringify(edit) }),
  deleteProject: (id: string, confirm: string) =>
    request<{ deleted: string }>(`/projects/${id}?confirm=${encodeURIComponent(confirm)}`, { method: 'DELETE' }),
  /** The project as one zip: written by the Studio, which says what of it was gone already,
      then saved by the browser itself. */
  async exportProject(id: string, results: boolean, refused: (said: string) => void) {
    const made = await request<{ missing: number; files: string[]; download: string }>(`/projects/${id}/export?results=${results}&prepare=true`);
    download(await ticketed(made.download), refused);
    return made;
  },
  /** The model as a zip of the asked formats: made first, with what was made told at once, then
      saved by the browser itself. */
  async modelExport(
    id: string,
    opts: { formats: string[]; size_mm?: number; scale_ratio?: number; fill?: string; wall_mm?: number; bed_mm?: string },
    refused: (said: string) => void
  ): Promise<ModelExportReport> {
    const q = new URLSearchParams({ formats: opts.formats.join(','), prepare: 'true' });
    if (opts.size_mm) q.set('size_mm', String(opts.size_mm));
    if (opts.scale_ratio) q.set('scale_ratio', String(opts.scale_ratio));
    if (opts.fill) q.set('fill', opts.fill);
    if (opts.wall_mm) q.set('wall_mm', String(opts.wall_mm));
    if (opts.bed_mm) q.set('bed_mm', opts.bed_mm);
    const made = await request<{ report: ModelExportReport; download: string }>(`/projects/${id}/model-export?${q}`);
    download(await ticketed(made.download), refused);
    return made.report;
  },
  async importProject(file: File): Promise<ProjectRow> {
    const form = new FormData();
    form.append('file', file);
    const res = await fetch(`${API_BASE}/projects/import-archive`, { method: 'POST', body: form, headers: authHeaders() });
    if (!res.ok) await fail(res);
    return (await res.json()) as ProjectRow;
  },
  project: (id: string, signal?: AbortSignal) => request<ProjectDetail>(`/projects/${id}`, { signal }),
  createProject: (name: string, workflow?: { id: string }) => request<{ id: string }>('/projects', json({ name, workflow })),
  preview: (id: string, signal?: AbortSignal) => request<Snapshot>(`/projects/${id}/preview`, { signal }),
  gaps: (id: string, signal?: AbortSignal) => request<GapsDoc>(`/projects/${id}/gaps`, { signal }),
  // `pass` names an earlier pass to read; without it, the newest.
  datasheet: (id: string, signal?: AbortSignal, pass: string | null = null) => request<Datasheet>(`/projects/${id}/datasheet${ofPass(pass)}`, { signal }),
  scale: (id: string, signal?: AbortSignal, pass: string | null = null) => request<Scale>(`/projects/${id}/scale${ofPass(pass)}`, { signal }),
  passes: (id: string, signal?: AbortSignal) => request<PassRow[]>(`/projects/${id}/passes`, { signal }),
  passAlignment: (id: string, a: string, b: string, signal?: AbortSignal) => request<Alignment>(`/projects/${id}/passes/alignment?a=${enc(a)}&b=${enc(b)}`, { signal }),
  setPassPicture: (id: string, pass: string, jpeg: Blob) =>
    fetch(`${API_BASE}/projects/${id}/passes/${enc(pass)}/picture`, { method: 'PUT', body: jpeg, headers: { ...authHeaders(), 'Content-Type': 'image/jpeg' } }),
  async passPictureUrl(id: string, pass: string): Promise<string | null> {
    const res = await fetch(`${API_BASE}/projects/${id}/passes/${enc(pass)}/picture`, { headers: authHeaders() });
    return res.ok ? URL.createObjectURL(await res.blob()) : null;
  },
  setScaleTrust: (id: string, reconstruction: string, trust: 'model' | 'reference') =>
    request<Scale>(`/projects/${id}/scale`, { method: 'PUT', body: JSON.stringify({ reconstruction, trust }) }),
  measurements: (id: string, signal?: AbortSignal) => request<{ measurements: Measurement[] }>(`/projects/${id}/measurements`, { signal }),
  addMeasurement: (id: string, reconstruction: string, a: SurfacePick, b: SurfacePick) =>
    request<Measurement>(`/projects/${id}/measurements`, json({ reconstruction, ...ends(a, b) })),
  editMeasurement: (id: string, mid: string, edit: { name?: string; visible?: boolean }) =>
    request<Measurement>(`/projects/${id}/measurements/${enc(mid)}`, { method: 'PATCH', body: JSON.stringify(edit) }),
  deleteMeasurement: (id: string, mid: string) => send(`/projects/${id}/measurements/${enc(mid)}`, { method: 'DELETE' }),
  shapes: (id: string, signal?: AbortSignal) => request<{ shapes: ShapeRow[] }>(`/projects/${id}/shapes`, { signal }),
  addShape: (id: string, body: { reconstruction: string; on: string; kind: ShapeKind; name?: string; shape: Shape }) => request<ShapeRow>(`/projects/${id}/shapes`, json(body)),
  editShape: (id: string, sid: string, edit: { name?: string; visible?: boolean }) =>
    request<ShapeRow>(`/projects/${id}/shapes/${enc(sid)}`, { method: 'PATCH', body: JSON.stringify(edit) }),
  deleteShape: (id: string, sid: string) => send(`/projects/${id}/shapes/${enc(sid)}`, { method: 'DELETE' }),
  cancelShape: (id: string, sid: string) => request<ShapeRow>(`/projects/${id}/shapes/${enc(sid)}/cancel`, { method: 'POST' }),
  retryShape: (id: string, sid: string) => request<ShapeRow>(`/projects/${id}/shapes/${enc(sid)}/retry`, { method: 'POST' }),
  shapeOutline: (id: string, sid: string, signal?: AbortSignal) => request<Outline>(`/projects/${id}/shapes/${enc(sid)}/outline`, { signal }),
  async measurementsCsv(id: string): Promise<Blob> {
    const res = await fetch(`${API_BASE}/projects/${id}/measurements.csv`, { headers: authHeaders() });
    if (!res.ok) await fail(res);
    return res.blob();
  },
  references: (id: string, signal?: AbortSignal) => request<{ references: Reference[] }>(`/projects/${id}/scale-references`, { signal }),
  setReference: (
    id: string,
    body: {
      reconstruction: string;
      a: Vec3;
      b: Vec3;
      pixel: number | null;
      detail: number | null;
      distance: string;
      unit: string;
      sigma?: number;
      note?: string;
    }
  ) => request<{ id: string }>(`/projects/${id}/scale-reference`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteReference: (id: string, rid: string) => send(`/projects/${id}/scale-references/${enc(rid)}`, { method: 'DELETE' }),
  knownLengths: (id: string, signal?: AbortSignal, pass: string | null = null) => request<{ reconstruction: string; lengths: Known[] }>(`/projects/${id}/known-lengths${ofPass(pass)}`, { signal }),
  checkPoints: (id: string, signal?: AbortSignal, pass: string | null = null) => request<CheckPoints>(`/projects/${id}/check-points${ofPass(pass)}`, { signal }),
  giveCheckPoints: (id: string, body: { points?: string; observations?: string; unit: Unit }) =>
    request<CheckPoints>(`/projects/${id}/check-points`, { method: 'PUT', body: JSON.stringify(body) }),
  putCheckRoles: (id: string, body: { placed: boolean; roles?: Record<string, Role> | null }) =>
    request<CheckPoints>(`/projects/${id}/check-points/roles`, { method: 'PUT', body: JSON.stringify(body) }),
  removeCheckPoints: (id: string) => send(`/projects/${id}/check-points`, { method: 'DELETE' }),
  // Marking a surveyed point by hand (ADR-0050): none of these answers a surveyed position.
  marksOverview: (id: string, signal?: AbortSignal) => request<MarksOverview>(`/projects/${id}/check-points/marks`, { signal }),
  marksPoint: (id: string, label: string, signal?: AbortSignal) => request<PointView>(`/projects/${id}/check-points/marks/point?label=${encodeURIComponent(label)}`, { signal }),
  putMark: (id: string, body: { label: string; run_id: string; photo_id: string; x: number; y: number }) =>
    request<PointView>(`/projects/${id}/check-points/marks`, { method: 'PUT', body: JSON.stringify(body) }),
  removeMark: (id: string, label: string, runId: string, photoId: string) =>
    request<PointView>(`/projects/${id}/check-points/marks?${new URLSearchParams({ label, run_id: runId, photo_id: photoId })}`, { method: 'DELETE' }),
  bars: (id: string, signal?: AbortSignal, pass: string | null = null) => request<BarList>(`/projects/${id}/bars${ofPass(pass)}`, { signal }),
  addBar: (id: string, body: BarChange) => request<BarList>(`/projects/${id}/bars`, json(body)),
  editBar: (id: string, bar: string, body: BarChange) => request<BarList>(`/projects/${id}/bars/${enc(bar)}`, { method: 'PATCH', body: JSON.stringify(body) }),
  removeBar: (id: string, bar: string) => request<BarList>(`/projects/${id}/bars/${enc(bar)}`, { method: 'DELETE' }),
  barEnd: (id: string, bar: string, end: 'a' | 'b', signal?: AbortSignal) => request<PointView>(`/projects/${id}/bars/${enc(bar)}/ends/${end}`, { signal }),
  putBarEnd: (id: string, bar: string, end: 'a' | 'b', body: { run_id: string; photo_id: string; x: number; y: number }) =>
    request<PointView>(`/projects/${id}/bars/${enc(bar)}/ends/${end}`, { method: 'PUT', body: JSON.stringify(body) }),
  removeBarEnd: (id: string, bar: string, end: 'a' | 'b', runId: string, photoId: string) =>
    request<PointView>(`/projects/${id}/bars/${enc(bar)}/ends/${end}?${new URLSearchParams({ run_id: runId, photo_id: photoId })}`, { method: 'DELETE' }),
  /** Every mark as one observations file, and how many hand marks could not be written to it. */
  async marksFile(id: string) {
    const res = await fetch(`${API_BASE}/projects/${id}/check-points/observations.csv`, { headers: authHeaders() });
    if (!res.ok) await fail(res);
    return { blob: await res.blob(), leftOut: Number(res.headers.get('X-Recce-Marks-Left-Out')) || 0 };
  },
  checkSightings: (id: string, point: string, signal?: AbortSignal, pass: string | null = null) =>
    request<Sightings>(`/projects/${id}/check-points/photographs?point=${encodeURIComponent(point)}${pass ? `&reconstruction=${encodeURIComponent(pass)}` : ''}`, { signal }),
  sheetLook: (id: string, signal?: AbortSignal, pass: string | null = null) => request<SheetLook>(`/projects/${id}/marker-sheet${ofPass(pass)}`, { signal }),
  /** A region of a photograph in pixels of its full size, as an object URL, and the file it was
      cut from. */
  async region(id: string, runId: string, photoId: string, r: Region, size: number, signal?: AbortSignal, pass: string | null = null) {
    const query = new URLSearchParams({ x: String(r.x), y: String(r.y), w: String(r.w), h: String(r.h), size: String(size), ...(pass ? { reconstruction: pass } : {}) });
    const res = await fetch(`${API_BASE}/projects/${id}/photos/${enc(runId)}/${enc(photoId)}/region?${query}`, { headers: authHeaders(), signal });
    if (!res.ok) await fail(res);
    return {
      url: URL.createObjectURL(await res.blob()),
      copy: res.headers.get('x-recce-copy') ?? 'photograph',
      copyPx: Number(res.headers.get('x-recce-copy-px') ?? 1)
    };
  },
  /** The centre of a printed target near a pixel of a photograph, from the photograph alone. */
  targetCentre: async (id: string, runId: string, photoId: string, at: [number, number], signal?: AbortSignal) => {
    const query = new URLSearchParams({ x: String(at[0]), y: String(at[1]) });
    return (await request<{ found: { x: number; y: number } | null }>(`/projects/${id}/photos/${enc(runId)}/${enc(photoId)}/target-centre?${query}`, { signal })).found;
  },
  passCameras: (id: string, signal?: AbortSignal, pass: string | null = null) => request<PassView>(`/projects/${id}/full-pass/cameras${ofPass(pass)}`, { signal }),
  notices: (signal?: AbortSignal) => request<NoticeList>('/notifications', { signal }),
  readNotices: (ids?: string[]) => request<NoticeList>('/notifications/read', json({ ids: ids ?? null })),
  servers: (signal?: AbortSignal) => request<{ servers: LinkedServer[] }>('/servers', { signal }),
  linkServer: (server: string, token: string, pin = '') => request<LinkedServer>('/servers', json({ server, token, pin })),
  pairServer: (server: string, code: string, pin = '') => request<LinkedServer>('/servers/pair', json({ server, code, pin })),
  joinServer: (line: string) => request<LinkedServer>('/servers/join', json({ line })),
  defaultServer: (id: string) => request<unknown>('/servers/default', { method: 'PUT', body: JSON.stringify({ id }) }),
  forgetServer: (id: string) => request<unknown>(`/servers/${enc(id)}`, { method: 'DELETE' }),
  leaveServer: (id: string, label: string) =>
    request<{ deleted: Deleted | null }>(`/servers/${enc(id)}?leave=true&confirm=${enc(label)}`, { method: 'DELETE' }),
  allowOwner: (id: string, allows_owner_access: boolean) =>
    request<unknown>(`/servers/${enc(id)}/me`, { method: 'PATCH', body: JSON.stringify({ allows_owner_access }) }),
  serverAddresses: (id: string) => request<{ addresses: string[] }>(`/servers/${enc(id)}/addresses`),
  invite: (id: string, name: string, address: string) =>
    request<{ line: string; expires_at: string }>(`/servers/${enc(id)}/invitations`, json({ name, address })),
  invitations: (id: string) => request<Invitation[]>(`/servers/${enc(id)}/invitations`),
  withdrawInvitation: (id: string, invitation: string) =>
    request<unknown>(`/servers/${enc(id)}/invitations/${enc(invitation)}`, { method: 'DELETE' }),
  members: (id: string) => request<Member[]>(`/servers/${enc(id)}/members`),
  nodeScores: (id: string) => request<{ on: boolean }>(`/servers/${enc(id)}/scores`),
  setNodeScores: (id: string, on: boolean) => request<{ on: boolean }>(`/servers/${enc(id)}/scores`, { method: 'PUT', body: JSON.stringify({ on }) }),
  publicUrl: (id: string) => request<{ url: string | null }>(`/servers/${enc(id)}/public-url`),
  setPublicUrl: (id: string, url: string | null) => request<{ url: string | null }>(`/servers/${enc(id)}/public-url`, { method: 'PUT', body: JSON.stringify({ url }) }),
  deleteServerJob: (id: string, jobId: string) => request<{ freed_bytes: number }>(`/projects/${id}/jobs/${enc(jobId)}/server`, { method: 'DELETE' }),
  logins: (id: string) => request<Login[]>(`/servers/${enc(id)}/logins`),
  removeLogin: (id: string, login: string) =>
    request<{ removed: boolean }>(`/servers/${enc(id)}/logins/${enc(login)}`, { method: 'DELETE' }),
  removeMember: (id: string, member: string, name: string) =>
    request<Deleted>(`/servers/${enc(id)}/members/${enc(member)}?confirm=${enc(name)}`, { method: 'DELETE' }),
  studioSettings: () => request<StudioSettings>('/studio-settings'),
  setStudioSettings: (settings: Partial<StudioSettings>) => request<StudioSettings>('/studio-settings', { method: 'PUT', body: JSON.stringify(settings) }),
  nodes: (signal?: AbortSignal) => request<NodesView>('/nodes', { signal }),
  about: (signal?: AbortSignal) => request<About>('/about', { signal }),
  licences: (signal?: AbortSignal) => request<Licences>('/licences', { signal }),
  thisComputer: () => request<ThisComputer>('/this-computer'),
  retryThisComputer: () => request<ThisComputer>('/this-computer/retry', { method: 'POST' }),
  enableThisComputer: () => request<ThisComputer>('/this-computer/enable', { method: 'POST' }),
  programs: () => request<{ programs: Program[] }>('/programs'),
  downloadProgram: (name: string) => request<{ programs: Program[] }>(`/programs/${enc(name)}/download`, { method: 'POST' }),
  cancelDownload: (name: string) => request<{ programs: Program[] }>(`/programs/${enc(name)}/download`, { method: 'DELETE' }),
  removeProgram: (name: string) => request<{ programs: Program[] }>(`/programs/${enc(name)}`, { method: 'DELETE' }),
  nodeAction: (server: string, id: string, action: 'pause' | 'resume') =>
    request<unknown>(`/nodes/${enc(id)}/${action}?server=${enc(server)}`, { method: 'POST' }),
  unpairNode: (server: string, id: string) => request<unknown>(`/nodes/${enc(id)}?server=${enc(server)}`, { method: 'DELETE' }),
  nodePairCode: (server: string) =>
    request<{ code: string; expires_in_s: number; server: string; build: string | null; install: { studio: string; line: string; via?: string }[] }>(
      `/nodes/pair-code?server=${enc(server)}`,
      { method: 'POST' }
    ),
  advice: (id: string, kind?: CaptureKind, signal?: AbortSignal) =>
    request<Advice>(`/projects/${id}/advice${kind ? `?kind=${kind}` : ''}`, { signal }),
  nextPass: (id: string, signal?: AbortSignal, map = false) => request<NextPassAnswer>(`/projects/${id}/next-pass${map ? '?map=true' : ''}`, { signal }),
  findings: (id: string, signal?: AbortSignal, pass: string | null = null) => request<Findings>(`/projects/${id}/findings${ofPass(pass)}`, { signal }),
  /** The products and node targets come from the project's workflow unless `products` is given. */
  /** `node`: a render node's key or 'auto', remembered for the project; none: as remembered. */
  fullPass: (id: string, node?: string) =>
    request<{ job_id: string }>(`/projects/${id}/full-pass`, json(node ? { node } : {})),
  /** The last pass again with these catalogue steps switched on; `redo`: it was out of date. */
  addProducts: (id: string, add: string[], node?: string) =>
    request<{ job_id: string; redo: boolean }>(`/projects/${id}/full-pass`, json({ add, ...(node ? { node } : {}) })),
  runsOn: (id: string, add?: string) => request<RunsOn>(`/projects/${id}/runs-on${add ? `?add=${enc(add)}` : ''}`),
  /** A waiting pass stops waiting for its computer. */
  continueAutomatic: (id: string, jobId: string) =>
    request<{ job_id: string }>(`/projects/${id}/jobs/${jobId}/automatic`, { method: 'POST' }),
  /** A new pass that asks for what this failed or cancelled one did. */
  retryJob: (id: string, jobId: string) =>
    request<{ job_id: string }>(`/projects/${id}/jobs/${jobId}/retry`, { method: 'POST' }),
  endRun: (id: string, runId: string) => request<{ ok: boolean }>(`/projects/${id}/runs/${runId}/end`, { method: 'POST' }),
  cancelJob: (id: string, jobId: string) =>
    request<{ job_id: string; state: JobState }>(`/projects/${id}/jobs/${jobId}/cancel`, { method: 'POST' }),
  jobs: (id: string, signal?: AbortSignal) => request<Job[]>(`/projects/${id}/jobs`, { signal }),
  job: (id: string, jobId: string, signal?: AbortSignal) => request<Job>(`/projects/${id}/jobs/${jobId}`, { signal }),
  shares: (id: string, signal?: AbortSignal) => request<Share[]>(`/projects/${id}/shares`, { signal }),
  share: (id: string, options?: ShareOptions) =>
    request<{ url: string; share_id?: string; reach_words?: string }>(`/projects/${id}/shares`, json(shareBody(options))),
  revokeShare: (id: string, shareId: string) =>
    request<{ ok: boolean; revoked_at: string }>(`/projects/${id}/shares/${enc(shareId)}`, { method: 'DELETE' }),
  addPhotographs: (id: string, body: { root: string; rel: string; workflow?: { id: string }; include_deleted?: boolean }) =>
    request<ImportAnswer>(`/projects/${id}/import`, json(body)),
  importPlaces: (signal?: AbortSignal) => request<{ local: boolean; ask: boolean; places: ImportPlace[] }>('/import/places', { signal }),
  importBrowse: (root: string, rel: string, signal?: AbortSignal) =>
    request<BrowseAnswer>(`/import/browse?root=${enc(root)}&rel=${enc(rel)}`, { signal }),
  /** A picture of a file not yet in a project, as an object URL. */
  async importThumb(root: string, rel: string): Promise<string | null> {
    const res = await fetch(`${API_BASE}/import/thumbnail?root=${enc(root)}&rel=${enc(rel)}`, { headers: authHeaders() });
    if (res.status === 401) auth.refused();
    return res.ok ? URL.createObjectURL(await res.blob()) : null;
  },
  permissionsDue: () => request<{ ask: boolean }>('/import/permissions'),
  setup: () => request<SetupView>('/setup'),
  setupRecord: (step: SetupStepId | 'all', state: 'done' | 'skipped') => request<SetupView>(`/setup/${step}`, json({ state })),
  setupReset: () => request<SetupView>('/setup/reset', { method: 'POST' }),
  serverLine: (host: string) => request<{ lines: string[]; built: boolean; local: string[] }>(`/setup/server-line?host=${enc(host)}`),
  /** No more video is read; what is stored stays. */
  cancelImport: (id: string) => request<{ cancelling: boolean }>(`/projects/${id}/import/cancel`, { method: 'POST' }),
  askPermissions: (skip = false) => request<{ places: { label: string; state: PermissionState }[] }>('/import/permissions', json({ skip })),
  startUpload: (id: string, body: { device: string; workflow?: { id: string }; items: { index: number; name: string; bytes: number }[] }) =>
    request<{ run_id: string }>(`/projects/${id}/uploads`, json(body)),
  /** One file of an upload. XMLHttpRequest, for fetch tells nothing of what has been sent. */
  sendUpload(id: string, upload: string, file: Blob, name: string, index: number, sha256: string | null, progress: (bytes: number) => void, signal?: AbortSignal): Promise<void> {
    const form = new FormData();
    form.append('file', file, name);
    form.append('index', String(index));
    if (sha256) form.append('sha256', sha256);
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open('POST', `${API_BASE}/projects/${id}/uploads/${enc(upload)}/${isVideo(name) ? 'videos' : 'files'}`);
      for (const [key, value] of Object.entries(authHeaders())) x.setRequestHeader(key, value);
      x.upload.onprogress = (e) => progress(e.loaded);
      x.onerror = () => reject(new ApiError(0, 'the Studio did not answer'));
      x.onabort = () => reject(new ApiError(0, 'cancelled'));
      x.onload = () => {
        if (x.status >= 200 && x.status < 300) return resolve();
        if (x.status === 401) auth.refused();
        let detail = x.statusText;
        try {
          const found = JSON.parse(x.responseText).detail;
          detail = typeof found === 'string' ? found : (found?.message ?? detail);
        } catch {
          /* no JSON body */
        }
        const after = Number(x.getResponseHeader('Retry-After')) || undefined;
        reject(Object.assign(new ApiError(x.status, errorText(x.status, detail)), { retryAfter: after }));
      };
      signal?.addEventListener('abort', () => x.abort(), { once: true });
      x.send(form);
    });
  },
  /** `onlyNew`: leave out what the project holds or a person deleted from it. */
  finishUpload: (id: string, upload: string, partial: boolean, onlyNew: boolean) =>
    request<UploadAnswer>(`/projects/${id}/uploads/${enc(upload)}/finish?partial=${partial}&only_new=${onlyNew}`, { method: 'POST' }),
  cancelUpload: (id: string, upload: string) => send(`/projects/${id}/uploads/${enc(upload)}`, { method: 'DELETE' }),
  workflows: (signal?: AbortSignal) => request<WorkflowList>('/workflows', { signal }),
  workflow: (id: string, version?: number, signal?: AbortSignal) =>
    request<Workflow>(`/workflows/${enc(id)}${version === undefined ? '' : `?version=${version}`}`, { signal }),
  createWorkflow: (name: string, from?: { id: string; version?: number }) => request<Workflow>('/workflows', json({ name, from })),
  saveWorkflow: (id: string, edit: { name?: string; description?: string; steps: WorkflowSteps; server?: string | null }) =>
    request<Workflow>(`/workflows/${enc(id)}`, { method: 'PUT', body: JSON.stringify(edit) }),
  async deleteWorkflow(id: string): Promise<void> {
    const res = await fetch(`${API_BASE}/workflows/${enc(id)}`, { method: 'DELETE', headers: authHeaders() });
    if (!res.ok) await fail(res);
  },
  async exportWorkflow(id: string, name: string) {
    const res = await fetch(`${API_BASE}/workflows/${enc(id)}/export`, { headers: authHeaders() });
    if (!res.ok) await fail(res);
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement('a'), { href: url, download: `${name}.workflow.json` });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  },
  async importWorkflow(file: File): Promise<Workflow> {
    const form = new FormData();
    form.append('file', file);
    const res = await fetch(`${API_BASE}/workflows/import`, { method: 'POST', body: form, headers: authHeaders() });
    if (!res.ok) await fail(res);
    return (await res.json()) as Workflow;
  },
  developPresets: (signal?: AbortSignal) => request<{ presets: DevelopPreset[] }>('/develop/presets', { signal }),
  saveDevelopPreset: (preset: { name: string; kind: DevelopPreset['kind']; recipe: Recipe }) =>
    request<DevelopPreset>('/develop/presets', json(preset)),
  /** A preset from a Lightroom sidecar (.xmp) or a developed photograph that carries its settings. */
  async importDevelopPreset(file: File, kind: DevelopPreset['kind']): Promise<{ preset: DevelopPreset; report: { read: string[]; approximate: string[]; skipped: string[] } }> {
    const form = new FormData();
    form.append('file', file);
    const res = await fetch(`${API_BASE}/develop/presets/import?kind=${kind}`, { method: 'POST', body: form, headers: authHeaders() });
    if (!res.ok) await fail(res);
    return res.json();
  },
  /** What a photograph's file says about itself (size, camera, lens, exposure). */
  photoInfo: (id: string, groupId: string, photoId: string, signal?: AbortSignal) =>
    request<PhotoInfo>(`/projects/${id}/develop/${enc(groupId)}/photos/${enc(photoId)}/info`, { signal }),
  deleteDevelopPreset: (id: string) => request<{ deleted: string }>(`/develop/presets/${enc(id)}`, { method: 'DELETE' }),
  develop: (id: string, signal?: AbortSignal) => request<DevelopView>(`/projects/${id}/develop`, { signal }),
  saveLightGroup: (id: string, groupId: string, edit: { preset?: string; matching?: Recipe; look?: Recipe | null }) =>
    request<LightGroup>(`/projects/${id}/develop/${enc(groupId)}`, { method: 'PUT', body: JSON.stringify(edit) }),
  resetLightGroup: (id: string, groupId: string) =>
    request<LightGroup>(`/projects/${id}/develop/${enc(groupId)}/reset`, { method: 'POST' }),
  /** The multipliers a temperature and tint mean for this group; computes only. */
  developWhiteBalance: (id: string, groupId: string, body: KelvinTint, signal?: AbortSignal) =>
    request<KelvinTint & { wb: [number, number, number] }>(`/projects/${id}/develop/${enc(groupId)}/white-balance`, { ...json(body), signal }),
  /** The multipliers that make the clicked spot grey; `x` and `y` are fractions of the photograph. */
  developPickNeutral: (id: string, groupId: string, body: { photo_id: string; x: number; y: number }, signal?: AbortSignal) =>
    request<{ wb: [number, number, number]; kelvin: number | null; tint: number | null }>(`/projects/${id}/develop/${enc(groupId)}/pick-neutral`, { ...json(body), signal }),
  /** A developed photograph as a JPEG; a null recipe gives it as imported. */
  async developPreview(id: string, groupId: string, body: { photo_id: string; recipe: Recipe | null; long_side?: number }, signal?: AbortSignal) {
    const res = await fetch(`${API_BASE}/projects/${id}/develop/${enc(groupId)}/preview`, {
      ...json(body),
      headers: { ...authHeaders(), 'Content-Type': 'application/json' },
      signal
    });
    if (!res.ok) await fail(res);
    return res.blob();
  },
  photos: (id: string, filter: Filter, offset: number, limit: number, signal?: AbortSignal) =>
    request<PhotoList>(`/projects/${id}/photos?${photoQuery(filter, offset, limit)}`, { signal }),
  includePhotos: (id: string, photos: PhotoKey[]) =>
    request<{ changed: number }>(`/projects/${id}/photos/include`, json({ photos })),
  flagPhotos: (id: string, body: FlagBody) =>
    request<{ changed: number; counts: Counts }>(`/projects/${id}/photos`, { method: 'PATCH', body: JSON.stringify(body) }),
  photo: (id: string, runId: string, photoId: string, signal?: AbortSignal) =>
    request<PhotoDetail>(`/projects/${id}/photos/${enc(runId)}/${enc(photoId)}`, { signal }),
  deleteRejected: (id: string, run: string | null) =>
    request<{ deleted: number; bytes: number; trash: unknown }>(`/projects/${id}/photos/delete-rejected`, run ? json({ run }) : { method: 'POST' }),
  trash: (id: string, signal?: AbortSignal) => request<{ batches: TrashBatch[] }>(`/projects/${id}/trash`, { signal }),
  restoreTrash: (id: string, batch: string) => send(`/projects/${id}/trash/${enc(batch)}/restore`, { method: 'POST' }),
  deleteTrash: (id: string, batch: string) => send(`/projects/${id}/trash/${enc(batch)}`, { method: 'DELETE' }),
  deleteRun: (id: string, runId: string) => send(`/projects/${id}/runs/${enc(runId)}`, { method: 'DELETE' }),
  /** The path a photograph's row gives, fetched with the token. */
  async thumbAt(path: string, signal?: AbortSignal): Promise<Blob> {
    const url = path.startsWith('/api/') ? path : `${API_BASE}/${path.replace(/^\//, '')}`;
    const res = await fetch(url, { headers: authHeaders(), signal });
    if (!res.ok) await fail(res);
    return res.blob();
  },
  runInventory: (id: string, runId: string, signal?: AbortSignal) =>
    request<Inventory>(`/projects/${id}/runs/${enc(runId)}/inventory?items=false`, { signal }),
  jobInventory: (id: string, jobId: string, items = false, signal?: AbortSignal) =>
    request<Inventory>(`/projects/${id}/jobs/${enc(jobId)}/inventory?items=${items}`, { signal }),
  /** Answers when every file is read, minutes on a large project. A failed check answers 200 with why. */
  async verify(id: string): Promise<VerifyResult> {
    const got = await request<VerifyResult & { detail?: string }>(`/projects/${id}/verify`, { method: 'POST' });
    if (got.detail) throw new Error(got.detail);
    return got;
  },
  /** A photograph's thumbnail as an object URL (the bearer header rules out a plain img src). */
  async thumb(id: string, runId: string, photoId: string): Promise<string | null> {
    const res = await fetch(`${API_BASE}/projects/${id}/thumbs/${enc(runId)}/${enc(photoId)}`, { headers: authHeaders() });
    if (res.status === 401) auth.refused();
    return res.ok ? URL.createObjectURL(await res.blob()) : null;
  },
  async file(id: string, path: string, signal?: AbortSignal, progress?: Progress): Promise<ArrayBuffer> {
    const res = await fetch(`${API_BASE}/projects/${id}/files/${path.split('/').map(enc).join('/')}`, {
      headers: authHeaders(),
      signal
    });
    if (!res.ok) await fail(res);
    return progress ? readBytes(res, progress) : res.arrayBuffer();
  }
};

/** The engine sends a keepalive every 15 s; a stream silent for longer than this is dead. */
export const STREAM_SILENCE_MS = 45_000;
// The Studio refuses a longer one (`limits.PROJECT_NAME_CHARS`): a name is one line on its card.
export const PROJECT_NAME_CHARS = 30;

/**
 * Server-sent events over fetch, because EventSource cannot send the bearer header. Reconnects
 * with a back-off, drops a connection that goes silent, and says when it is connected again so
 * the caller can catch up on what it missed. Returns a stop function.
 */
export function subscribe(
  projectId: string,
  handlers: { event: (e: Sequenced) => void; state: (connected: boolean) => void }
): () => void {
  return stream(`/projects/${projectId}/events`, handlers);
}

/** The Studio's own events, not a project's. */
export function subscribeStudio(handlers: { event: (e: { type: string; data: unknown }) => void; state: (connected: boolean) => void }): () => void {
  return stream('/events', handlers);
}

function stream<E>(path: string, handlers: { event: (e: E) => void; state: (connected: boolean) => void }): () => void {
  let stopped = false;
  let conn: AbortController | null = null;

  async function run() {
    let delay = 500;
    while (!stopped) {
      conn = new AbortController();
      let watchdog: ReturnType<typeof setTimeout> | undefined;
      const feed = () => {
        clearTimeout(watchdog);
        watchdog = setTimeout(() => conn?.abort(), STREAM_SILENCE_MS);
      };
      try {
        feed();
        const res = await fetch(API_BASE + path, {
          headers: { ...authHeaders(), Accept: 'text/event-stream' },
          signal: conn.signal
        });
        if (res.status === 401) auth.refused();
        if (!res.ok || !res.body) throw new Error(`events ${res.status}`);
        handlers.state(true);
        delay = 500;
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
        let buf = '';
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          feed();
          const { frames, rest } = splitFrames(buf + value);
          buf = rest;
          for (const f of frames) {
            const parsed = parseFrame(f);
            if (parsed) handlers.event(parsed as E);
          }
        }
      } catch {
        /* aborted, refused or dropped: retried below */
      } finally {
        clearTimeout(watchdog);
      }
      if (stopped) return;
      handlers.state(false);
      await new Promise((r) => setTimeout(r, delay));
      delay = Math.min(delay * 2, 5000);
    }
  }
  void run();
  return () => {
    stopped = true;
    conn?.abort();
  };
}
