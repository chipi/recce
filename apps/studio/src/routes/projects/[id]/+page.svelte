<script lang="ts">
  import { page } from '$app/state';
  import { onMount } from 'svelte';
  import { api, subscribe, type Camera, type Gap, type Job, type Snapshot, type StudioEvent } from '#lib/api.ts';
  import { StudioScene, RUN_COLOURS, UNCONFIRMED, GAP_KINDS, camKey, gapColour } from '#lib/scene.ts';
  import { frame, theme, cssVar } from '#lib/frame.svelte.ts';
  import { thumbCache, lazyThumb } from '#lib/thumbs.ts';
  import GapCard from '#lib/GapCard.svelte';
  import Timeline from '#lib/Timeline.svelte';
  import Icon from '#lib/Icon.svelte';
  import Eye from 'phosphor-svelte/lib/EyeIcon';
  import EyeSlash from 'phosphor-svelte/lib/EyeSlashIcon';
  import CornersOut from 'phosphor-svelte/lib/CornersOutIcon';
  import Stack from 'phosphor-svelte/lib/StackIcon';
  import ListChecks from 'phosphor-svelte/lib/ListChecksIcon';
  import Cube from 'phosphor-svelte/lib/CubeIcon';
  import X from 'phosphor-svelte/lib/XIcon';
  import WarningCircle from 'phosphor-svelte/lib/WarningCircleIcon';
  import ShareNetwork from 'phosphor-svelte/lib/ShareNetworkIcon';
  import HardDrives from 'phosphor-svelte/lib/HardDrivesIcon';
  import Copy from 'phosphor-svelte/lib/CopyIcon';
  import Check from 'phosphor-svelte/lib/CheckIcon';
  import DeviceMobile from 'phosphor-svelte/lib/DeviceMobileIcon';
  import FileText from 'phosphor-svelte/lib/FileTextIcon';

  const id = page.params.id as string;
  const thumbs = thumbCache(id);

  let host: HTMLElement;
  let scene = $state<StudioScene>();

  let loaded = $state(false);
  let connected = $state(false);
  let error = $state('');
  let scaleState = $state('unknown');
  let frameName = $state('');
  let pointCount = $state(0);
  let received = $state(0);
  // Every camera the engine has told us about, by run and photo, in the order they arrived.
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
  let engineLatency = $state<Snapshot['latency'] | null>(null);
  let cursor = $state<number | null>(null);
  let metresPerPx = $state(0);

  // Layers the outliner switches.
  let showSurface = $state(true);
  let showCameras = $state(true);
  let showGapPins = $state(true);
  let showPoints = $state(false);

  // A narrow window: the outliner and the inspector open as sheets over the scene.
  let sheet = $state<'left' | 'right' | null>(null);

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
  const placedList = $derived(camList.filter((c) => c.position));
  const placed = $derived(placedList.length);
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
        scene!.showSurface = showSurface;
      }
    } catch (err) {
      error = `The surface did not load: ${(err as Error).message}`;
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
    frameName = snap.frame.up ? `${snap.frame.name}, ${snap.frame.up} up` : snap.frame.name;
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
    const s = new StudioScene(host);
    scene = s;
    s.thumbLoader = (cam) => thumbs.get(cam.run_id, cam.photo_id);
    s.onPick = (key) => pickPhoto(key);
    // For automated screenshots (scripts/ and the e2e checks): views and picks by key.
    (window as unknown as { recceScene?: StudioScene }).recceScene = s;
    const scaleTimer = setInterval(() => (metresPerPx = s.metresPerPixel()), 400);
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
        await loadDatasheet();
        // A full pass done before this page opened: show its mesh, as a finished job would.
        const mesh = (datasheet?.products as { kind: string; path?: string }[] | undefined)?.find((p) => p.kind === 'mesh');
        if (datasheet?.kind === 'full' && mesh?.path) {
          await s.setMeshGlb(await api.file(id, mesh.path));
          meshLoaded = true;
          fullMesh = true;
          meshNote = 'Showing the full pass mesh.';
        }
      } catch (e) {
        error = (e as Error).message;
      }
      loaded = true;
      ready = true;
      buffer.forEach(apply);
    })();

    frame.chips = chips;
    return () => {
      stop();
      clearInterval(poll);
      clearInterval(scaleTimer);
      s.dispose();
      thumbs.dispose();
      frame.crumbs = [];
      frame.chips = null;
      frame.commands = [];
    };
  });

  $effect(() => {
    frame.crumbs = [{ label: 'Projects', href: '/' }, { label: projectName }, ...(runs.length ? [{ label: runs[runs.length - 1], mono: true }] : []), { label: fullMesh ? 'Full pass' : 'Preview' }];
  });
  $effect(() => {
    frame.commands = [
      { id: 'fit', label: 'Fit the view to the model', hint: 'F', run: () => scene?.fit(true) },
      { id: 'top', label: 'View from above', run: () => scene?.viewFrom([0, 0, 1]) },
      { id: 'next-gap', label: 'Next gap', hint: 'G', run: nextGap },
      { id: 'live', label: 'Follow the capture live', run: () => (cursor = null) },
      { id: 'points', label: showPoints ? 'Hide the matched points' : 'Show the matched points', run: () => (showPoints = !showPoints) },
      { id: 'full', label: 'Start a full pass on the Recce server', run: () => ((showFull = true), (sheet = 'right')) },
      { id: 'share', label: 'Make a share link', run: share }
    ];
  });

  $effect(() => {
    scene?.setGaps(openGaps, selectedGap);
  });
  $effect(() => {
    if (!scene) return;
    scene.showPoints = showPoints || (!surface && !fullMesh);
    scene.showSurface = showSurface;
    scene.showCameras = showCameras;
    scene.showGaps = showGapPins;
  });
  $effect(() => {
    void theme.value;
    scene?.setTheme({
      accent: cssVar('--accent'),
      fresh: cssVar('--new'),
      gridMajor: cssVar('--grid-major'),
      gridMinor: cssVar('--grid-minor'),
      surface: cssVar('--surface-tint')
    });
  });
  // The timeline's cursor: the scene shows the walk up to it.
  $effect(() => {
    if (!scene) return;
    scene.setCursor(cursor === null ? null : camList.slice(0, cursor).filter((c) => c.position).map(camKey));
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
      error = `The full pass did not start: ${(err as Error).message}`;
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
    const products = (datasheet?.products as { kind: string; file: string; path?: string }[] | undefined) ?? [];
    const path =
      (typeof result?.mesh === 'string' && result.mesh) || products.find((p) => p.kind === 'mesh')?.path || 'products/mesh.glb';
    try {
      await scene!.setMeshGlb(await api.file(id, path));
      meshNote = `Mesh loaded from ${path}.`;
      fullMesh = true;
    } catch (err) {
      meshNote = `The mesh did not load: ${(err as Error).message}`;
      meshLoaded = false;
    }
  }

  async function share() {
    error = '';
    sheet = 'right';
    try {
      shareUrl = (await api.share(id)).url;
    } catch (err) {
      error = `No share link: ${(err as Error).message}`;
    }
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(shareUrl);
      copied = true;
      setTimeout(() => (copied = false), 1500);
    } catch {
      /* clipboard refused: the link stays selectable */
    }
  }

  function pickPhoto(key: string | null) {
    picked = key;
    scene?.pick(key);
    if (key) sheet = sheet ?? null;
  }
  function selectGap(g: Gap) {
    selectedGap = selectedGap === g.id ? null : g.id;
  }
  function showGap(g: Gap) {
    selectedGap = g.id;
    if (g.region?.centre) scene?.lookAt(g.region.centre, g.region.radius);
    if (sheet === 'right' && narrow) sheet = null;
  }
  function nextGap() {
    if (!openGaps.length) return;
    const i = openGaps.findIndex((g) => g.id === selectedGap);
    showGap(openGaps[(i + 1) % openGaps.length]);
  }
  function standFor(g: Gap) {
    const c = g.region?.centre;
    if (!c) return null;
    let best: { cam: Camera; distance: number } | null = null;
    for (const cam of placedList) {
      const p = cam.position!;
      const d = Math.hypot(p.x - c[0], p.y - c[1], p.z - c[2]);
      if (!best || d < best.distance) best = { cam, distance: d };
    }
    return best;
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
  const openGaps = $derived(gaps.filter((g) => g.status?.state !== 'closed'));
  const gapKinds = $derived([...new Set(openGaps.map((g) => g.kind))]);
  const leftOutTotal = $derived(Object.values(leftOut).reduce((a, b) => a + b, 0));
  const closedGaps = $derived(gaps.filter((g) => g.status?.state === 'closed'));
  const sheetRows = $derived(datasheet ? flat(datasheet).filter(([k]) => k !== 'datasheet') : []);
  const scaleStatement = $derived((datasheet?.scale as { statement?: string } | undefined)?.statement);
  const metric = $derived(scaleState.startsWith('metric') || scaleState === 'scaled-by-markers');
  // RC-05 section 7.7, short form.
  const scaleShort = $derived(
    scaleState === 'metric-from-priors'
      ? "Size from the phone's positions"
      : scaleState === 'scaled-by-markers'
        ? 'True size from a scale bar'
        : scaleState.startsWith('metric')
          ? 'True size'
          : scaleState === 'unknown'
            ? 'Scale not read yet'
            : 'Size unknown'
  );
  let projectName = $state(id);

  // The scale bar: the longest round length that fits in 120 px.
  const scaleBar = $derived.by(() => {
    if (!metresPerPx || !metric) return null;
    const max = metresPerPx * 120;
    const steps = [0.01, 0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 20, 50, 100];
    const m = [...steps].reverse().find((v) => v <= max) ?? steps[0];
    return { px: m / metresPerPx, label: m < 1 ? `${Math.round(m * 100)} cm` : `${m} m` };
  });

  let narrow = $state(false);
  let phone = $state(false);
  onMount(() => {
    const mq = window.matchMedia('(max-width: 1279px)');
    const mp = window.matchMedia('(max-width: 760px)');
    const set = () => ((narrow = mq.matches), (phone = mp.matches));
    set();
    mq.addEventListener('change', set);
    mp.addEventListener('change', set);
    api.projects().then((rows) => (projectName = rows.find((r) => r.id === id)?.name ?? id)).catch(() => {});
    return () => {
      mq.removeEventListener('change', set);
      mp.removeEventListener('change', set);
    };
  });

  function onKey(e: KeyboardEvent) {
    const t = e.target;
    if ((t instanceof Element && t.closest('input, textarea, select, [contenteditable]')) || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === 'f') scene?.fit(true);
    else if (e.key === 'g') nextGap();
    else if (e.key === 'Escape') {
      if (sheet) sheet = null;
      else if (picked) pickPhoto(null);
      else selectedGap = null;
    }
  }

  const caption = $derived.by(() => {
    if (!received) return null;
    const big = cursor === null ? `${placed} of ${received} photographs placed` : `The walk at photograph ${cursor} of ${received}`;
    const parts = [
      byDevice ? `${byDevice} by the phone` : '',
      `${confirmedCams.length} confirmed by the images${agreement !== null ? `, ${(agreement * 100).toFixed(1)} cm apart (median)` : ''}`,
      fullMesh ? 'the full pass mesh' : surface ? `surface from ${surface.views} depth maps` : ''
    ].filter(Boolean);
    return { big, small: parts.join(' · ') };
  });
</script>

<svelte:window onkeydown={onKey} />

{#snippet chips()}
  <span class={["chip", !metric && "warn"]} title={scaleStatement ?? scaleState}>Scale <b class="text">{scaleShort}</b></span>
  <span class="chip" title="The frame the model is in">Frame <b>{frameName || 'unknown'}</b></span>
  <span class="chip" title="Photographs the images confirmed, of those placed">Confirmed <b>{confirmedCams.length} / {placed}</b></span>
{/snippet}

{#snippet eye(on: boolean)}
  <span class="eye"><Icon of={on ? Eye : EyeSlash} /></span>
{/snippet}

<div class={['app', sheet && `sheet-${sheet}`]}>
  <aside class="left scroll" aria-label="Outliner">
    <div class="sheethead"><b>Layers and counts</b><button class="iconbtn" onclick={() => (sheet = null)} aria-label="Close"><Icon of={X} /></button></div>
    <section class="sec">
      <h2>Layers</h2>
      <button class={['row', !showSurface && 'off']} onclick={() => (showSurface = !showSurface)} aria-pressed={showSurface}>
        <span class="sw surf"></span>{fullMesh ? 'Full pass mesh' : "Surface from the phone's depth"}
        {#if surface && !fullMesh}<span class="sub end">v{surface.version}</span>{/if}
        {@render eye(showSurface)}
      </button>
      <button class={['row', !showCameras && 'off']} onclick={() => (showCameras = !showCameras)} aria-pressed={showCameras}>
        <span class="sw" style:background={RUN_COLOURS[0]}></span>Photographs <span class="sub end">{placed}</span>
        {@render eye(showCameras)}
      </button>
      <button class={['row', !showGapPins && 'off']} onclick={() => (showGapPins = !showGapPins)} aria-pressed={showGapPins}>
        <span class="sw" style:background="var(--new)"></span>Gap pins <span class="sub end">{openGaps.length}</span>
        {@render eye(showGapPins)}
      </button>
      <button class={['row', !showPoints && 'off']} onclick={() => (showPoints = !showPoints)} aria-pressed={showPoints}>
        <span class="sw pts"></span>Matched points <span class="sub end">{pointCount.toLocaleString()}</span>
        {@render eye(showPoints)}
      </button>
    </section>

    <section class="sec">
      <h2>Runs <span class="meta">{perRun.length}</span></h2>
      {#each perRun as r, i (r.id)}
        <div class="row static">
          <span class="sw round" style:background={RUN_COLOURS[i % RUN_COLOURS.length]}></span>
          <span class="mono">{r.id}</span>
          <span class="sub end">{r.placed} · {r.confirmed} confirmed</span>
        </div>
      {:else}
        <p class="note">No run yet. A run starts when the phone sends its first photograph.</p>
      {/each}
    </section>

    <section class="sec">
      <h2>Photographs</h2>
      <dl class="kv">
        <dt>Received</dt><dd>{received}</dd>
        <dt>Placed by the phone</dt><dd>{byDevice}</dd>
        <dt>Confirmed by the images</dt><dd>{confirmedCams.length}</dd>
        <dt>Agreement, median</dt><dd>{#if agreement === null}<span class="unit">none yet</span>{:else}{(agreement * 100).toFixed(1)} <span class="unit">cm</span>{/if}</dd>
        <dt>Surface</dt><dd>{#if surface}{surface.views} <span class="unit">views</span>{:else}<span class="unit">none yet</span>{/if}</dd>
        {#if surface?.triangles}<dt>Triangles</dt><dd>{surface.triangles.toLocaleString()}</dd>{/if}
      </dl>
    </section>

    <section class="sec">
      <h2>Per photograph <span class="meta">median · p95</span></h2>
      <dl class="kv">
        <dt>Received to placed</dt>
        <dd>{#if sPlaced}{ms(sPlaced.median)} · {ms(sPlaced.p95)} <span class="unit">ms</span>{:else}<span class="unit">no data</span>{/if}</dd>
        <dt>Received to gaps</dt>
        <dd>{#if sGaps}{ms(sGaps.median)} · {ms(sGaps.p95)} <span class="unit">ms</span>{:else}<span class="unit">no data</span>{/if}</dd>
      </dl>
      {#if mockMode}<p class="note">Mock mode: VGA frames understate HEIC cost; these are not the engine's numbers.</p>{/if}
    </section>

    {#if unplacedHeld.length}
      <section class="sec">
        <h2>Not placed <span class="meta">{unplacedHeld.length}</span></h2>
        <ul class="held">
          {#each unplacedHeld as h (heldKey(h))}
            <li><span class="mono">{h.run_id ? `${h.run_id} · ` : ''}{h.photo_id}</span><span class="faint">{h.reason.replaceAll('_', ' ')}</span></li>
          {/each}
        </ul>
      </section>
    {/if}
  </aside>

  <section class="view" aria-label="3D scene">
    <div class="canvas" bind:this={host}></div>

    {#if caption}
      <div class="caption" aria-live="polite">
        <div class="big">{caption.big}</div>
        <div class="small">{caption.small}</div>
      </div>
    {/if}

    <div class="viewtools">
      <button class="iconbtn drawer-l" onclick={() => (sheet = sheet === 'left' ? null : 'left')} aria-pressed={sheet === 'left'} title="Layers and counts"><Icon of={Stack} on={sheet === 'left'} /></button>
      <div class="seg" role="group" aria-label="View">
        <button onclick={() => scene?.fit(true)} title="Fit (F)"><Icon of={CornersOut} /><span>Fit</span></button>
        <button onclick={() => scene?.viewFrom([0, 0, 1])}>Top</button>
        <button onclick={() => scene?.viewFrom([0, -1, 0.35])}>Front</button>
        <button onclick={() => scene?.viewFrom([1, 0, 0.35])}>Side</button>
      </div>
      <button class="iconbtn drawer-r" onclick={() => (sheet = sheet === 'right' ? null : 'right')} aria-pressed={sheet === 'right'} title="Gaps and details">
        <Icon of={ListChecks} on={sheet === 'right'} />{#if openGaps.length}<span class="mono">{openGaps.length}</span>{/if}
      </button>
    </div>

    {#if error}
      <div class="banner" role="alert">
        <Icon of={WarningCircle} size={18} />
        <span>{error}</span>
        <button class="iconbtn" onclick={() => (error = '')} aria-label="Dismiss"><Icon of={X} /></button>
      </div>
    {/if}

    {#if loaded && !received && !error}
      <div class="empty">
        <Icon of={DeviceMobile} size={40} />
        <h2>No photographs yet</h2>
        <p class="note">
          Pair the phone and start a capture: each photograph appears here as it arrives, placed by the phone at once,
          and the gap list says what to shoot next.
        </p>
        <a class="btn primary" href="/pairing">Pair a phone</a>
        <p class="note faint">To replay a dataset as the phone, run <span class="mono">scripts/simulate_phone.py</span>.</p>
      </div>
    {:else if !loaded}
      <div class="empty"><p class="note">Loading the project...</p></div>
    {/if}

    <ul class="legend" aria-label="What the scene shows">
      {#each runs as r, i (r)}<li><i class="dotk" style:background={RUN_COLOURS[i % RUN_COLOURS.length]}></i>Confirmed, {r}</li>{/each}
      <li><i class="dotk hollow" style:border-color={UNCONFIRMED}></i>Placed by the phone only</li>
      {#each gapKinds as k (k)}<li><i class="dotk" style:background={gapColour(k)}></i>{GAP_KINDS[k]?.label ?? k.replaceAll('_', ' ')}</li>{/each}
    </ul>

    <div class="scalebar" aria-label="Scale">
      {#if scaleBar}
        <span class="mono">{scaleBar.label}</span>
        <div style:width="{scaleBar.px}px"></div>
      {:else if received}
        <span class="mono faint">model units</span>
      {/if}
    </div>
  </section>

  <aside class="right scroll" aria-label="Inspector">
    <div class="sheethead"><b>Gaps and details</b><button class="iconbtn" onclick={() => (sheet = null)} aria-label="Close"><Icon of={X} /></button></div>

    {#if pickedCam}
      <section class="sec">
        <h2>Photograph <button class="iconbtn close" onclick={() => pickPhoto(null)} aria-label="Close the photograph"><Icon of={X} size={14} /></button></h2>
        <div class="photo" {@attach lazyThumb(thumbs, pickedCam.run_id, pickedCam.photo_id)}></div>
        <dl class="kv">
          <dt>Photo</dt><dd>{pickedCam.photo_id}</dd>
          <dt>Run</dt><dd>{pickedCam.run_id}</dd>
          <dt>Placed by</dt><dd>{pickedCam.placed_by === 'device' ? 'the phone' : pickedCam.placed_by === 'images' ? 'the images' : 'nothing yet'}</dd>
          <dt>Confirmed</dt><dd>{(pickedCam.confirmed ?? pickedCam.registered) ? 'yes' : 'no'}</dd>
          {#if typeof pickedCam.agreement_m === 'number'}<dt>Off the phone's position</dt><dd>{(pickedCam.agreement_m * 100).toFixed(1)} <span class="unit">cm</span></dd>{/if}
          {#if typeof pickedCam.depth_m === 'number'}<dt>Distance to what it shows</dt><dd>{pickedCam.depth_m.toFixed(2)} <span class="unit">m</span></dd>{/if}
        </dl>
        <p class="note">
          {(pickedCam.confirmed ?? pickedCam.registered)
            ? 'The images joined this photograph to the others.'
            : "The phone placed this photograph; the images have not joined it to the others."}
        </p>
      </section>
    {/if}

    <section class="sec">
      <h2>Gap list <span class="meta">{openGaps.length} open</span></h2>
      {#if leftOutTotal}
        <p class="note first">
          The largest of each kind; {leftOutTotal} smaller {leftOutTotal === 1 ? 'area is' : 'areas are'} left out
          ({Object.entries(leftOut).map(([k, n]) => `${n} ${k.replaceAll('_', ' ')}`).join(', ')}).
        </p>
      {/if}
      <div class="cards">
        {#each openGaps as g, gi (g.id)}
          <GapCard
            gap={g}
            n={gi + 1}
            selected={selectedGap === g.id}
            stand={standFor(g)}
            {thumbs}
            onselect={() => selectGap(g)}
            onshow={() => showGap(g)}
            onstand={(c) => pickPhoto(camKey(c))}
            showRun={runs.length > 1}
          />
        {:else}
          <p class="note">{received ? 'No open gaps: every part the photographs reached is covered.' : 'Gaps appear once photographs arrive.'}</p>
        {/each}
      </div>
      {#if closedGaps.length}
        <h3 class="subhead">Closed</h3>
        <ul class="closed">
          {#each closedGaps as g (g.id)}
            <li>
              <s>{g.text?.title ?? g.kind.replaceAll('_', ' ')}</s>
              <span class="chip small ok">closed by {g.closed_in_run ?? g.status?.closed_by_run ?? 'a later run'}</span>
            </li>
          {/each}
        </ul>
      {/if}
    </section>

    <section class="sec">
      <h2>Full pass <span class="meta">Recce server</span></h2>
      {#if job}
        <div class="job" aria-live="polite">
          <div class="jobline">
            <span class={['chip small', job.state === 'done' && 'ok', job.state === 'failed' && 'err']}>{job.state}</span>
            <span class="mono">{Math.round(job.progress * 100)}%</span>
          </div>
          <div class="bar"><i style:width="{job.progress * 100}%"></i></div>
          {#if meshNote}<p class="note">{meshNote}</p>{/if}
          {#if job.state === 'failed'}<p class="note err">The job failed on the server. Check its log there, then start it again.</p>{/if}
        </div>
      {:else if fullMesh}
        <p class="note">{meshNote}</p>
      {:else if !showFull}
        <p class="note first">The full pass rebuilds the model from every photograph on the Recce server and returns a mesh and a datasheet.</p>
      {/if}
      {#if showFull}
        <form class="form" onsubmit={startFull}>
          <label class="field">Server address<input class="input mono" required placeholder="http://host:port" bind:value={server} /></label>
          <label class="field">Server token<input class="input mono" type="password" required bind:value={serverToken} /></label>
          <div class="acts">
            <button class="btn" type="button" onclick={() => (showFull = false)}>Cancel</button>
            <button class="btn primary" type="submit">Start</button>
          </div>
        </form>
      {:else}
        <div class="acts">
          <button class="btn primary" onclick={() => (showFull = true)} disabled={job?.state === 'running' || job?.state === 'queued' || !received}>
            <Icon of={HardDrives} />Start a full pass
          </button>
        </div>
      {/if}
    </section>

    <section class="sec">
      <h2>Share</h2>
      {#if shareUrl}
        <div class="share">
          <a class="mono url" href={shareUrl} target="_blank" rel="noreferrer">{shareUrl}</a>
          <button class="iconbtn" onclick={copy} aria-label="Copy the link" title="Copy"><Icon of={copied ? Check : Copy} on={copied} /></button>
        </div>
        <p class="note">Anyone with the link sees the model and its About card.</p>
      {:else}
        <div class="acts"><button class="btn" onclick={share} disabled={!received}><Icon of={ShareNetwork} />Make a share link</button></div>
      {/if}
    </section>

    <section class="sec">
      <h2>Datasheet <span class="meta"><Icon of={FileText} size={14} /></span></h2>
      {#if scaleStatement}<p class="statement">{scaleStatement}</p>{/if}
      {#if sheetRows.length}
        <dl class="kv sheet">
          {#each sheetRows as [k, v] (k)}<dt>{k}</dt><dd>{v}</dd>{/each}
        </dl>
      {:else}
        <p class="note">No datasheet yet: the preview writes one when a run ends. Scale is <span class="mono">{scaleState}</span>.</p>
      {/if}
    </section>
  </aside>

  <div class="timeline">
    <Timeline cams={camList} bind:cursor picked={picked} {thumbs} onpick={(k) => pickPhoto(k)} compact={phone} />
  </div>

  <footer class="status" aria-live="polite">
    <span class={['conn', connected ? 'ok' : 'warn']}><i class="dot"></i>{connected ? 'Studio engine live' : 'Reconnecting to the Studio engine'}</span>
    {#if !connected && loaded}<span class="faint">The scene keeps what arrived; new photographs appear when the engine is back.</span>{/if}
    {#if runEnded}<span>{runEnded} {runEnded === 1 ? 'run' : 'runs'} ended</span>{/if}
    {#if surface}<span>Surface <span class="mono">v{surface.version}</span></span>{/if}
    {#if sPlaced}<span>Placed in <span class="mono">{ms(sPlaced.median)} ms</span> <span class="faint">median</span></span>{/if}
    {#if mockMode}<span class="warnc">Mock engine</span>{/if}
    <span class="grow"></span>
    <span class="keys faint"><span class="kbd">F</span> fit <span class="kbd">G</span> next gap <span class="kbd">Esc</span> clear</span>
  </footer>
</div>

<style>
  .app {
    height: 100%; display: grid; position: relative;
    grid-template-rows: minmax(0, 1fr) 176px 28px;
    grid-template-columns: 264px minmax(0, 1fr) 300px;
    grid-template-areas: "left view right" "time time time" "status status status";
  }
  .left, .right { background: var(--bg-panel); overflow: auto; min-width: 0; }
  .left { grid-area: left; border-right: 1px solid var(--border); }
  .right { grid-area: right; border-left: 1px solid var(--border); }
  .timeline { grid-area: time; min-width: 0; min-height: 0; }
  .sheethead { display: none; }

  /* Outliner rows */
  .row {
    display: flex; align-items: center; gap: var(--sp-2); width: calc(100% + var(--sp-4)); height: 28px; padding: 0 var(--sp-2);
    margin: 0 calc(var(--sp-2) * -1); border: 0; background: transparent; border-radius: var(--r-2); cursor: pointer;
    text-align: left; white-space: nowrap; transition: background var(--dur-fast);
  }
  .row:hover { background: var(--bg-hover); }
  .row.static { cursor: default; }
  .row.static:hover { background: transparent; }
  .row.off { color: var(--text-faint); }
  .row .sw { width: 10px; height: 10px; border-radius: var(--r-1); flex: none; }
  .row .sw.round { border-radius: 50%; }
  .sw.surf { background: linear-gradient(135deg, #b9a58a, #6f7f8f); }
  .sw.pts { background: linear-gradient(135deg, #c9a77a, #6f8fa8); }
  .row .sub { color: var(--text-faint); font-size: var(--fs-sm); overflow: hidden; text-overflow: ellipsis; }
  .row .sub.end { margin-left: auto; font-family: var(--mono); }
  .row .eye { margin-left: var(--sp-2); display: inline-flex; color: var(--text-dim); }
  .row .sub.end + .eye { margin-left: var(--sp-2); }
  .row:not(:has(.sub.end)) .eye { margin-left: auto; }
  .row.off .eye { opacity: .5; }
  .held { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); font-size: var(--fs-sm); }
  .held li { display: grid; gap: 2px; }

  /* The scene */
  .view {
    grid-area: view; position: relative; min-width: 0; min-height: 0; overflow: hidden;
    background: radial-gradient(120% 90% at 50% 40%, var(--view-glow) 0%, var(--view-edge) 70%);
  }
  .canvas { position: absolute; inset: 0; }
  .caption { position: absolute; left: var(--sp-4); top: var(--sp-4); right: 300px; pointer-events: none; }
  .caption .big { font-size: var(--fs-2xl); font-weight: 500; letter-spacing: -.01em; line-height: 1.3; }
  .caption .small { color: var(--text-dim); margin-top: var(--sp-1); }
  .viewtools { position: absolute; right: var(--sp-4); top: var(--sp-4); display: flex; gap: var(--sp-2); align-items: center; }
  .drawer-l, .drawer-r { display: none; }
  .seg { display: inline-flex; background: var(--bg-field); border: 1px solid var(--border); border-radius: var(--r-3); padding: 2px; }
  .seg button {
    height: 24px; border: 0; background: transparent; padding: 0 var(--sp-3); border-radius: var(--r-2); color: var(--text-dim);
    cursor: pointer; display: inline-flex; align-items: center; gap: var(--sp-1); transition: background var(--dur-fast), color var(--dur-fast);
  }
  .seg button:hover { color: var(--text); background: var(--bg-raised); box-shadow: var(--seg-shadow); }
  .legend {
    position: absolute; left: var(--sp-4); bottom: var(--sp-4); right: 160px; margin: 0; padding: 0; list-style: none;
    display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-4); color: var(--text-dim); pointer-events: none; font-size: var(--fs-sm);
    width: fit-content; padding: var(--sp-2) var(--sp-3); background: var(--bg-label); border: 1px solid var(--border); border-radius: var(--r-2); backdrop-filter: blur(4px);
  }
  .legend li { display: flex; align-items: center; gap: var(--sp-2); white-space: nowrap; }
  .dotk { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: none; }
  .dotk.hollow { background: none; border: 1.5px solid; }
  .scalebar { position: absolute; right: var(--sp-4); bottom: var(--sp-4); display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-1); color: var(--text-dim); pointer-events: none; }
  .scalebar div { height: 6px; border: 1px solid var(--text-dim); border-top: 0; }
  .banner {
    position: absolute; left: 50%; top: 72px; transform: translateX(-50%); max-width: min(560px, calc(100% - 32px));
    display: flex; align-items: center; gap: var(--sp-3); padding: var(--sp-2) var(--sp-2) var(--sp-2) var(--sp-3);
    background: var(--bg-raised); border: 1px solid var(--error-ink); border-radius: var(--r-3); color: var(--error-ink); box-shadow: var(--shadow-pop);
  }
  .banner span { color: var(--text); }
  .empty {
    position: absolute; inset: 0; display: grid; place-content: center; justify-items: center; gap: var(--sp-3);
    text-align: center; padding: var(--sp-6); color: var(--text-dim);
  }
  .empty h2 { font-size: var(--fs-xl); color: var(--text); }
  .empty .note { max-width: 44ch; }

  /* The inspector */
  .sec > h2 .close { height: 22px; min-width: 22px; padding: 0; }
  .photo { width: 100%; aspect-ratio: 4/3; border-radius: var(--r-2); background: var(--bg-field) center/cover no-repeat; border: 1px solid var(--border); margin-bottom: var(--sp-3); }
  .note.first { margin-bottom: var(--sp-3); }
  .cards { display: grid; gap: var(--sp-3); }
  .subhead { margin: var(--sp-4) 0 var(--sp-2); font-size: var(--fs-xs); letter-spacing: .08em; text-transform: uppercase; color: var(--text-faint); }
  .closed { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); font-size: var(--fs-sm); }
  .closed li { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-2); color: var(--text-dim); }
  .closed s { text-decoration-color: var(--text-faint); }
  .acts { display: flex; gap: var(--sp-2); justify-content: flex-end; }
  .acts .btn { flex: 1; }
  .form { display: grid; gap: var(--sp-3); }
  .job { display: grid; gap: var(--sp-2); margin-bottom: var(--sp-3); }
  .jobline { display: flex; justify-content: space-between; align-items: center; }
  .bar { height: 4px; border-radius: 2px; background: var(--bg-field); overflow: hidden; }
  .bar i { display: block; height: 100%; background: linear-gradient(90deg, var(--accent), var(--new)); transition: width var(--dur); }
  .share { display: flex; gap: var(--sp-2); align-items: center; margin-bottom: var(--sp-2); }
  .url { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .statement { margin-bottom: var(--sp-3); }
  .sheet { grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr); font-size: var(--fs-sm); }
  .sheet dt { overflow-wrap: anywhere; color: var(--text-faint); }
  .sheet dd { text-align: left; }

  /* The status bar */
  .status {
    grid-area: status; display: flex; gap: var(--sp-4); align-items: center; padding: 0 var(--sp-4); min-width: 0;
    border-top: 1px solid var(--border); background: var(--bg-panel); color: var(--text-dim); font-size: var(--fs-sm); white-space: nowrap; overflow: hidden;
  }
  .conn { display: inline-flex; align-items: center; gap: var(--sp-2); }
  .conn.ok { color: var(--truth-ink); }
  .conn.warn { color: var(--warn-ink); }
  .warnc { color: var(--warn-ink); }
  .grow { flex: 1; }
  .keys { display: inline-flex; gap: var(--sp-1); align-items: center; }
  .keys .kbd { margin-left: var(--sp-2); }

  /* Below 1,280 px the outliner and the inspector open as drawers over the scene. */
  @media (max-width: 1279px) {
    .app { grid-template-columns: minmax(0, 1fr); grid-template-areas: "view" "time" "status"; }
    .left, .right {
      position: absolute; top: 0; bottom: 204px; z-index: 4; width: 320px; max-width: 100%;
      box-shadow: var(--shadow-pop); display: none;
    }
    .left { left: 0; }
    .right { right: 0; width: 360px; }
    .sheet-left .left, .sheet-right .right { display: block; }
    .drawer-l, .drawer-r { display: inline-flex; }
    .caption { right: 340px; }
    .sheethead {
      display: flex; align-items: center; justify-content: space-between; padding: var(--sp-2) var(--sp-4);
      border-bottom: 1px solid var(--border); position: sticky; top: 0; background: var(--bg-panel); z-index: 1;
    }
  }
  /* A phone: the scene fills the screen; the panels are sheets from the bottom. */
  @media (max-width: 760px) {
    .app { grid-template-rows: minmax(0, 1fr) 100px 28px; }
    .left, .right {
      top: auto; bottom: 128px; left: 0; right: 0; width: auto; max-height: 72%;
      border: 0; border-top: 1px solid var(--border-strong); border-radius: var(--r-3) var(--r-3) 0 0;
    }
    .caption { right: var(--sp-4); top: 56px; }
    .caption .big { font-size: var(--fs-xl); }
    .viewtools { left: var(--sp-3); right: var(--sp-3); top: var(--sp-3); justify-content: space-between; }
    .seg button span { display: none; }
    .legend { display: none; }
    .status .keys, .status .faint { display: none; }
  }
</style>
