// Client for Contract 2 (docs/wip/build-plan-e2e-2026-12-22.md): the Studio engine's HTTP API.
import { writable, get } from 'svelte/store';

export const API_BASE: string = (import.meta.env.VITE_API_BASE as string | undefined) ?? '/api/v1';

const TOKEN_KEY = 'recce.studio.token';

function stored(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) ?? '';
  } catch {
    return '';
  }
}

export const token = writable<string>(stored());
token.subscribe((t) => {
  try {
    if (t) localStorage.setItem(TOKEN_KEY, t);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: the token lives for this page only */
  }
});

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string
  ) {
    super(message);
  }
}

export function authHeaders(): Record<string, string> {
  const t = get(token);
  return t ? { Authorization: `Bearer ${t}` } : {};
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...authHeaders(), ...(init.headers as Record<string, string>) };
  if (init.body) headers['Content-Type'] = 'application/json';
  const res = await fetch(API_BASE + path, { ...init, headers });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = j.detail ?? j.error ?? detail;
    } catch {
      /* no JSON body */
    }
    throw new ApiError(res.status, `${res.status} ${typeof detail === 'string' ? detail : JSON.stringify(detail)}`);
  }
  return (await res.json()) as T;
}

export type Vec3 = [number, number, number];

// A camera on the wire (Amendment 1, item 5): camera-to-world, OpenCV camera axes, world z up.
// With device poses every photograph stands at the device's pose (ADR-0001); `confirmed` says
// the images joined it, `agreement_m` how far they put it from the device.
export interface Camera {
  photo_id: string;
  run_id: string;
  registered: boolean;
  confirmed?: boolean;
  placed_by?: 'device' | 'images' | null;
  agreement_m?: number | null;
  depth_m?: number | null;
  component?: number | null;
  position: { x: number; y: number; z: number } | null;
  orientation: { x: number; y: number; z: number; w: number } | null;
  direction: 'camera_to_world';
  intrinsics: { fx: number; fy: number; cx: number; cy: number; width: number; height: number };
}

export interface Snapshot {
  scale_state: string;
  frame: { name: string; up: string | null };
  cameras: Camera[];
  points: { count: number; xyz: number[]; rgb: number[] };
  surface?: { version: number; file: string; views: number } | null;
  floor_z?: number | null;
  latency?: {
    received_to_placed?: { n: number; median_s: number; p95_s: number; max_s: number } | null;
    received_to_gaps_updated?: { n: number; median_s: number; p95_s: number; max_s: number } | null;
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
  text?: { title?: string; where?: string; instruction?: string; why?: string };
}

export interface GapsDoc {
  gaps: Gap[];
  left_out?: Record<string, number>;
  frame?: { scale_state?: string };
}

export interface Job {
  state: 'queued' | 'running' | 'done' | 'failed';
  progress: number;
  result?: Record<string, unknown> | null;
}

export interface ProjectRow {
  id: string;
  name: string;
  created_at: string;
  photo_count: number;
}

export interface PairingStart {
  code: string;
  expires_in_s: number;
  addresses: string[];
  fingerprint?: string | null;
  scheme?: string;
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
      // reset: aligning to the priors moved the whole model; the scene reloads the snapshot.
      data: { camera?: Camera; new_points: { xyz: number[]; rgb: number[] }; latency_ms?: number; reset?: boolean };
    }
  | { type: 'photo_held'; data: { photo_id: string; run_id?: string; reason: string } }
  | { type: 'gaps_updated'; data: { count: number; gaps: Gap[]; left_out?: Record<string, number>; photo_id?: string; latency_ms?: number } }
  | { type: 'run_ended'; data: Record<string, never> }
  | { type: 'job_status'; data: { job_id: string; state: Job['state']; progress: number } };

export const api = {
  health: () => request<{ ok: boolean; version: string }>('/health'),
  pairingStart: () => request<PairingStart>('/pairing/start', { method: 'POST' }),
  projects: () => request<ProjectRow[]>('/projects'),
  createProject: (name: string) =>
    request<{ id: string }>('/projects', { method: 'POST', body: JSON.stringify({ name }) }),
  preview: (id: string) => request<Snapshot>(`/projects/${id}/preview`),
  gaps: (id: string) => request<GapsDoc>(`/projects/${id}/gaps`),
  datasheet: (id: string) => request<Record<string, unknown>>(`/projects/${id}/datasheet`),
  fullPass: (id: string, server: string, server_token: string) =>
    request<{ job_id: string }>(`/projects/${id}/full-pass`, {
      method: 'POST',
      body: JSON.stringify({ server, server_token })
    }),
  job: (id: string, jobId: string) => request<Job>(`/projects/${id}/jobs/${jobId}`),
  share: (id: string) =>
    request<{ url: string }>(`/projects/${id}/shares`, { method: 'POST', body: JSON.stringify({ kind: 'anonymous' }) }),
  /** A photograph's thumbnail as an object URL (the bearer header rules out a plain img src). */
  async thumb(id: string, runId: string, photoId: string): Promise<string | null> {
    const res = await fetch(
      `${API_BASE}/projects/${id}/thumbs/${encodeURIComponent(runId)}/${encodeURIComponent(photoId)}`,
      { headers: authHeaders() }
    );
    return res.ok ? URL.createObjectURL(await res.blob()) : null;
  },
  async file(id: string, path: string): Promise<ArrayBuffer> {
    const res = await fetch(`${API_BASE}/projects/${id}/files/${path.split('/').map(encodeURIComponent).join('/')}`, {
      headers: authHeaders()
    });
    if (!res.ok) throw new ApiError(res.status, `${res.status} ${res.statusText}`);
    return res.arrayBuffer();
  }
};

/**
 * Server-sent events over fetch, because EventSource cannot send the bearer header.
 * Reconnects with a short back-off; returns a stop function.
 */
export function subscribe(
  projectId: string,
  onEvent: (e: StudioEvent) => void,
  onState: (connected: boolean) => void
): () => void {
  const ctrl = new AbortController();
  let stopped = false;

  async function run() {
    let delay = 500;
    while (!stopped) {
      try {
        const res = await fetch(`${API_BASE}/projects/${projectId}/events`, {
          headers: { ...authHeaders(), Accept: 'text/event-stream' },
          signal: ctrl.signal
        });
        if (!res.ok || !res.body) throw new Error(`events ${res.status}`);
        onState(true);
        delay = 500;
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
        let buf = '';
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += value.replace(/\r\n/g, '\n');
          let i: number;
          while ((i = buf.indexOf('\n\n')) >= 0) {
            const frame = buf.slice(0, i);
            buf = buf.slice(i + 2);
            const parsed = parseFrame(frame);
            if (parsed) onEvent(parsed);
          }
        }
      } catch {
        if (stopped) return;
      }
      onState(false);
      await new Promise((r) => setTimeout(r, delay));
      delay = Math.min(delay * 2, 5000);
    }
  }
  void run();
  return () => {
    stopped = true;
    ctrl.abort();
  };
}

function parseFrame(frame: string): StudioEvent | null {
  let type = 'message';
  const data: string[] = [];
  for (const line of frame.split('\n')) {
    if (line.startsWith(':')) continue;
    if (line.startsWith('event:')) type = line.slice(6).trim();
    else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''));
  }
  if (!data.length) return null;
  try {
    return { type, data: JSON.parse(data.join('\n')) } as StudioEvent;
  } catch {
    return null;
  }
}
