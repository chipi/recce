<script lang="ts">
  import { page } from '$app/state';
  import { onMount } from 'svelte';
  import { api, subscribe, type Camera, type Gap, type Job, type Snapshot, type StudioEvent } from '#lib/api.ts';
  import { StudioScene, RUN_COLOURS, severityColour } from '#lib/scene.ts';
  import Ring from '#lib/Ring.svelte';

  const id = page.params.id as string;

  let host: HTMLElement;
  let scene: StudioScene | undefined;

  let connected = $state(false);
  let error = $state('');
  let scaleState = $state('unknown');
  let frame = $state('');
  let registered = $state(0);
  let pointCount = $state(0);
  let received = $state(0);
  let held = $state<{ photo_id: string; run_id?: string; reason: string }[]>([]);
  const heldKey = (h: { photo_id: string; run_id?: string }) => `${h.run_id ?? ''}/${h.photo_id}`;
  let gaps = $state<Gap[]>([]);
  let selectedGap = $state<string | null>(null);
  let datasheet = $state<Record<string, unknown> | null>(null);
  let runEnded = $state(0);
  let runs = $state<{ id: string; registered: number }[]>([]);
  let mockMode = $state(false);
  let latReg = $state<number[]>([]);
  let latGaps = $state<number[]>([]);

  let showFull = $state(false);
  let server = $state(localStorage.getItem('recce.studio.server') ?? '');
  let serverToken = $state('');
  let job = $state<{ id: string; state: Job['state']; progress: number } | null>(null);
  let meshNote = $state('');
  let shareUrl = $state('');
  let copied = $state(false);

  const refitAt = new Set([2, 4, 8, 16, 32]);

  // Runs are numbered in order of first appearance; the number picks the camera colour.
  function runIndex(runId: string) {
    let i = runs.findIndex((r) => r.id === runId);
    if (i < 0) {
      runs = [...runs, { id: runId, registered: 0 }];
      i = runs.length - 1;
    }
    return i;
  }

  function addCam(cam: Camera, fresh: boolean) {
    if (!scene || scene.hasCamera(cam)) return false;
    const i = runIndex(cam.run_id);
    scene.addCamera(cam, fresh, i);
    runs[i].registered += 1;
    registered += 1;
    if (refitAt.has(registered)) scene.fit(true);
    return true;
  }

  function apply(e: StudioEvent) {
    if (!scene) return;
    switch (e.type) {
      case 'photo_received':
        received += 1;
        break;
      case 'photo_registered': {
        if (e.data.reset || !e.data.camera) {
          void loadSnapshot();
          break;
        }
        // A camera already drawn came from the snapshot; its points are in the snapshot too.
        if (addCam(e.data.camera, true)) {
          scene.appendPoints(e.data.new_points.xyz, e.data.new_points.rgb);
          if (typeof e.data.latency_ms === 'number') latReg = [...latReg, e.data.latency_ms];
          pointCount = scene.pointCount;
          scene.fit();
        }
        const cam = e.data.camera;
        held = held.filter((h) => !cam || heldKey(h) !== heldKey(cam));
        break;
      }
      case 'photo_held':
        if (!held.some((h) => heldKey(h) === heldKey(e.data))) held = [...held, e.data];
        break;
      case 'gaps_updated':
        gaps = e.data.gaps;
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
    frame = snap.frame.up ? `${snap.frame.name}, ${snap.frame.up} up` : snap.frame.name;
    runs = [];
    scene!.setSnapshot(snap, runIndex);
    registered = snap.cameras.filter((c) => c.registered).length;
    for (const c of snap.cameras) if (c.registered) runs[runIndex(c.run_id)].registered += 1;
    // Every photograph the engine holds is in the snapshot, joined or not.
    received = Math.max(received, snap.cameras.length);
    pointCount = scene!.pointCount;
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
        gaps = (await api.gaps(id).catch(() => ({ gaps: [] }))).gaps;
        scene!.setGaps(gaps, null);
        await loadDatasheet();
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
    const path =
      (typeof result?.mesh === 'string' && result.mesh) ||
      products.find((p) => p.kind === 'mesh')?.file ||
      'products/mesh.glb';
    try {
      await scene!.setMeshGlb(await api.file(id, path));
      meshNote = `Mesh loaded from ${path}`;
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
    return { n: a.length, last: v[v.length - 1], median: q(0.5), p95: q(0.95) };
  }
  const sReg = $derived(stat(latReg));
  const sGaps = $derived(stat(latGaps));
  const ms = (x: number) => String(Math.round(x));
  const runOf = (g: Gap) => g.found_in_run ?? g.run_id;
  const sheetRows = $derived(datasheet ? flat(datasheet).filter(([k]) => k !== 'datasheet') : []);
  const scaleStatement = $derived((datasheet?.scale as { statement?: string } | undefined)?.statement);
</script>

<div class="studio">
  <aside class="left">
    <h2>Photographs</h2>
    <dl class="counts">
      <dt>Received</dt><dd class="mono">{received}</dd>
      <dt>Registered</dt><dd class="mono">{registered}</dd>
      <dt>Held</dt><dd class="mono">{held.length}</dd>
      <dt>Sparse points</dt><dd class="mono">{pointCount.toLocaleString()}</dd>
    </dl>
    <h3>Runs</h3>
    {#if runs.length}
      <ul class="runs">
        {#each runs as r, i (r.id)}
          <li><i style:background={RUN_COLOURS[i % RUN_COLOURS.length]}></i><span class="mono">{r.id}</span><span class="dim">{r.registered} registered</span></li>
        {/each}
      </ul>
    {:else}
      <p class="faint">No run yet.</p>
    {/if}
    <h3>Latency per photograph, ms</h3>
    <table class="lat">
      <thead><tr><th></th><th>last</th><th>median</th><th>p95</th></tr></thead>
      <tbody>
        <tr><th>Received to registered</th>{#if sReg}<td class="mono">{ms(sReg.last)}</td><td class="mono">{ms(sReg.median)}</td><td class="mono">{ms(sReg.p95)}</td>{:else}<td colspan="3" class="faint">no data</td>{/if}</tr>
        <tr><th>Received to gaps updated</th>{#if sGaps}<td class="mono">{ms(sGaps.last)}</td><td class="mono">{ms(sGaps.median)}</td><td class="mono">{ms(sGaps.p95)}</td>{:else}<td colspan="3" class="faint">no data</td>{/if}</tr>
      </tbody>
    </table>
    {#if mockMode}<p class="faint note">Mock mode: vga frames understate HEIC cost. Numbers here are not the engine's.</p>{/if}
    <h3>Held photographs</h3>
    {#if held.length}
      <ul class="held">
        {#each held as h (heldKey(h))}
          <li><span class="mono">{h.run_id ? `${h.run_id} · ` : ''}{h.photo_id}</span><span class="dim">{h.reason.replaceAll('_', ' ')}</span></li>
        {/each}
      </ul>
    {:else}
      <p class="faint">None held.</p>
    {/if}
  </aside>

  <div class="stage">
  <section class="view" bind:this={host} aria-label="3D scene"></section>
  <div class="chips">
    <span class={['chip', connected ? 'ok' : 'warn']}>{connected ? 'Live' : 'Reconnecting'}</span>
    <span class="chip">Scale: <b class="mono">{scaleState}</b></span>
    <span class="chip">Frame: <b class="mono">{frame || 'unknown'}</b></span>
    {#if runEnded}<span class="chip ok">{runEnded} {runEnded === 1 ? 'run' : 'runs'} ended</span>{/if}
  </div>
  <ul class="legend" aria-label="What the scene shows">
    {#each runs as r, i (r.id)}<li><i class="cam" style:border-bottom-color={RUN_COLOURS[i % RUN_COLOURS.length]}></i>Photo, {r.id}</li>{/each}
    <li><i class="cam" style:border-bottom-color="#6b7280"></i>Photo placed by the phone's pose only</li>
    <li><i class="dot"></i>Point seen in several photos</li>
    <li><i class="pin" style:background={severityColour('minor')}></i><i class="pin" style:background={severityColour('major')}></i>Gap, numbered as in the list</li>
  </ul>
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

    <h2>Gap list <span class="chip">{gaps.length}</span></h2>
    {#if !gaps.length}<p class="faint">No gaps reported.</p>{/if}
    {#each gaps as g, gi (g.id)}
      <button class={['gap', selectedGap === g.id && 'on', g.status?.state === 'closed' && 'closed']} onclick={() => pick(g)}>
        {#if g.evidence?.ring}<Ring seen={g.evidence.ring.seen} />{/if}
        <span class="gtext">
          <span class="row">
            <b><span class="gnum" style:background={severityColour(g.severity?.level)}>{gi + 1}</span> {g.text?.title ?? g.kind.replaceAll('_', ' ')}</b>
          </span>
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
  .chips {
    position: absolute; left: var(--sp-3); right: var(--sp-3); top: var(--sp-3); z-index: 1;
    display: flex; flex-wrap: wrap; gap: var(--sp-2); pointer-events: none;
  }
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
    list-style: none; display: grid; gap: 4px; font-size: var(--fs-xs); color: var(--text-dim);
    background: rgba(12, 15, 20, .86); border: 1px solid var(--border); border-radius: var(--r-2); pointer-events: none;
  }
  .legend li { display: flex; align-items: center; gap: var(--sp-2); }
  .legend i { display: inline-block; flex: none; }
  .legend .cam { width: 0; height: 0; border-left: 6px solid transparent; border-right: 6px solid transparent; border-bottom: 10px solid; }
  .legend .dot { width: 6px; height: 6px; border-radius: 50%; background: #e8c39e; margin: 0 3px; }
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
