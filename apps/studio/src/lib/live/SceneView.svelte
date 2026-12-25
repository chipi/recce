<script lang="ts">
  // The scene and what sits on it (RC-05 section 6): caption, view buttons, legend, scale bar,
  // the empty and loading states. It owns the StudioScene and keeps it in step with the store.
  import { onMount, untrack, type Snippet } from 'svelte';
  import { api } from '../api.ts';
  import { StudioScene, type Layers } from '../scene.ts';
  import { prefs, sceneTheme } from '../frame.svelte.ts';
  import { camKey, gapLabel, gapVar, runVar } from '../model.ts';
  import { scaleBar } from '../stats.ts';
  import { splatStands } from '../pass.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import type { ThumbCache } from '../thumbs.ts';
  import Icon from '../Icon.svelte';
  import { Measurer } from '../measurer.svelte.ts';
  import MeasureLayer from './MeasureLayer.svelte';
  import Ruler from 'phosphor-svelte/lib/RulerIcon';
  import EmptyState from '../ui/EmptyState.svelte';
  import CornersOut from 'phosphor-svelte/lib/CornersOutIcon';
  import VideoCamera from 'phosphor-svelte/lib/VideoCameraIcon';
  import MapPin from 'phosphor-svelte/lib/MapPinIcon';
  import DeviceMobile from 'phosphor-svelte/lib/DeviceMobileIcon';
  import Images from 'phosphor-svelte/lib/ImagesIcon';

  let {
    store,
    measurer,
    thumbs,
    picked,
    selectedGap,
    cursor,
    layers,
    stored = 0,
    onpick,
    onview,
    tools
  }: {
    store: ProjectStore;
    measurer: Measurer;
    thumbs: ThumbCache;
    picked: string | null;
    selectedGap: string | null;
    cursor: number | null;
    layers: Layers;
    /** Photographs the project holds, placed or not: the catalog's count. */
    stored?: number;
    onpick: (key: string | null) => void;
    /** Turns the cameras or the coverage on and off. */
    onview?: (next: { cameras?: boolean; coverage?: boolean }) => void;
    tools?: Snippet;
  } = $props();

  let host: HTMLElement;
  let scene = $state<StudioScene>();
  let metresPerPx = $state(0);
  // The mesh in the view, by its file: a later pass brings another, in a frame of its own.
  let meshPath = $state<string | null>(null);
  const meshShown = $derived(meshPath !== null);
  // What has finished loading: a point is only ever picked on a model that is on screen.
  let loadedMesh = $state<string | null>(null);
  let loadedSurface = $state<string | null>(null);
  let frameTick = $state(0);
  // The view refits as the model doubles, up to 64 photographs; after that it is the person's.
  let fittedAt = 0;

  export function fit() {
    if (!standAt(shownPhoto)) scene?.fit(true);
  }
  export function frame(a: [number, number, number], b: [number, number, number]) {
    scene?.frameSegment(a, b);
  }
  export function viewFrom(dir: [number, number, number]) {
    scene?.viewFrom(dir);
  }
  export function lookAt(centre: [number, number, number], radius?: number) {
    scene?.lookAt(centre, radius);
  }

  onMount(() => {
    const s = new StudioScene(host);
    s.thumbLoader = (cam) => thumbs.get(cam.run_id, cam.photo_id);
    s.onPick = (key) => onpick(key);
    s.onViewChange = () => (metresPerPx = s.metresPerPixel());
    s.onFrame = () => (frameTick += 1);
    s.onMeasureClick = (pick) => measurer.send({ type: 'pick', pick });
    // For automated screenshots (scripts/ and the e2e checks): views and picks by key.
    (window as unknown as { recceScene?: StudioScene }).recceScene = s;
    scene = s;
    return () => s.dispose();
  });

  // Each effect pushes one whole value; the scene works out what changed.
  $effect(() => {
    void prefs.theme;
    scene?.setTheme(sceneTheme());
  });
  $effect(() => {
    if (!scene) return;
    const s = store.s;
    // A lookup, not runIndex(): an effect must not write the state it reads.
    scene.syncCameras(store.drawnCams, (r) => Math.max(0, s.runs.indexOf(r)), s.latest);
    // Counted from the state, not from placement events: photographs the images place can
    // arrive all at once through a reset of the model.
    const n = store.placed.length;
    if (n >= 2 && fittedAt < 64 && n >= fittedAt * 2) {
      fittedAt = n;
      scene.fit(true);
    } else scene.fit();
  });
  $effect(() => {
    void store.pointsTick;
    scene?.syncPoints(store.drawnPoints);
  });

  // The project's picture for its card on the Projects page (owner, 2026-12-24): taken a moment
  // after a full-pass model is shown, and from the live preview at most once a minute.
  let pictureTimer: ReturnType<typeof setTimeout> | undefined;
  let pictureAt = 0;
  function takePicture(delayMs: number, force = false) {
    clearTimeout(pictureTimer);
    pictureTimer = setTimeout(async () => {
      if (!scene || (!force && Date.now() - pictureAt < 60_000)) return;
      const jpeg = await scene.snapshot();
      if (!jpeg) return;
      pictureAt = Date.now();
      // A picture a person pinned answers 409: it stays.
      await api.setThumbnail(store.id, jpeg).catch(() => undefined);
    }, delayMs);
  }
  onMount(() => () => clearTimeout(pictureTimer));
  $effect(() => {
    if (store.placed.length >= 2 && !meshShown) takePicture(3000);
  });
  $effect(() => {
    scene?.setLayers(layers);
  });
  $effect(() => {
    scene?.setGaps(store.gapView.gaps, selectedGap);
  });
  $effect(() => {
    scene?.pick(picked);
  });
  $effect(() => {
    // The preview's floor is a height in the preview's frame.
    if (!store.ownPass) scene?.setFloor(store.s.floorZ);
  });
  // The timeline's cursor: only the walk up to it. Live, nothing to compute.
  const cursorKeys = $derived(cursor === null ? null : store.s.order.slice(0, cursor));
  $effect(() => {
    scene?.setCursor(cursorKeys);
  });

  // The newest surface wins; one load at a time.
  let surfaceBusy = false;
  let surfaceWanted: string | null = null;
  async function loadSurface(file: string) {
    surfaceWanted = file;
    if (surfaceBusy) return;
    surfaceBusy = true;
    try {
      while (surfaceWanted && scene) {
        const f = surfaceWanted;
        surfaceWanted = null;
        await scene.setSurfaceGlb(await api.file(store.id, f));
        loadedSurface = f;
        // The first surface of a capture settles which reconstruction a point would be on.
        if (store.scale?.current.preview !== 'preview') await store.loadScale();
      }
    } catch (err) {
      store.error = `The surface did not load: ${(err as Error).message}`;
    } finally {
      surfaceBusy = false;
    }
  }
  $effect(() => {
    const surf = store.s.surface;
    // The file name stays the same between versions; reading the version makes each one load.
    if (scene && surf && surf.version >= 0) void loadSurface(surf.file);
  });
  // The full pass's products the Studio holds, and the one shown (plan: products and nodes).
  const productLabels: Record<string, string> = { mesh_textured: 'Textured', mesh_dense: 'Dense', splat: 'Splat', mesh: 'Plain' };
  const products = $derived(
    store.datasheet?.kind === 'full'
      ? (['mesh_textured', 'mesh_dense', 'splat', 'mesh'] as const)
          .map((kind) => store.datasheet!.products?.find((p) => p.kind === kind && p.path))
          .filter((p): p is { kind: string; path: string } => !!p)
      : []
  );
  let shownProduct = $state<string | null>(null);
  let productBusy = $state(false);
  async function showProduct(kind: string) {
    const p = products.find((x) => x.kind === kind);
    if (!scene || !p || productBusy || kind === shownProduct) return;
    productBusy = true;
    try {
      const buf = await api.file(store.id, p.path);
      if (kind === 'splat') await scene.setSplat(buf);
      else {
        await scene.swapMeshGlb(buf);
        scene.level();
      }
      shownProduct = kind;
    } catch (err) {
      store.error = `The ${productLabels[kind]?.toLowerCase() ?? kind} product did not load: ${(err as Error).message}`;
    } finally {
      productBusy = false;
    }
  }
  $effect(() => {
    const path = store.fullMeshPath;
    if (!scene || !path || meshPath === path) return;
    meshPath = path;
    loadedMesh = null;
    api
      .file(store.id, path)
      .then(async (buf) => {
        await scene!.setSplat(null);
        await scene!.setMeshGlb(buf);
      })
      .then(() => {
        loadedMesh = path;
        shownProduct = products[0]?.kind ?? null;
        takePicture(2500, true);
      })
      .catch((err) => {
        meshPath = null;
        store.error = `The full pass mesh did not load: ${(err as Error).message}`;
      });
  });

  // A splat reads well only from near where a photograph was taken, so it is looked at from the
  // photograph the timeline is on, with the camera of the frame the splat was trained in.
  const shownPhoto = $derived.by(() => {
    if (shownProduct !== 'splat' || !splatStands(store.pass, store.datasheet?.mesh?.poses)) return null;
    const walk = cursorKeys ?? store.s.order;
    for (let i = walk.length - 1; i >= 0; i -= 1) if (store.drawnByKey.get(walk[i])?.position) return walk[i];
    // The preview placed none of them: the pass still did.
    const last = store.ownPass && store.drawnCams[store.drawnCams.length - 1];
    return last ? camKey(last) : null;
  });
  const standAt = (key: string | null) => {
    const up = store.ownPass ? store.ownPass.frame.up !== null : store.s.frameName.endsWith(' up');
    return !!key && !!scene?.viewFromPhoto(key, up);
  };
  // Only another photograph moves the view: between steps it is the person's to orbit.
  $effect(() => {
    const key = shownPhoto;
    untrack(() => standAt(key));
  });

  const bar = $derived(store.factor !== null ? scaleBar(metresPerPx * store.factor) : null);

  // The reconstruction of the model on screen: a point picked means that frame.
  const shownRec = $derived(
    meshPath
      ? loadedMesh === meshPath
        ? Measurer.shownIn(meshPath, null, null)
        : null
      : Measurer.shownIn(null, loadedSurface, store.scale?.current.preview ?? null)
  );
  $effect(() => {
    if (!scene) return;
    scene.measuring = measurer.tool.on;
    // Again when another model comes into view.
    void shownRec;
    void shownProduct;
    if (measurer.tool.on) untrack(() => scene!.preparePicking());
  });
  $effect(() => {
    const rec = shownRec;
    untrack(() => {
      measurer.shown = rec;
      measurer.send({ type: 'model' });
    });
  });
  $effect(() => {
    measurer.available = shownRec !== null && (layers.surface || shownProduct === 'splat');
  });
  const s = $derived(store.s);
  // The caption and the legend explain the coverage; with it off the view shows only the model.
  const coverage = $derived(layers.cameras || layers.gaps);
  const caption = $derived.by(() => {
    if (!s.received) return null;
    const big =
      cursor === null ? `${store.placed.length} of ${s.received} photographs placed` : `The walk at photograph ${cursor} of ${s.received}`;
    const parts = [
      store.byDevice ? `${store.byDevice} by the phone` : '',
      `${store.confirmed.length} confirmed by the images${store.reprojection !== null ? `, ${store.reprojection.toFixed(1)} px reprojection error (median)` : ''}`,
      meshShown ? 'the full pass mesh' : s.surface ? `surface from ${s.surface.views} depth maps` : ''
    ].filter(Boolean);
    return { big, small: parts.join(' · ') };
  });
  const kinds = $derived([...new Set(store.openGaps.map((g) => g.kind))]);
  // A run with nothing confirmed has no filled marker to explain.
  const confirmedRuns = $derived(store.perRun.map((r, i) => ({ ...r, i })).filter((r) => r.confirmed > 0));
</script>

<section class="view" aria-label="3D scene">
  <div class="canvas" bind:this={host}></div>
  {#if scene}<MeasureLayer {measurer} {scene} tick={frameTick} />{/if}

  {#if caption && coverage}
    <div class="caption" aria-live="polite">
      <div class="big">{caption.big}</div>
      <div class="small">{caption.small}</div>
    </div>
  {/if}

  <div class="viewtools">
    {@render tools?.()}
    {#if products.length > 1}
      <div class="seg" role="group" aria-label="Product shown">
        {#each products as p (p.kind)}
          <button aria-pressed={shownProduct === p.kind} disabled={productBusy} onclick={() => showProduct(p.kind)} title="Show the {productLabels[p.kind]?.toLowerCase()} product">{productLabels[p.kind] ?? p.kind}</button>
        {/each}
      </div>
    {/if}
    <div class="seg" role="group" aria-label="Measure">
      <button
        aria-pressed={measurer.tool.on}
        disabled={!measurer.available && !measurer.tool.on}
        onclick={() => measurer.send({ type: 'toggle' })}
        title={measurer.available ? 'Measure between two points on the model (M)' : 'Measuring needs a mesh to pick points on'}
      ><Icon of={Ruler} on={measurer.tool.on} /><span>Measure</span></button>
    </div>
    {#if onview}
      <div class="seg" role="group" aria-label="Show on the model">
        <button aria-pressed={!!layers.frusta} onclick={() => onview({ cameras: !layers.frusta })} title="Each photograph as a camera with its picture (C)"><Icon of={VideoCamera} /><span>Cameras</span></button>
        <button aria-pressed={coverage} onclick={() => onview({ coverage: !coverage })} title="What was seen and what is missing: dots, gap pins, legend (V)"><Icon of={MapPin} /><span>Coverage</span></button>
      </div>
    {/if}
    <div class="seg" role="group" aria-label="View">
      <button onclick={fit} title="Fit (F)"><Icon of={CornersOut} /><span>Fit</span></button>
      <button onclick={() => viewFrom([0, 0, 1])}>Top</button>
      <button onclick={() => viewFrom([0, -1, 0.35])}>Front</button>
      <button onclick={() => viewFrom([1, 0, 0.35])}>Side</button>
    </div>
  </div>

  {#if store.loaded && !s.received && !s.rebuilding && stored > 0 && !store.error && !meshShown}
    <EmptyState overlay icon={Images} title="{stored} photographs, none placed">
      <p>The project holds photographs the preview cannot place: imported ones whose EXIF gives no focal length, so their lens is unknown. They are stored and listed on the Import page.</p>
      <p class="faint">A capture from the phone places each photograph as it arrives.</p>
      {#snippet actions()}
        <a class="btn" href={`/projects/${store.id}/import`}>See the import</a>
        <a class="btn" href="/pairing">Pair a phone</a>
      {/snippet}
    </EmptyState>
  {:else if store.loaded && !s.received && !s.rebuilding && !store.error && !meshShown}
    <EmptyState overlay icon={DeviceMobile} title="No photographs yet">
      <p>Pair the phone and start a capture: each photograph appears here as it arrives, placed by the phone at once, and the gap list says what to shoot next.</p>
      <p class="faint">Or bring photographs you already have from the Import page.</p>
      {#snippet actions()}
        <a class="btn primary" href="/pairing">Pair a phone</a>
        <a class="btn" href={`/projects/${store.id}/import`}>Import photographs</a>
      {/snippet}
    </EmptyState>
  {:else if !store.loaded}
    <EmptyState overlay title="Loading the project">
      <p>Cameras and points first, then the surface.</p>
    </EmptyState>
  {/if}

  {#if s.received && coverage}
    <ul class="legend" aria-label="What the scene shows">
      {#each confirmedRuns as r (r.id)}<li><i class="dotk" style:background={runVar(r.i)}></i>Confirmed by the images, {r.id}</li>{/each}
      {#if !store.cameraOnly}<li><i class="dotk hollow"></i>Placed by the phone only</li>{/if}
      {#each kinds as k (k)}<li><i class="dotk" style:background={gapVar(k)}></i>{gapLabel(k)}</li>{/each}
    </ul>
    <div class="scalebar" aria-label="Scale">
      {#if bar}
        <span class="mono">{bar.label}</span>
        <div style:width="{bar.px}px"></div>
      {:else}
        <span class="mono faint">model units</span>
      {/if}
    </div>
  {/if}
</section>

<style>
  .view {
    position: relative; min-width: 0; min-height: 0; overflow: hidden; height: 100%;
    background: radial-gradient(120% 90% at 50% 40%, var(--view-glow) 0%, var(--view-edge) 70%);
  }
  .canvas { position: absolute; inset: 0; }
  .caption { position: absolute; left: var(--sp-4); top: var(--sp-4); right: 340px; pointer-events: none; }
  .caption .big { font-size: var(--fs-2xl); font-weight: 500; letter-spacing: -.01em; line-height: 1.3; }
  .caption .small { color: var(--text-dim); margin-top: var(--sp-1); }
  .viewtools { position: absolute; right: var(--sp-4); top: var(--sp-4); display: flex; gap: var(--sp-2); align-items: center; z-index: 2; }
  .seg { display: inline-flex; background: var(--bg-field); border: 1px solid var(--border); border-radius: var(--r-3); padding: 2px; }
  .seg button {
    height: 24px; border: 0; background: transparent; padding: 0 var(--sp-3); border-radius: var(--r-2); color: var(--text-dim);
    cursor: pointer; display: inline-flex; align-items: center; gap: var(--sp-1); transition: background var(--dur-fast), color var(--dur-fast);
  }
  .seg button[aria-pressed='true'] { color: var(--accent-ink); background: var(--accent-soft); box-shadow: var(--seg-shadow); }
  .seg button:hover:not(:disabled) { color: var(--text); background: var(--bg-raised); box-shadow: var(--seg-shadow); }
  .seg button:disabled { opacity: .5; cursor: default; }
  .legend {
    position: absolute; left: var(--sp-4); bottom: var(--sp-4); right: 160px; margin: 0; list-style: none;
    display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-4); color: var(--text-dim); pointer-events: none; font-size: var(--fs-sm);
    width: fit-content; padding: var(--sp-2) var(--sp-3); background: var(--bg-label); border: 1px solid var(--border); border-radius: var(--r-2); backdrop-filter: blur(4px);
  }
  .legend li { display: flex; align-items: center; gap: var(--sp-2); white-space: nowrap; }
  .dotk { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: none; }
  .dotk.hollow { background: none; border: 1.5px solid var(--unconfirmed); }
  .scalebar { position: absolute; right: var(--sp-4); bottom: var(--sp-4); display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-1); color: var(--text-dim); pointer-events: none; }
  .scalebar div { height: 6px; border: 1px solid var(--text-dim); border-top: 0; }
  @media (max-width: 1279px) { .caption { right: 300px; } }
  @media (max-width: 760px) {
    .caption { right: var(--sp-4); top: 56px; }
    .caption .big { font-size: var(--fs-xl); }
    .viewtools { left: var(--sp-3); right: var(--sp-3); top: var(--sp-3); justify-content: space-between; flex-wrap: wrap; }
    .seg button span { display: none; }
    .legend { display: none; }
  }
</style>
