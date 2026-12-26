// A mock of the Studio engine's HTTP API (Contract 2, docs/wip/build-plan-e2e-2026-12-22.md).
// It replays a synthetic scan as server-sent events so the UI runs without the Python service.
// Node only, no packages. Usage: node mock/server.mjs  (env: PORT, MOCK_INTERVAL_MS, MOCK_PHOTOS)
//
// It also serves the built app (apps/studio/build) with the SPA fallback, as the engine will.
import http from 'node:http';
import { readFile } from 'node:fs/promises';
import { existsSync, statSync } from 'node:fs';
import { dirname, extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';
import { randomBytes } from 'node:crypto';

const PORT = Number(process.env.PORT ?? 8787);
const INTERVAL = Number(process.env.MOCK_INTERVAL_MS ?? 700);
const PHOTOS = Number(process.env.MOCK_PHOTOS ?? 36);
// The scan is replayed as two runs (the second closes a gap the first left); MOCK_RUNS=1 sends one.
const RUN2_AT = Number(process.env.MOCK_RUNS ?? 2) > 1 ? Math.floor((PHOTOS * 2) / 3) : Infinity;
const runOf = (k) => (k < RUN2_AT ? 'run-1' : 'run-2');
const BUILD = join(dirname(fileURLToPath(import.meta.url)), '..', 'build');
const API = '/api/v1';

// ---- synthetic scene -------------------------------------------------------------------------
function rng(seed) {
  let s = seed >>> 0;
  return () => ((s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 2 ** 32);
}
const rand = rng(7);

function sceneCloud() {
  const pts = [];
  const add = (x, y, z, rgb) => pts.push({ x, y, z, rgb });
  for (let i = 0; i < 9000; i++) {
    const x = (rand() - 0.5) * 4, y = (rand() - 0.5) * 4;
    const t = ((x + y) / 8 + 0.5) * 40;
    add(x, y, 0, [120 + t, 112 + t, 100 + t / 2]);
  }
  for (let i = 0; i < 4000; i++) {
    const a = rand() * 4 - 2, z = rand() * 1.6;
    add(a, -2, z, [170, 150 - z * 30, 120]);
    add(-2, a, z, [110, 140, 170 - z * 20]);
  }
  for (let i = 0; i < 6000; i++) {
    const u = rand() * 0.8 - 0.4, v = rand() * 0.8 - 0.4, w = rand() * 0.8, f = Math.floor(rand() * 5);
    const p = [[u, v, 0.8], [0.4, u, w], [-0.4, u, w], [u, 0.4, w], [u, -0.4, w]][f];
    add(p[0], p[1], p[2], [230 - f * 15, 150 + f * 10, 90 + f * 20]);
  }
  return pts;
}
const CLOUD = sceneCloud();
const TARGET = [0, 0, 0.5];

function camPose(i, n) {
  const a = (i / n) * Math.PI * 2;
  const r = 2.9 - 0.15 * Math.sin(a * 3);
  const pos = [Math.cos(a) * r, Math.sin(a) * r, 1.3 + 0.35 * Math.sin(a * 2)];
  const sub = (p, q) => [p[0] - q[0], p[1] - q[1], p[2] - q[2]];
  const norm = (v) => { const l = Math.hypot(...v); return v.map((c) => c / l); };
  const cross = (p, q) => [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]];
  const z = norm(sub(TARGET, pos));
  const x = norm(cross(z, [0, 0, 1])); // right
  const y = cross(z, x); // down, OpenCV axes
  const m = [[x[0], y[0], z[0]], [x[1], y[1], z[1]], [x[2], y[2], z[2]]]; // columns are camera axes in world
  const tr = m[0][0] + m[1][1] + m[2][2];
  let q;
  if (tr > 0) {
    const s = Math.sqrt(tr + 1) * 2;
    q = [(m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s, s / 4];
  } else if (m[0][0] > m[1][1] && m[0][0] > m[2][2]) {
    const s = Math.sqrt(1 + m[0][0] - m[1][1] - m[2][2]) * 2;
    q = [s / 4, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s, (m[2][1] - m[1][2]) / s];
  } else if (m[1][1] > m[2][2]) {
    const s = Math.sqrt(1 + m[1][1] - m[0][0] - m[2][2]) * 2;
    q = [(m[0][1] + m[1][0]) / s, s / 4, (m[1][2] + m[2][1]) / s, (m[0][2] - m[2][0]) / s];
  } else {
    const s = Math.sqrt(1 + m[2][2] - m[0][0] - m[1][1]) * 2;
    q = [(m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, s / 4, (m[1][0] - m[0][1]) / s];
  }
  return { position: { x: pos[0], y: pos[1], z: pos[2] }, orientation: { x: q[0], y: q[1], z: q[2], w: q[3] }, direction: 'camera_to_world' };
}

// Points are assigned to the camera whose azimuth is nearest, so each photo adds its own share.
function pointsFor(i, n) {
  const xyz = [], rgb = [];
  for (const p of CLOUD) {
    let az = Math.atan2(p.y, p.x);
    if (az < 0) az += Math.PI * 2;
    if (Math.round((az / (Math.PI * 2)) * n) % n === i && rand() < 0.5) {
      xyz.push(+p.x.toFixed(4), +p.y.toFixed(4), +p.z.toFixed(4));
      rgb.push(...p.rgb.map((c) => Math.max(0, Math.min(255, Math.round(c + (rand() - 0.5) * 20)))));
    }
  }
  return { xyz, rgb };
}

const HELD = new Map([[7, 'too_few_matches'], [19, 'separate_component']]);

function gapsAt(k) {
  const g = [];
  const base = (id, kind, level, region, text, seen, photos, found) => ({
    id, kind, scope: 'region', found_in_run: found, status: { state: 'open' }, severity: { level },
    region: { shape: 'sphere', centre: region, radius: 0.35, units: 'm' },
    evidence: { points: 1200, photos, ring: { bins: 12, bin_deg: 30, seen } }, text
  });
  if (k >= 12) {
    const closed = k >= RUN2_AT + 4;
    const gap = base('gap-0001', 'few_photos', 'minor', [-1.1, -1.4, 0.4], {
      title: 'The corner behind the box has two photographs',
      instruction: 'Stand near photo 000005 and take three more photographs of the corner.',
      why: 'Points seen by two photographs are weakly constrained.'
    }, closed ? [2, 3, 1, 1, 0, 0, 0, 0, 0, 1, 2, 1] : [2, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1], ['000004.jpg', '000005.jpg'], 'run-1');
    if (closed) gap.status = { state: 'closed', closed_by_run: 'run-2' };
    g.push(gap);
  }
  if (k >= 20)
    g.push(base('gap-0002', 'thin_angle', 'major', [0.9, 0.6, 0.5], {
      title: 'The box top is seen from a narrow arc',
      instruction: 'Orbit about 40 degrees to the left of photo 000020 and shoot the box top.',
      why: 'Rays from the existing photographs are nearly parallel, so depth is uncertain.'
    }, [0, 0, 0, 0, 3, 4, 3, 1, 0, 0, 0, 0], ['000020.jpg', '000021.jpg', '000022.jpg'], 'run-1'));
  if (k >= 8)
    g.push({
      id: 'gap-0003', kind: 'photo_not_joined', scope: 'photo', found_in_run: 'run-1', status: { state: 'open' },
      severity: { level: 'major' },
      text: { title: 'Photo 000008 did not join the model', instruction: 'Retake it with more overlap with its neighbours.', why: 'Too few matches with registered photographs.' }
    });
  return g;
}

// ---- projects and the replay -------------------------------------------------------------------
const projects = new Map();
function mkProject(id, name) {
  const p = {
    id, name, created_at: new Date().toISOString(), cameras: [], points: { xyz: [], rgb: [] },
    received: 0, held: [], gaps: [], ended: false, started: false, clients: new Set(), jobs: new Map(), shares: new Map(), sheet: null
  };
  projects.set(id, p);
  return p;
}
// The mock serves no thumbnails, so no card asks for one.
const summary = (p) => ({ id: p.id, name: p.name, created_at: p.created_at, photo_count: p.received, latest_photo: null });
mkProject('demo-room', 'Demo room');

function emit(p, type, data) {
  const frame = `event: ${type}\ndata: ${JSON.stringify(data)}\n\n`;
  for (const res of p.clients) res.write(frame);
}

function snapshot(p) {
  return {
    scale_state: 'metric-from-priors',
    frame: { name: 'arkit', up: '+z' },
    cameras: p.cameras,
    points: { count: p.points.xyz.length / 3, xyz: p.points.xyz, rgb: p.points.rgb }
  };
}

function startScan(p) {
  if (p.started) return;
  p.started = true;
  let i = 0;
  const step = () => {
    if (i >= PHOTOS) {
      p.ended = true;
      p.sheet = {
        datasheet: 1, kind: 'preview',
        scale: { state: 'metric-from-priors', method: 'device_poses', statement: 'True size, from the phone\'s ARKit poses; the scale is not checked against a reference.' },
        frame: { name: 'arkit', axes: { up: '+z', handedness: 'right', units: 'm' } },
        registration: { photos: p.received, registered: p.cameras.length, components: 1, not_joined: { too_few_matches: 1, separate_component: 1 } },
        limits: ['The corner behind the box was seen by two photographs.']
      };
      emit(p, 'run_ended', { run_id: 'run-2' });
      return;
    }
    if (i === RUN2_AT) emit(p, 'run_ended', { run_id: 'run-1' });
    const k = i++;
    const id = `${String(k + 1).padStart(6, '0')}.jpg`;
    p.received += 1;
    emit(p, 'photo_received', { photo_id: id });
    setTimeout(() => {
      if (HELD.has(k)) {
        const h = { photo_id: id, reason: HELD.get(k) };
        p.held.push(h);
        emit(p, 'photo_held', h);
      } else {
        const cam = {
          photo_id: id, run_id: runOf(k), registered: true, ...camPose(k, PHOTOS),
          intrinsics: { fx: 500, fy: 500, cx: 320, cy: 240, width: 640, height: 480 }
        };
        const np = pointsFor(k, PHOTOS);
        p.cameras.push(cam);
        p.points.xyz.push(...np.xyz);
        p.points.rgb.push(...np.rgb);
        emit(p, 'photo_registered', { camera: cam, new_points: np, latency_ms: Math.round(180 + rand() * 220) });
      }
      p.gaps = gapsAt(k + 1);
      emit(p, 'gaps_updated', { count: p.gaps.length, gaps: p.gaps, photo_id: id, latency_ms: Math.round(260 + rand() * 300) });
    }, INTERVAL / 3);
    setTimeout(step, INTERVAL);
  };
  step();
}

// ---- a small GLB: a floor slab and a box, written by hand -----------------------------------------
function glb() {
  const pos = [], nor = [], idx = [];
  const box = (cx, cy, cz, sx, sy, sz) => {
    const faces = [[[1, 0, 0], [0, 1, 0], [0, 0, 1]], [[-1, 0, 0], [0, 0, 1], [0, 1, 0]], [[0, 1, 0], [0, 0, 1], [1, 0, 0]],
      [[0, -1, 0], [1, 0, 0], [0, 0, 1]], [[0, 0, 1], [1, 0, 0], [0, 1, 0]], [[0, 0, -1], [0, 1, 0], [1, 0, 0]]];
    for (const [n, u, v] of faces) {
      const b = pos.length / 3;
      for (const [a, c] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
        pos.push(cx + (n[0] + u[0] * a + v[0] * c) * sx / 2, cy + (n[1] + u[1] * a + v[1] * c) * sy / 2, cz + (n[2] + u[2] * a + v[2] * c) * sz / 2);
        nor.push(...n);
      }
      idx.push(b, b + 1, b + 2, b, b + 2, b + 3);
    }
  };
  box(0, 0, -0.01, 4, 4, 0.02);
  box(0, 0, 0.4, 0.8, 0.8, 0.8);
  const P = Buffer.from(new Float32Array(pos).buffer);
  const N = Buffer.from(new Float32Array(nor).buffer);
  const I = Buffer.from(new Uint16Array(idx).buffer);
  const pad = (b, n) => Buffer.concat([b, Buffer.alloc((4 - (b.length % 4)) % 4, n)]);
  const bin = Buffer.concat([pad(P, 0), pad(N, 0), pad(I, 0)]);
  const mn = [0, 1, 2].map((a) => Math.min(...pos.filter((_, i) => i % 3 === a)));
  const mx = [0, 1, 2].map((a) => Math.max(...pos.filter((_, i) => i % 3 === a)));
  const json = {
    asset: { version: '2.0', generator: 'recce studio mock' },
    scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0 }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0, NORMAL: 1 }, indices: 2, material: 0 }] }],
    materials: [{ pbrMetallicRoughness: { baseColorFactor: [0.85, 0.62, 0.38, 1], metallicFactor: 0, roughnessFactor: 0.9 }, doubleSided: true }],
    buffers: [{ byteLength: bin.length }],
    bufferViews: [
      { buffer: 0, byteOffset: 0, byteLength: P.length, target: 34962 },
      { buffer: 0, byteOffset: pad(P, 0).length, byteLength: N.length, target: 34962 },
      { buffer: 0, byteOffset: pad(P, 0).length + pad(N, 0).length, byteLength: I.length, target: 34963 }
    ],
    accessors: [
      { bufferView: 0, componentType: 5126, count: pos.length / 3, type: 'VEC3', min: mn, max: mx },
      { bufferView: 1, componentType: 5126, count: nor.length / 3, type: 'VEC3' },
      { bufferView: 2, componentType: 5123, count: idx.length, type: 'SCALAR' }
    ]
  };
  const j = pad(Buffer.from(JSON.stringify(json)), 0x20);
  const head = Buffer.alloc(12);
  head.write('glTF', 0); head.writeUInt32LE(2, 4); head.writeUInt32LE(12 + 8 + j.length + 8 + bin.length, 8);
  const ch = (len, type) => { const b = Buffer.alloc(8); b.writeUInt32LE(len, 0); b.write(type, 4, 'latin1'); return b; };
  return Buffer.concat([head, ch(j.length, 'JSON'), j, ch(bin.length, 'BIN\0'), bin]);
}

// ---- paired phones (times are epoch seconds) -----------------------------------------------------
const NOW_S = Date.now() / 1000;
const pairings = new Map([
  { id: '3f9c1a2b7d40', client_name: 'iPhone', paired_at: NOW_S - 3 * 86400, last_used_at: NOW_S - 120 },
  { id: 'b7e05c9d1a66', client_name: 'Old iPhone', paired_at: null, last_used_at: null }
].map((p) => [p.id, p]));

// ---- http ----------------------------------------------------------------------------------------
const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png' };

const cors = { 'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': 'Authorization, Content-Type', 'Access-Control-Allow-Methods': 'GET, POST, DELETE, OPTIONS' };
const json = (res, code, body) => { res.writeHead(code, { 'Content-Type': 'application/json', ...cors }); res.end(JSON.stringify(body)); };
const readBody = (req) => new Promise((ok) => { let s = ''; req.on('data', (c) => (s += c)); req.on('end', () => { try { ok(s ? JSON.parse(s) : {}); } catch { ok({}); } }); });

async function api(req, res, path) {
  if (path === '/health') return json(res, 200, { ok: true, version: 'mock' });
  if (!/^Bearer \S+/.test(req.headers.authorization ?? '')) return json(res, 401, { detail: 'missing bearer token' });

  if (path === '/pairing/start' && req.method === 'POST') {
    const code = String(100000 + Math.floor(Math.random() * 900000));
    return json(res, 200, { code, expires_in_s: 300, addresses: [`http://127.0.0.1:${PORT}`, 'http://192.168.1.20:8765'], fingerprint: null, scheme: 'http' });
  }
  if (path === '/pairing/addresses' && req.method === 'GET') {
    const home = { host: '192.168.1.20', url: 'http://192.168.1.20:8765', kind: 'home network', works: true, reason: 'An address on the home network, for a phone on the same Wi-Fi.' };
    return json(res, 200, { addresses: [home], recommended: { ...home, why: 'Works when the phone is on the same Wi-Fi.' }, blockers: [], warnings: [] });
  }
  if (path === '/pairings' && req.method === 'GET') return json(res, 200, { pairings: [...pairings.values()] });
  const pm = path.match(/^\/pairings\/([^/]+)$/);
  if (pm && req.method === 'DELETE') {
    if (!pairings.delete(pm[1])) return json(res, 404, { detail: 'no such paired phone' });
    return json(res, 200, { removed: pm[1] });
  }
  if (path === '/projects' && req.method === 'GET')
    return json(res, 200, [...projects.values()].map(summary));
  if (path === '/projects' && req.method === 'POST') {
    const { name } = await readBody(req);
    if (!name) return json(res, 422, { detail: 'name required' });
    const id = `${name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'project'}-${randomBytes(2).toString('hex')}`;
    mkProject(id, name);
    return json(res, 200, { id });
  }

  const d = path.match(/^\/projects\/([^/]+)$/);
  if (d) {
    const p = projects.get(d[1]);
    if (!p) return json(res, 404, { detail: 'not found' });
    const runs = [...new Set(p.cameras.map((c) => c.run_id))].map((r) => ({
      run_id: r, kind: 'capture_set', device: 'iPhone (mock)', started_at: p.created_at, ended_at: null,
      photos: p.cameras.filter((c) => c.run_id === r).length
    }));
    return json(res, 200, { ...summary(p), runs, history: [{ at: p.created_at, who: null, what: 'created the project' }] });
  }

  const m = path.match(/^\/projects\/([^/]+)\/(.*)$/);
  const p = m && projects.get(m[1]);
  if (!p) return json(res, 404, { detail: 'not found' });
  const rest = m[2];

  if (rest === 'events') {
    res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', Connection: 'keep-alive', ...cors });
    res.write(': connected\n\n');
    p.clients.add(res);
    req.on('close', () => p.clients.delete(res));
    startScan(p);
    return;
  }
  if (rest === 'preview') { startScan(p); return json(res, 200, snapshot(p)); }
  if (rest === 'gaps') return json(res, 200, { gap_list: 1, gaps: p.gaps });
  if (rest === 'datasheet') return p.sheet ? json(res, 200, p.sheet) : json(res, 404, { detail: 'no reconstruction yet' });
  if (rest === 'full-pass' && req.method === 'POST') {
    const b = await readBody(req);
    if (!b.server || !b.server_token) return json(res, 422, { detail: 'server and server_token required' });
    const id = `job-${randomBytes(3).toString('hex')}`;
    const job = { job_id: id, kind: 'full_pass', created_at: new Date().toISOString(), server: b.server, error: null, state: 'queued', progress: 0, result: null, stages: [] };
    p.jobs.set(id, job);
    const tick = setInterval(() => {
      job.state = 'running';
      job.progress = Math.min(1, job.progress + 0.1);
      const mesh = job.progress >= 0.7 ? 'done' : job.progress > 0.1 ? 'running' : 'queued';
      job.stages = [{ stage: 'mesh/tsdf', state: mesh, attempts: 1 }, { stage: 'datasheet/full', state: job.progress >= 1 ? 'done' : mesh === 'done' ? 'running' : 'waiting', attempts: mesh === 'done' ? 1 : 0 }];
      if (job.progress >= 1) {
        clearInterval(tick);
        job.state = 'done';
        job.result = { mesh: 'products/mesh.glb' };
        p.sheet = {
          ...p.sheet, kind: 'full',
          products: [{ kind: 'mesh', file: 'products/mesh.glb', path: 'products/mesh.glb' }],
          coverage: { surface_share: { seen_well: 0.81, seen_weakly: 0.13, not_seen: 0.06 }, rule: 'support-1' }
        };
      }
      emit(p, 'job_status', { job_id: id, state: job.state, progress: +job.progress.toFixed(2), stages: job.stages });
    }, 800);
    return json(res, 200, { job_id: id });
  }
  if (rest === 'jobs') return json(res, 200, [...p.jobs.values()].reverse());
  const jm = rest.match(/^jobs\/([^/]+)$/);
  if (jm) return p.jobs.has(jm[1]) ? json(res, 200, p.jobs.get(jm[1])) : json(res, 404, { detail: 'no such job' });
  if (rest === 'shares' && req.method === 'GET') {
    const now = Date.now();
    return json(res, 200, [...p.shares.values()].reverse().map((s) => ({ ...s, expired: !!s.expires_at && Date.parse(s.expires_at) <= now })));
  }
  if (rest === 'shares' && req.method === 'POST') {
    if (p.sheet?.kind !== 'full') return json(res, 409, { detail: 'no full pass to share yet' });
    const b = await readBody(req);
    const kind = b.kind === 'protected' ? 'protected' : 'anonymous';
    if (kind === 'protected' && !(typeof b.password === 'string' && b.password.length >= 8)) return json(res, 422, { detail: 'a protected share needs a password of 8 to 256 characters' });
    const share_id = randomBytes(16).toString('hex');
    const expires_at = b.expires_in_s ? new Date(Date.now() + b.expires_in_s * 1000).toISOString() : null;
    const share = { share_id, url: `http://127.0.0.1:${PORT}/s/${share_id}/`, kind, created_at: new Date().toISOString(), reconstruction: 'rec-mock', revoked_at: null, expires_at, views: 0 };
    p.shares.set(share_id, share);
    return json(res, 200, { url: share.url, share_id });
  }
  const sm = rest.match(/^shares\/([^/]+)$/);
  if (sm && req.method === 'DELETE') {
    const share = p.shares.get(sm[1]);
    if (!share) return json(res, 404, { detail: 'no such share' });
    share.revoked_at ??= new Date().toISOString();
    return json(res, 200, { ok: true, revoked_at: share.revoked_at });
  }
  // The mock reads no disk: an import is refused in words, as the engine refuses a missing folder.
  if (rest === 'import' && req.method === 'POST') return json(res, 422, { detail: 'the mock cannot read folders; run the Studio engine to import' });
  if (rest.startsWith('files/')) {
    if (decodeURIComponent(rest.slice(6)) !== 'products/mesh.glb' || p.sheet?.kind !== 'full') return json(res, 404, { detail: 'no such file' });
    res.writeHead(200, { 'Content-Type': 'model/gltf-binary', ...cors });
    return res.end(glb());
  }
  return json(res, 404, { detail: 'not found' });
}

async function serveStatic(req, res, path) {
  if (!existsSync(BUILD)) { res.writeHead(404); return res.end('Build the app first: npm run build (or use npm run dev)'); }
  let file = normalize(join(BUILD, path));
  if (!file.startsWith(BUILD) || !existsSync(file) || statSync(file).isDirectory()) file = join(BUILD, 'index.html');
  try {
    const body = await readFile(file);
    res.writeHead(200, { 'Content-Type': MIME[extname(file)] ?? 'application/octet-stream' });
    res.end(body);
  } catch {
    res.writeHead(404); res.end();
  }
}

http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://x');
  if (req.method === 'OPTIONS') { res.writeHead(204, cors); return res.end(); }
  try {
    if (url.pathname.startsWith(API + '/')) return await api(req, res, url.pathname.slice(API.length));
    return await serveStatic(req, res, url.pathname);
  } catch (e) {
    console.error(e);
    if (!res.headersSent) json(res, 500, { detail: String(e) });
  }
}).listen(PORT, '127.0.0.1', () => console.log(`Studio mock on http://127.0.0.1:${PORT} (API ${API}; any non-empty bearer token is accepted)`));
