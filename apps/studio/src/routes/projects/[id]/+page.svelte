<script lang="ts">
  import { page } from '$app/state';
  import { onMount } from 'svelte';
  import { api, subscribe, type Camera, type Gap, type Job, type Snapshot, type StudioEvent } from '#lib/api.ts';
  import { StudioScene, RUN_COLOURS, UNCONFIRMED, GAP_KINDS, camKey, gapColour } from '#lib/scene.ts';
  import Ring from '#lib/Ring.svelte';

  const id = page.params.id as string;

  let host: HTMLElement;
  let scene: StudioScene | undefined;

  let connected = $state(false);
  let error = $state('');
  let scaleState = $state('unknown');
  let frame = $state('');
  let pointCount = $state(0);
  let received = $state(0);
  // Every camera the engine has told us about, by run and photo.
  let cams = $state<Record<string, Camera>>({});
  let held = $state<{ photo_id: string; run_id?: string; reason: string }[]>([]);
  const heldKey = (h: { photo_id: string; run_id?: string }) => `${h.run_id ?? ''}/${h.photo_id}`;
  let gaps = $state<Gap[]>([]);
  let leftOut = $state<Record<string, number>>({});
  let selectedGap = $state<string | null>(null);
  let picked = $state<string | null>(null);
  let datasheet = $state<Record<string, unknown> | null>(null);
  let runEnded = $state(0);
  let runs = $state<string[]>([]);
  let mockMode = $state(false);
  let latPlaced = $state<number[]>([]);
  let latGaps = $state<number[]>([]);
  let surface = $state<{ version: number; views: number; triangles?: number } | null>(null);
  let showPoints = $state(false);
  let engineLatency = $state<Snapshot['latency'] | null>(null);
  // The legend starts closed on a phone, where it would cover the scene.
  const legendOpen = typeof window !== 'undefined' && window.matchMedia('(min-width: 901px)').matches;
  type EngineStat = { n: number; median_s: number; p95_s: number; max_s: number } | null | undefined;
  const fromEngine = (s: EngineStat) =>
    s ? { n: s.n, median: s.median_s * 1000, p95: s.p95_s * 1000, max: s.max_s * 1000 } : null;

  let showFull = $state(false);
  let server = $state(localStorage.getItem('recce.studio.server') ?? '');
  let serverToken = $state('');
  let job = $state<{ id: string; state: Job['state']; progress: number } | null>(null);
  let meshNote = $state('');
  let shareUrl = $state('');
  let copied = $state(false);

  const refitAt = new Set([2, 4, 8, 16, 32, 64]);

  // Runs are numbered in order of first appearance; the number picks the colour.
  function runIndex(runId: string) {
    let i = runs.indexOf(runId);
    if (i < 0) {
      runs = [...runs, runId];
      i = runs.length - 1;
    }
    return i;
  }

  const camList = $derived(Object.values(cams));
  const placed = $derived(camList.filter((c) => c.position).length);
  const byDevice = $derived(camList.filter((c) => c.placed_by === 'device').length);
  const confirmedCams = $derived(camList.filter((c) => c.confirmed ?? c.registered));
  const agreement = $derived.by(() => {
    const v = confirmedCams.map((c) => c.agreement_m).filter((x): x is number => typeof x === 'number').sort((a, b) => a - b);
    return v.length ? v[Math.floor(v.length / 2)] : null;
  });
  const perRun = $derived(
    runs.map((r) => ({
      id: r,
      placed: camList.filter((c) => c.run_id === r && c.position).length,
      confirmed: camList.filter((c) => c.run_id === r && (c.confirmed ?? c.registered)).length
    }))
  );
  const pickedCam = $derived(picked ? cams[picked] : null);
  // Held matters only for a photograph nothing placed: with device poses every one stands.
  const unplacedHeld = $derived(held.filter((h) => !cams[heldKey(h)]?.position));

  function putCam(cam: Camera, latest: boolean) {
    const key = camKey(cam);
    cams[key] = cam;
    scene?.addCamera(cam, runIndex(cam.run_id), latest);
    if (latest && refitAt.has(placed)) scene?.fit(true);
  }

  let surfaceBusy = false;
  let surfaceWanted: string | null = null;
  async function loadSurface(file: string) {
    surfaceWanted = file;
    if (surfaceBusy) return;
    surfaceBusy = true;
    try {
      while (surfaceWanted) {
        const f = surfaceWanted;
        surfaceWanted = null;
        await scene!.setSurfaceGlb(await api.file(id, f));
        scene!.showPoints = showPoints;
      }
    } catch (err) {
      error = `Surface not loaded: ${(err as Error).message}`;
    } finally {
      surfaceBusy = false;
    }
  }

  function apply(e: StudioEvent) {
    if (!scene) return;
    switch (e.type) {
      case 'photo_received':
        received += 1;
        break;
      case 'photo_placed':
        putCam(e.data.camera, true);
        if (typeof e.data.latency_ms === 'number') latPlaced = [...latPlaced, e.data.latency_ms];
        break;
      case 'photo_confirmed':
        putCam(e.data.camera, false);
        break;
      case 'points_added':
        scene.appendPoints(e.data.xyz, e.data.rgb);
        pointCount = scene.pointCount;
        break;
      case 'points_reset':
        scene.replacePoints(e.data.points.xyz, e.data.points.rgb);
        pointCount = scene.pointCount;
        for (const c of e.data.cameras) if (c.position) putCam(c, false);
        break;
      case 'surface_updated':
        surface = { version: e.data.version, views: e.data.views, triangles: e.data.triangles };
        scene.setFloor(e.data.floor_z);
        void loadSurface(e.data.file);
        break;
      case 'photo_registered': {
        // Photographs without device poses: the images place them (and a reset moves them all).
        if (e.data.reset || !e.data.camera) {
          void loadSnapshot();
          break;
        }
        if (!cams[camKey(e.data.camera)]) {
          putCam(e.data.camera, true);
          scene.appendPoints(e.data.new_points.xyz, e.data.new_points.rgb);
          pointCount = scene.pointCount;
        }
        const cam = e.data.camera;
        held = held.filter((h) => heldKey(h) !== heldKey(cam));
        break;
      }
      case 'photo_held':
        if (!held.some((h) => heldKey(h) === heldKey(e.data))) held = [...held, e.data];
        break;
      case 'gaps_updated':
        gaps = e.data.gaps;
        leftOut = e.data.left_out ?? {};
        scene.setGaps(gaps, selectedGap);
        if (typeof e.data.latency_ms === 'number') latGaps = [...latGaps, e.data.latency_ms];
        break;
      case 'run_ended':
        runEnded += 1;
        void loadDatasheet();
        break;
      case 'job_status':
        if (job && e.data.job_id === job.id) onJob(e.data.state, e.data.progress);
        break;
    }
  }

  async function loadSnapshot() {
    const snap: Snapshot = await api.preview(id);
    scaleState = snap.scale_state;
    engineLatency = snap.latency ?? null;
    frame = snap.frame.up ? `${snap.frame.name}, ${snap.frame.up} up` : snap.frame.name;
    runs = [];
    const next: Record<string, Camera> = {};
    for (const c of snap.cameras) next[camKey(c)] = c;
    cams = next;
    scene!.setSnapshot(snap, runIndex);
    // Every photograph the engine holds is in the snapshot, placed or not.
    received = Math.max(received, snap.cameras.length);
    pointCount = scene!.pointCount;
    if (snap.surface) {
      surface = { version: snap.surface.version, views: snap.surface.views };
      await loadSurface(snap.surface.file);
    }
  }

  async function loadDatasheet() {
    try {
      datasheet = await api.datasheet(id);
    } catch {
      datasheet = null;
    }
  }

  onMount(() => {
    scene = new StudioScene(host);
    scene.thumbLoader = (cam) => api.thumb(id, cam.run_id, cam.photo_id);
    scene.onPick = (key) => {
      picked = key;
      scene?.pick(key);
    };
    // For automated screenshots (scripts/ and the e2e checks): views and picks by key.
    (window as unknown as { recceScene?: StudioScene }).recceScene = scene;
    // Subscribe before the snapshot so no event falls between them; apply() skips what the snapshot holds.
    const buffer: StudioEvent[] = [];
    let ready = false;
    const stop = subscribe(
      id,
      (e) => (ready ? apply(e) : buffer.push(e)),
      (c) => (connected = c)
    );
    (async () => {
      try {
        api.health().then((h) => (mockMode = h.version.includes('mock'))).catch(() => {});
        await loadSnapshot();
        const doc = await api.gaps(id).catch(() => ({ gaps: [], left_out: {} }));
        gaps = doc.gaps;
        leftOut = doc.left_out ?? {};
        scene!.setGaps(gaps, null);
        await loadDatasheet();
        // A full pass done before this page opened: show its mesh, as a finished job would.
        const mesh = (datasheet?.products as { kind: string; path?: string }[] | undefined)?.find((p) => p.kind === 'mesh');
        if (datasheet?.kind === 'full' && mesh?.path) {
          await scene!.setMeshGlb(await api.file(id, mesh.path));
          meshLoaded = true;
          fullMesh = true;
          meshNote = 'Showing the full pass mesh.';
        }
      } catch (e) {
        error = (e as Error).message;
      }
      ready = true;
      buffer.forEach(apply);
    })();
    return () => {
      stop();
      clearInterval(poll);
      scene?.dispose();
    };
  });

  $effect(() => {
    scene?.setGaps(gaps, selectedGap);
  });
  $effect(() => {
    if (scene) scene.showPoints = showPoints || !surface;
  });

  let poll: ReturnType<typeof setInterval> | undefined;

  async function startFull(e: Event) {
    e.preventDefault();
    error = '';
    try {
      localStorage.setItem('recce.studio.server', server);
      const { job_id } = await api.fullPass(id, server.trim(), serverToken.trim());
      serverToken = '';
      showFull = false;
      job = { id: job_id, state: 'queued', progress: 0 };
      meshNote = '';
      clearInterval(poll);
      poll = setInterval(async () => {
        if (!job) return;
        try {
          const j = await api.job(id, job.id);
          onJob(j.state, j.progress, j);
        } catch {
          /* the next tick retries; job_status events also arrive */
        }
      }, 2000);
    } catch (err) {
      error = (err as Error).message;
    }
  }

  let meshLoaded = false;
  let fullMesh = $state(false);
  async function onJob(state: Job['state'], progress: number, full?: Job) {
    if (!job) return;
    job = { ...job, state, progress };
    if (state === 'failed') clearInterval(poll);
    if (state !== 'done' || meshLoaded) return;
    meshLoaded = true;
    clearInterval(poll);
    await loadDatasheet();
    const result = full?.result ?? (await api.job(id, job.id).catch(() => null))?.result ?? {};
    const products = (datasheet?.products as { kind: string; file: string }[] | undefined) ?? [];
    const products2 = products as { kind: string; file: string; path?: string }[];
    const path =
      (typeof result?.mesh === 'string' && result.mesh) ||
      products2.find((p) => p.kind === 'mesh')?.path ||
      'products/mesh.glb';
    try {
      await scene!.setMeshGlb(await api.file(id, path));
      meshNote = `Mesh loaded from ${path}`;
      fullMesh = true;
    } catch (err) {
      meshNote = `Mesh not loaded: ${(err as Error).message}`;
      meshLoaded = false;
    }
  }

  async function share() {
    error = '';
    try {
      shareUrl = (await api.share(id)).url;
    } catch (err) {
      error = (err as Error).message;
    }
  }
  async function copy() {
    await navigator.clipboard.writeText(shareUrl);
    copied = true;
    setTimeout(() => (copied = false), 1500);
  }

  function pick(g: Gap) {
    selectedGap = selectedGap === g.id ? null : g.id;
  }

  function flat(o: unknown, prefix = ''): [string, string][] {
    if (o === null || typeof o !== 'object' || Array.isArray(o)) {
      return prefix ? [[prefix, Array.isArray(o) ? o.map((x) => (typeof x === 'object' ? JSON.stringify(x) : String(x))).join('; ') : String(o)]] : [];
    }
    return Object.entries(o as Record<string, unknown>).flatMap(([k, v]) => flat(v, prefix ? `${prefix}.${k}` : k));
  }
  function stat(v: number[]) {
    if (!v.length) return null;
    const a = [...v].sort((x, y) => x - y);
    const q = (p: number) => a[Math.min(a.length - 1, Math.floor(p * a.length))];
    return { n: a.length, median: q(0.5), p95: q(0.95), max: a[a.length - 1] };
  }
  // Live samples while the page watches a capture; otherwise the engine's own record.
  const sPlaced = $derived(stat(latPlaced) ?? fromEngine(engineLatency?.received_to_placed));
  const sGaps = $derived(stat(latGaps) ?? fromEngine(engineLatency?.received_to_gaps_updated));
  const ms = (x: number) => String(Math.round(x));
  const runOf = (g: Gap) => g.found_in_run ?? g.run_id;
  const openGaps = $derived(gaps.filter((g) => g.status?.state !== 'closed'));
  const gapKinds = $derived([...new Set(openGaps.map((g) => g.kind))]);
  const leftOutTotal = $derived(Object.values(leftOut).reduce((a, b) => a + b, 0));
  const closedGaps = $derived(gaps.filter((g) => g.status?.state === 'closed'));
  const sheetRows = $derived(datasheet ? flat(datasheet).filter(([k]) => k !== 'datasheet') : []);
  const scaleStatement = $derived((datasheet?.scale as { statement?: string } | undefined)?.statement);
</script>

<div class="studio">
  <aside class="left">
    <h2>Photographs</h2>
    <dl class="counts">
      <dt>Received</dt><dd class="mono">{received}</dd>
      <dt>Placed by the phone</dt><dd class="mono">{byDevice}</dd>
      <dt>Confirmed by the images</dt><dd class="mono">{confirmedCams.length}</dd>
      <dt>Agreement, median</dt><dd class="mono">{agreement === null ? 'none yet' : `${(agreement * 100).toFixed(1)} cm`}</dd>
      <dt>Surface</dt><dd class="mono">{surface ? `${surface.views} photos fused` : 'none yet'}</dd>
      <dt>Matched points</dt><dd class="mono">{pointCount.toLocaleString()}</dd>
    </dl>
    <h3>Runs</h3>
    {#if perRun.length}
      <ul class="runs">
        {#each perRun as r, i (r.id)}
          <li><i style:background={RUN_COLOURS[i % RUN_COLOURS.length]}></i><span class="mono">{r.id}</span><span class="dim">{r.placed} placed, {r.confirmed} confirmed</span></li>
        {/each}
      </ul>
    {:else}
      <p class="faint">No run yet.</p>
    {/if}
    <h3>Latency per photograph, ms</h3>
    <table class="lat">
      <thead><tr><th></th><th>median</th><th>p95</th><th>max</th></tr></thead>
      <tbody>
        <tr><th>Received to placed</th>{#if sPlaced}<td class="mono">{ms(sPlaced.median)}</td><td class="mono">{ms(sPlaced.p95)}</td><td class="mono">{ms(sPlaced.max)}</td>{:else}<td colspan="3" class="faint">no data</td>{/if}</tr>
        <tr><th>Received to gaps updated</th>{#if sGaps}<td class="mono">{ms(sGaps.median)}</td><td class="mono">{ms(sGaps.p95)}</td><td class="mono">{ms(sGaps.max)}</td>{:else}<td colspan="3" class="faint">no data</td>{/if}</tr>
      </tbody>
    </table>
    {#if mockMode}<p class="faint note">Mock mode: vga frames understate HEIC cost. Numbers here are not the engine's.</p>{/if}
    <h3>Photographs with no place</h3>
    {#if unplacedHeld.length}
      <ul class="held">
        {#each unplacedHeld as h (heldKey(h))}
          <li><span class="mono">{h.run_id ? `${h.run_id} · ` : ''}{h.photo_id}</span><span class="dim">{h.reason.replaceAll('_', ' ')}</span></li>
        {/each}
      </ul>
    {:else}
      <p class="faint">Every photograph has a place.</p>
    {/if}
  </aside>

  <div class="stage">
  <section class="view" bind:this={host} aria-label="3D scene"></section>
  <div class="overlay-top">
  <div class="chips">
    <span class={['chip', connected ? 'ok' : 'warn']}>{connected ? 'Live' : 'Reconnecting'}</span>
    <span class="chip">Scale: <b class="mono">{scaleState}</b></span>
    <span class="chip">Frame: <b class="mono">{frame || 'unknown'}</b></span>
    {#if runEnded}<span class="chip ok">{runEnded} {runEnded === 1 ? 'run' : 'runs'} ended</span>{/if}
  </div>
  <p class="status" aria-live="polite">
    {placed} of {received} photographs placed{byDevice ? ' by the phone' : ''}, {confirmedCams.length} confirmed by the images{agreement !== null ? ` (${(agreement * 100).toFixed(1)} cm apart, median)` : ''}{surface ? `; surface from ${surface.views} depth maps` : ''}.
  </p>
  </div>
  {#if pickedCam}
    <div class="picked">
      <div class="row"><b class="mono">{pickedCam.run_id} · {pickedCam.photo_id}</b><button class="btn" onclick={() => scene?.onPick?.(null)}>Close</button></div>
      <span class="dim">{(pickedCam.confirmed ?? pickedCam.registered) ? `Confirmed by the images${typeof pickedCam.agreement_m === 'number' ? `, ${(pickedCam.agreement_m * 100).toFixed(1)} cm from the phone's position` : ''}.` : "Placed by the phone; the images did not join it."}</span>
      {#if typeof pickedCam.depth_m === 'number'}<span class="faint">Median distance to what it shows: {pickedCam.depth_m.toFixed(2)} m.</span>{/if}
    </div>
  {/if}
  <details class="legend" open={legendOpen}>
  <summary>Legend</summary>
  <ul aria-label="What the scene shows">
    {#if fullMesh}<li><i class="surf"></i>Full pass mesh</li>{:else if surface}<li><i class="surf"></i>Surface from the phone's depth</li>{/if}
    {#each runs as r, i (r)}<li><i class="mk" style:background={RUN_COLOURS[i % RUN_COLOURS.length]}></i>Photo confirmed by the images, {r}</li>{/each}
    <li><i class="mk hollow" style:border-color={UNCONFIRMED}></i>Photo placed by the phone only</li>
    <li><i class="cam"></i>Latest or picked photo, at the distance it saw</li>
    {#each gapKinds as k (k)}<li><i class="pin" style:background={gapColour(k)}></i>{GAP_KINDS[k]?.label ?? k.replaceAll('_', ' ')}</li>{/each}
    {#if surface}<li class="toggle"><label><input type="checkbox" bind:checked={showPoints} /> Matched points</label></li>{/if}
  </ul>
  </details>
  </div>

  <aside class="right">
    <div class="actions">
      <button class="btn primary" onclick={() => (showFull = !showFull)} disabled={job?.state === 'running' || job?.state === 'queued'}>Full pass</button>
      <button class="btn" onclick={share}>Share</button>
    </div>

    {#if showFull}
      <form class="box" onsubmit={startFull}>
        <label>Recce server URL<input class="field mono" required placeholder="http://host:port" bind:value={server} /></label>
        <label>Server token<input class="field mono" type="password" required bind:value={serverToken} /></label>
        <div class="row"><button class="btn primary" type="submit">Start full pass</button><button class="btn" type="button" onclick={() => (showFull = false)}>Cancel</button></div>
      </form>
    {/if}

    {#if job}
      <div class="box" aria-live="polite">
        <div class="row"><span>Full pass</span><span class={['chip', job.state === 'done' && 'ok', job.state === 'failed' && 'err']}>{job.state}</span></div>
        <progress max="1" value={job.progress}></progress>
        <div class="faint mono">{Math.round(job.progress * 100)}%</div>
        {#if meshNote}<div class="dim">{meshNote}</div>{/if}
      </div>
    {/if}

    {#if shareUrl}
      <div class="box">
        <div class="row"><span>Share link</span></div>
        <div class="row"><a class="mono url" href={shareUrl} target="_blank" rel="noreferrer">{shareUrl}</a><button class="btn" onclick={copy}>{copied ? 'Copied' : 'Copy'}</button></div>
      </div>
    {/if}

    {#if error}<p class="err">{error}</p>{/if}

    <h2>Gap list <span class="chip">{openGaps.length}</span></h2>
    {#if !openGaps.length}<p class="faint">No open gaps.</p>{/if}
    {#if leftOutTotal}<p class="faint">Showing the largest of each kind; {leftOutTotal} smaller {leftOutTotal === 1 ? 'area is' : 'areas are'} left out ({Object.entries(leftOut).map(([k, n]) => `${n} ${k.replaceAll('_', ' ')}`).join(', ')}).</p>{/if}
    {#each openGaps as g, gi (g.id)}
      <button class={['gap', selectedGap === g.id && 'on', g.status?.state === 'closed' && 'closed']} onclick={() => pick(g)}>
        {#if g.evidence?.ring}<Ring seen={g.evidence.ring.seen} />{/if}
        <span class="gtext">
          <span class="row">
            <b><span class="gnum" style:background={gapColour(g.kind)}>{gi + 1}</span> {g.text?.title ?? g.kind.replaceAll('_', ' ')}</b>
          </span>
          {#if g.text?.where}<span class="where">{g.text.where}</span>{/if}
          <span class="meta">
            {#if g.status?.state === 'closed'}<span class="chip ok">closed{g.status.closed_by_run ? ` by ${g.status.closed_by_run}` : ''}</span>{/if}
            {#if runOf(g)}<span class="mono faint">found in {runOf(g)}</span>{/if}
          </span>
          <span class="meta"><span class={['chip', (g.severity?.level === 'major' || g.severity?.level === 'critical') && 'warn']}>{g.severity?.level ?? 'info'}</span> <span class="mono faint">{g.kind}</span></span>
          {#if g.text?.instruction}<span class="dim">{g.text.instruction}</span>{/if}
          {#if g.text?.why}<span class="faint">{g.text.why}</span>{/if}
        </span>
      </button>
    {/each}

    {#if closedGaps.length}
      <h3>Closed</h3>
      <ul class="closed-list">
        {#each closedGaps as g (g.id)}
          <li><span>{g.text?.title ?? g.kind.replaceAll('_', ' ')}</span><span class="chip ok">closed by {g.closed_in_run ?? g.status?.closed_by_run ?? 'a later run'}</span><span class="mono faint">found in {runOf(g)}</span></li>
        {/each}
      </ul>
    {/if}

    <h2>Datasheet</h2>
    {#if scaleStatement}<p class="statement">{scaleStatement}</p>{/if}
    {#if sheetRows.length}
      <dl class="sheet">
        {#each sheetRows as [k, v]}
          <dt class="faint">{k}</dt><dd class="mono">{v}</dd>
        {/each}
      </dl>
    {:else}
      <p class="faint">No datasheet yet. Scale state is <span class="mono">{scaleState}</span>.</p>
    {/if}
  </aside>
</div>

<style>
  .studio {
    display: grid; grid-template-columns: 290px minmax(0, 1fr) 360px; height: calc(100vh - 48px);
    position: relative;
  }
  .left, .right { background: var(--bg-panel); padding: var(--sp-4); overflow-x: hidden; overflow-y: auto; min-width: 0; display: flex; flex-direction: column; gap: var(--sp-3); }
  .left { border-right: 1px solid var(--border); }
  .right { border-left: 1px solid var(--border); }
  h2 { font-size: var(--fs-lg); display: flex; gap: var(--sp-2); align-items: center; margin-top: var(--sp-2); }
  h3 { font-size: var(--fs-sm); color: var(--text-faint); text-transform: uppercase; letter-spacing: .08em; margin-top: var(--sp-2); }
  p { margin: 0; }
  .stage { position: relative; min-width: 0; min-height: 0; display: grid; }
  .view { background: var(--view-bg); min-width: 0; min-height: 0; overflow: hidden; }
  .overlay-top {
    position: absolute; left: var(--sp-3); right: var(--sp-3); top: var(--sp-3); z-index: 1;
    display: grid; gap: var(--sp-2); pointer-events: none;
  }
  .chips { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
  /* A phone or a narrow window: the scene first and full width, then the gap list, then the counts. */
  @media (max-width: 900px) {
    .studio { grid-template-columns: minmax(0, 1fr); height: auto; }
    .stage { order: 1; height: 62vh; }
    .right { order: 2; border-left: 0; border-top: 1px solid var(--border); overflow: visible; }
    .left { order: 3; border-right: 0; border-top: 1px solid var(--border); overflow: visible; }
  }
  .chips .chip { background: rgba(12, 15, 20, .86); }
  .legend {
    position: absolute; left: var(--sp-3); bottom: var(--sp-3); z-index: 1; margin: 0; padding: var(--sp-2) var(--sp-3);
    font-size: var(--fs-xs); color: var(--text-dim);
    background: rgba(12, 15, 20, .86); border: 1px solid var(--border); border-radius: var(--r-2);
  }
  .legend summary { cursor: pointer; color: var(--text-faint); }
  .legend ul { list-style: none; margin: var(--sp-1) 0 0; padding: 0; display: grid; gap: 4px; }
  .legend li { display: flex; align-items: center; gap: var(--sp-2); }
  .legend i { display: inline-block; flex: none; }
  .legend .cam { width: 0; height: 0; border-left: 6px solid transparent; border-right: 6px solid transparent; border-bottom: 10px solid #e6e9ef; }
  .legend .mk { width: 9px; height: 9px; border-radius: 50%; margin: 0 1px; }
  .legend .mk.hollow { background: none; border: 1.5px solid; }
  .legend .surf { width: 12px; height: 9px; background: linear-gradient(135deg, #b9a58a, #6f7f8f); border-radius: 2px; }
  .legend .toggle { pointer-events: auto; }
  .legend .toggle label { display: flex; gap: var(--sp-2); align-items: center; cursor: pointer; }
  .status { margin: 0; font-size: var(--fs-sm); color: var(--text); text-shadow: 0 1px 2px #000; }
  .picked {
    position: absolute; right: var(--sp-3); bottom: var(--sp-3); z-index: 1; max-width: 320px; display: grid; gap: var(--sp-1);
    padding: var(--sp-2) var(--sp-3); background: rgba(12, 15, 20, .9); border: 1px solid var(--border); border-radius: var(--r-2); font-size: var(--fs-sm);
  }
  .gap .where { color: var(--text); font-size: var(--fs-sm); }
  .legend .pin { width: 11px; height: 11px; border-radius: 50%; border: 1px solid #0c0f14; }
  .gnum {
    display: inline-grid; place-items: center; min-width: 20px; height: 20px; border-radius: 50%; margin-right: 4px;
    color: #0c0f14; font-size: var(--fs-xs); font-weight: 700;
  }
  .counts { display: grid; grid-template-columns: 1fr auto; gap: var(--sp-1) var(--sp-3); margin: 0; }
  .counts dd, .sheet dd { margin: 0; text-align: right; }
  .counts dt { color: var(--text-dim); }
  .held { list-style: none; padding: 0; margin: 0; display: grid; gap: var(--sp-2); }
  .held li { display: grid; gap: 2px; padding: var(--sp-2); background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-2); }
  .actions, .row { display: flex; gap: var(--sp-2); align-items: center; justify-content: space-between; }
  .actions .btn { flex: 1; }
  .box { min-width: 0; background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); padding: var(--sp-3); display: grid; gap: var(--sp-2); }
  .box > * { min-width: 0; }
  .box label { display: grid; gap: var(--sp-1); color: var(--text-dim); font-size: var(--fs-sm); }
  progress { width: 100%; height: 8px; accent-color: var(--accent); }
  .url { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
  .gap {
    display: flex; gap: var(--sp-3); text-align: left; padding: var(--sp-3); border-radius: var(--r-3);
    background: var(--bg-raised); border: 1px solid var(--border); cursor: pointer;
  }
  .gap.closed { opacity: .6; }
  .closed-list { list-style: none; padding: 0; margin: 0; display: grid; gap: var(--sp-2); font-size: var(--fs-sm); }
  .closed-list li { display: flex; flex-wrap: wrap; gap: var(--sp-2); align-items: center; opacity: .8; }
  .runs { list-style: none; padding: 0; margin: 0; display: grid; gap: var(--sp-2); }
  .runs li { display: grid; grid-template-columns: 12px 1fr auto; gap: var(--sp-2); align-items: center; }
  .runs i { width: 10px; height: 10px; border-radius: 50%; display: block; }
  .lat { width: 100%; border-collapse: collapse; font-size: var(--fs-xs); }
  .lat th { text-align: left; font-weight: 400; color: var(--text-dim); padding: 2px 0; }
  .lat thead th { color: var(--text-faint); text-align: right; }
  .lat td { white-space: nowrap; text-align: right; padding: 2px 0 2px var(--sp-2); }
  .note { font-size: var(--fs-xs); }
  .gap:hover { background: var(--bg-hover); }
  .gap.on { border-color: var(--accent); background: var(--accent-soft); }
  .gtext { display: grid; gap: var(--sp-1); font-size: var(--fs-sm); min-width: 0; }
  .meta { display: flex; gap: var(--sp-2); align-items: center; }
  .statement { color: var(--text); }
  .sheet { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr); gap: var(--sp-1) var(--sp-3); margin: 0; font-size: var(--fs-sm); }
  .sheet dt { overflow-wrap: anywhere; }
  .sheet dd { overflow-wrap: anywhere; text-align: left; }
</style>
