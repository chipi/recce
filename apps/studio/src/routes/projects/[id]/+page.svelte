<script lang="ts">
  // The live project (RC-05 section 5): outliner, scene, inspector, timeline and status bar
  // around one ProjectStore. This page owns only the layout, the selection and the sheets.
  import { withPass } from '#lib/passes.ts';
  import { onMount, tick, untrack } from 'svelte';
  import { goto } from '$app/navigation';
  import { api, type Camera, type Gap } from '#lib/api.ts';
  import { ProjectStore } from '#lib/project.svelte.ts';
  import { Measurer } from '#lib/measurer.svelte.ts';
  import { projectInfo } from '#lib/projectContext.svelte.ts';
  import { clearFrame, frame } from '#lib/frame.svelte.ts';
  import { camKey, heldKey } from '#lib/model.ts';
  import { passWalk, passStanding } from '#lib/pass.ts';
  import { camerasOnly } from '#lib/products.ts';
  import { scaleShort } from '#lib/stats.ts';
  import { thumbCache } from '#lib/thumbs.ts';
  import type { Layers } from '#lib/scene.ts';
  import { PlanState } from '#lib/plan.svelte.ts';
  import { planAvailable, planOn } from '#lib/plan.ts';
  import Bench from '#lib/live/Bench.svelte';
  import SceneView from '#lib/live/SceneView.svelte';
  import Outliner from '#lib/live/Outliner.svelte';
  import PhotoPanel from '#lib/live/PhotoPanel.svelte';
  import AdvicePanel from '#lib/live/AdvicePanel.svelte';
  import GapList from '#lib/live/GapList.svelte';
  import FullPassPanel from '#lib/live/FullPassPanel.svelte';
  import WorkflowNote from '#lib/live/WorkflowNote.svelte';
  import SharePanel from '#lib/live/SharePanel.svelte';
  import ProtectPanel from '#lib/live/ProtectPanel.svelte';
  import ExportPanel from '#lib/live/ExportPanel.svelte';
  import DatasheetPanel from '#lib/live/DatasheetPanel.svelte';
  import MeasurePanel from '#lib/live/MeasurePanel.svelte';
  import StatusBar from '#lib/live/StatusBar.svelte';
  import Timeline from '#lib/Timeline.svelte';
  import PassesPanel from '#lib/live/PassesPanel.svelte';
  import Compare3D from '#lib/live/Compare3D.svelte';
  import type { PassRow } from '#lib/passes.ts';
  import Banner from '#lib/ui/Banner.svelte';
  import Dialog from '#lib/ui/Dialog.svelte';
  import CheckPhotos from '#lib/CheckPhotos.svelte';
  import SizeCard from '#lib/SizeCard.svelte';
  import type { Drawing } from '#lib/size.ts';
  import type { CheckPoints } from '#lib/checkPoints.ts';
  import Icon from '#lib/Icon.svelte';
  import Stack from 'phosphor-svelte/lib/StackIcon';
  import ListChecks from 'phosphor-svelte/lib/ListChecksIcon';
  import X from 'phosphor-svelte/lib/XIcon';

  const info = projectInfo();
  const store = new ProjectStore(info.id, info.pass);
  // An earlier pass is read and nothing else: what changes or publishes follows the newest.
  const earlier = info.pass !== null;
  const thumbs = thumbCache(info.id);
  const measurer = new Measurer(store, earlier);

  let picked = $state<string | null>(null);
  let selectedGap = $state<string | null>(null);
  let cursor = $state<number | null>(null);
  let layers = $state<Layers>({ surface: true, cameras: true, gaps: true, points: false, frusta: false });
  // What the view shows besides the model, remembered per project; the first time, the model alone,
  // to turn and zoom. Coverage and cameras are a key (V, C) or a button away.
  const viewKey = `recce.studio.view.${store.id}`;
  let viewChosen = false;
  // Null until the person says: a pass of cameras only is then drawn with them.
  let cameraChoice = $state<boolean | null>(null);
  const bare = $derived(camerasOnly(store.datasheet, store.pass));
  const plan = new PlanState();
  function togglePlan() {
    if (plan.block && planAvailable(plan.block)) plan.choice = !planOn(plan.choice, bare, plan.block);
  }
  $effect(() => {
    const frusta = cameraChoice ?? bare;
    untrack(() => (layers = { ...layers, frusta }));
  });
  $effect(() => {
    if (viewChosen || !store.loaded) return;
    viewChosen = true;
    let saved: { cameras?: boolean; coverage?: boolean } | null = null;
    try {
      saved = JSON.parse(localStorage.getItem(viewKey) ?? 'null');
    } catch {
      saved = null;
    }
    const coverage = saved?.coverage ?? false;
    cameraChoice = saved?.cameras ?? null;
    layers = { ...layers, cameras: coverage, gaps: coverage };
  });
  function setView(next: { cameras?: boolean; coverage?: boolean }) {
    const coverage = next.coverage ?? (layers.cameras || layers.gaps);
    if (next.cameras !== undefined) cameraChoice = next.cameras;
    layers = { ...layers, cameras: coverage, gaps: coverage };
    try {
      localStorage.setItem(viewKey, JSON.stringify({ cameras: cameraChoice ?? undefined, coverage }));
    } catch {
      /* private window: the choice lasts this visit */
    }
  }
  // The check points, read once for the panel and the view; a new pass is judged anew.
  let checks = $state.raw<CheckPoints | null>(null);
  $effect(() => {
    void store.fullMeshPath;
    void store.ownPass;
    const ctrl = new AbortController();
    api.checkPoints(store.id, ctrl.signal, info.pass).then(
      (found) => (checks = found),
      () => {} // the panel then says what it says without them
    );
    return () => ctrl.abort();
  });
  // The point the view turns to, and the one whose photographs are open.
  let checkChosen = $state.raw<{ label: string; n: number } | null>(null);
  let checkOpen = $state<string | null>(null);
  function showCheck(label: string) {
    checkOpen = null;
    plan.choice = false;
    layers = { ...layers, checks: true };
    checkChosen = { label, n: (checkChosen?.n ?? 0) + 1 };
    if (narrow) sheet = null;
  }
  // "Size" over the view (ADR-0052): the report's card, drawn on this model.
  let sizeOpen = $state(false);
  let sizeDraw = $state.raw<Drawing>(null);
  let sizeIndex = $state(0);
  let measureAsked = $state(false);
  $effect(() => {
    if (!measureAsked || !measurer.available) return;
    measureAsked = false;
    untrack(() => measurer.send({ type: 'open' }));
  });
  function typeLength() {
    sizeOpen = false;
    measurer.pickForSize();
  }
  // One of the two cards at a time: the size's, over the view, or measuring's, under it.
  $effect(() => {
    if (measurer.bench.open) sizeOpen = false;
  });
  function openSize(open: boolean) {
    if (open) measurer.send({ type: 'close' });
    sizeOpen = open;
  }
  // A finished pass brings another model, and a new size another figure for every shape.
  $effect(() => {
    void store.fullMeshPath;
    void store.scale;
    untrack(() => void measurer.load());
  });
  let fullOpen = $state(false);
  // A narrow window: the outliner and the inspector open as sheets over the scene.
  let sheet = $state<'left' | 'right' | null>(null);
  let narrow = $state(false);
  let phone = $state(false);
  let view = $state<SceneView>();
  let sharePanel = $state<SharePanel>();

  onMount(() => {
    store.start();
    // The report's link to the plan.
    if (new URLSearchParams(location.search).has('plan')) plan.choice = true;
    // The report's "Show on the model".
    const point = new URLSearchParams(location.search).get('check');
    if (point) {
      plan.choice = false;
      layers = { ...layers, checks: true };
      checkChosen = { label: point, n: 1 };
    }
    measureAsked = !earlier && new URLSearchParams(location.search).has('measure');
    const mq = window.matchMedia('(max-width: 1279px)');
    const mp = window.matchMedia('(max-width: 760px)');
    const set = () => ((narrow = mq.matches), (phone = mp.matches));
    set();
    mq.addEventListener('change', set);
    mp.addEventListener('change', set);
    return () => {
      mq.removeEventListener('change', set);
      mp.removeEventListener('change', set);
      measurer.dispose();
      store.dispose();
      thumbs.dispose();
      clearFrame();
    };
  });

  const s = $derived(store.s);
  // What the timeline walks: the photographs as they arrived, or without a preview the full pass's.
  const walk = $derived(store.noPreview && store.pass ? passWalk(store.pass, (info.detail?.runs ?? []).map((r) => r.run_id)) : store.camList);
  // A photo-only pass places photographs the preview did not: theirs is the pass's camera.
  const fromPass = $derived(store.results.source === 'pass');
  const pickedCam = $derived.by(() => {
    if (!picked) return null;
    const drawn = store.drawnByKey.get(picked) ?? null;
    const own = store.cam(picked);
    return fromPass ? (drawn ?? own) : (own ?? drawn);
  });
  const unplacedInPass = $derived(fromPass ? new Set(store.results.unplaced.map(heldKey)) : undefined);
  const name = $derived(store.name || info.name || info.id);

  $effect(() => {
    // The run and the mode are in the chips and the caption: the crumbs keep the name whole.
    frame.crumbs = [{ label: 'Projects', href: '/' }, { label: name }];
  });
  $effect(() => {
    frame.chips = [
      {
        label: 'Scale',
        value: scaleShort(store.scaleState, store.gps),
        text: true,
        tone: store.metric ? undefined : 'warn',
        title: store.scale?.statement ?? store.datasheet?.scale?.statement ?? s.scaleState
      },
      { label: 'Showing', value: earlier ? 'Earlier pass' : store.datasheet?.kind === 'full' ? 'Full pass' : 'Preview', text: true, title: s.runs.length ? `Latest run ${s.runs[s.runs.length - 1]}` : undefined },
      { label: 'Frame', value: s.frameName || 'unknown', title: 'The frame the model is in' },
      store.results.source === 'pass'
        ? { label: 'Placed', value: `${store.results.placed} / ${store.results.received}`, title: `Photographs placed, of those received. ${store.sourceLabel}` }
        : { label: 'Confirmed', value: `${store.results.confirmed} / ${store.results.placed}`, title: 'Photographs the images confirmed, of those placed. Preview' }
    ];
  });
  $effect(() => {
    frame.commands = [
      { id: 'fit', label: 'Fit the view to the model', hint: 'F', run: () => view?.fit() },
      { id: 'markers', label: 'Print scale markers (A4, at 100%)', run: () => void api.markerSheet().catch((e) => (store.error = `No marker sheet: ${(e as Error).message}`)) },
      { id: 'measure', label: measurer.bench.open ? 'Close measuring' : 'Measure on the model', hint: 'M', run: () => measurer.send({ type: 'toggle' }) },
      { id: 'top', label: 'View from above', run: () => view?.viewFrom([0, 0, 1]) },
      { id: 'front', label: 'View from the front', run: () => view?.viewFrom([0, -1, 0.35]) },
      { id: 'side', label: 'View from the side', run: () => view?.viewFrom([1, 0, 0.35]) },
      { id: 'model', label: 'Show the model alone', run: () => setView({ cameras: false, coverage: false }) },
      {
        id: 'cameras',
        label: layers.frusta ? 'Hide the cameras' : 'Show the cameras with their photographs',
        hint: 'C',
        run: () => setView({ cameras: !layers.frusta })
      },
      {
        id: 'coverage',
        label: layers.cameras || layers.gaps ? 'Hide the coverage' : 'Show the coverage: what was seen, what is missing',
        hint: 'V',
        run: () => setView({ coverage: !(layers.cameras || layers.gaps) })
      },
      { id: 'plan', label: 'Show or hide the plan before the next pass', hint: 'P', run: togglePlan },
      ...(store.previewAdvises ? [{ id: 'next-gap', label: 'Next gap', hint: 'G', run: nextGap }] : []),
      { id: 'live', label: 'Follow the capture live', run: () => (cursor = null) },
      {
        id: 'points',
        label: layers.points ? 'Hide the matched points' : 'Show the matched points',
        run: () => (layers = { ...layers, points: !layers.points })
      },
      { id: 'full', label: 'Start a full pass on the Recce server', run: () => ((fullOpen = true), (sheet = 'right')) },
      ...(s.job?.state === 'queued' || s.job?.state === 'running'
        ? [{ id: 'cancel', label: 'Cancel the running full pass', run: () => void (confirm('Cancel the running full pass? The stage it is in is lost.') && store.cancelJob()) }]
        : []),
      { id: 'jobs', label: 'Open the jobs of this project', run: () => goto(`/projects/${info.id}/jobs`) },
      { id: 'share', label: 'Make a share link', run: () => ((sheet = 'right'), void sharePanel?.make()) },
      { id: 'report', label: 'Open the quality report', run: () => goto(withPass(`/projects/${info.id}/report`, info.pass)) },
      { id: 'import', label: 'Add photographs', run: () => goto(`/projects/${info.id}/import`) }
    ].filter((c) => !earlier || !['full', 'cancel', 'share'].includes(c.id));
  });

  // Over the whole page, not inside the inspector: that is hidden in a narrow window.
  let comparing = $state.raw<{ pair: PassRow[]; back: HTMLElement | undefined } | null>(null);
  async function closeCompare() {
    const back = comparing?.back;
    comparing = null;
    await tick();
    back?.focus();
  }

  function pickPhoto(key: string | null) {
    picked = key;
  }
  // A row of "The numbers": its card, and the view on it.
  function flyTo(id: string) {
    measurer.select(id);
    const m = measurer.list.find((x) => x.id === id);
    const s = measurer.shapes.find((x) => x.id === id);
    const ends = m ? [m.a, m.b] : Object.values(s?.shape ?? {}).flat().map((p) => p.at);
    if ((m ?? s)?.reconstruction !== measurer.shown || !ends.length) return;
    const low = [0, 1, 2].map((i) => Math.min(...ends.map((p) => p[i]))) as [number, number, number];
    const high = [0, 1, 2].map((i) => Math.max(...ends.map((p) => p[i]))) as [number, number, number];
    view?.frame(low, high);
  }
  function selectGap(g: Gap) {
    selectedGap = selectedGap === g.id ? null : g.id;
  }
  function showGap(g: Gap) {
    selectedGap = g.id;
    // Where the pin is drawn, which is in the frame of the model shown.
    const at = store.gapView.gaps.find((x) => x.id === g.id)?.region;
    if (at) view?.lookAt(at.centre, at.radius);
    if (sheet === 'right' && narrow) sheet = null;
  }
  function nextGap() {
    const list = store.openGaps;
    if (!list.length) return;
    const i = list.findIndex((g) => g.id === selectedGap);
    showGap(list[(i + 1) % list.length]);
  }
  function onKey(e: KeyboardEvent) {
    // A point's photographs are open: its own keys apply.
    if (checkOpen !== null) return;
    const t = e.target;
    if ((t instanceof Element && t.closest('input, textarea, select, [contenteditable]')) || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === 'f') view?.fit();
    else if (e.key === 'g') nextGap();
    else if (e.key === 'p') togglePlan();
    else if (e.key === 'm' && (measurer.available || measurer.bench.open || measurer.list.length || measurer.shapes.length)) measurer.send({ type: 'toggle' });
    else if (e.key === 'Backspace' && measurer.clicking) measurer.send({ type: 'back' });
    // Enter on a button is that button's own.
    else if (e.key === 'Enter' && measurer.clicking && !(t instanceof Element && t.closest('button, a, summary'))) measurer.send({ type: 'finish' });
    else if (e.key === 'c') setView({ cameras: !layers.frusta });
    else if (e.key === 'v') setView({ coverage: !(layers.cameras || layers.gaps) });
    else if (e.key === 'Escape') {
      if (measurer.form) measurer.form = null;
      else if (measurer.bench.open) measurer.send({ type: 'escape' });
      else if (sheet) sheet = null;
      else if (picked) picked = null;
      else selectedGap = null;
    }
  }
</script>

<svelte:window onkeydown={onKey} />

{#if checkOpen !== null}
  <Dialog title="Point {checkOpen}" wide onclose={() => (checkOpen = null)}>
    <CheckPhotos project={info.id} point={checkOpen} pass={info.pass} why={checks?.result?.points.find((p) => p.label === checkOpen)?.why} />
    <div class="acts">
      <button class="btn" onclick={() => showCheck(checkOpen!)}>Show on the model</button>
      <button class="btn" onclick={() => (checkOpen = null)}>Close</button>
    </div>
  </Dialog>
{/if}

{#if comparing}<Compare3D project={info.id} pair={comparing.pair} onclose={closeCompare} />{/if}

<div class={['app', sheet && `sheet-${sheet}`, measurer.bench.open && 'measuring']}>
  <aside class="left scroll" aria-label="Outliner">
    <div class="sheethead"><b>Layers and counts</b><button class="iconbtn" onclick={() => (sheet = null)} aria-label="Close"><Icon of={X} /></button></div>
    <Outliner {store} bind:layers fullMesh={!!store.fullMeshPath} catalogRuns={info.detail?.runs ?? []} onruns={earlier ? undefined : () => info.reload()} pass={info.pass} {checks} />
    {#if !earlier}<MeasurePanel {measurer} />{/if}
  </aside>

  <div class="view">
    <div class="stage">
    <SceneView bind:this={view} {store} {measurer} {thumbs} {picked} {selectedGap} {cursor} {walk} {layers} covered={!!comparing} stored={info.detail?.photo_count ?? 0} onpick={pickPhoto} onview={setView} {plan} {checks} {checkChosen} oncheck={(label) => (checkOpen = label)} onchecks={(on) => (layers = { ...layers, checks: on })} {sizeOpen} {sizeDraw} sizedOn={store.scale?.reconstruction ?? null} onsize={openSize}>
      {#snippet sizeCard()}
        <SizeCard project={info.id} pass={info.pass} sized={store.scale} checked={checks} bind:index={sizeIndex} bind:draw={sizeDraw}
          onchange={(found) => ((checks = found), void store.loadScale())}
          onnumbers={(at) => goto(`${withPass(`/projects/${info.id}/report`, info.pass)}#${at === 'points' ? 'check-points' : 'scale-bars'}`)}
          ontype={typeLength} />
      {/snippet}
      {#snippet tools()}
        <button class="iconbtn drawer" onclick={() => (sheet = sheet === 'left' ? null : 'left')} aria-pressed={sheet === 'left'} title="Layers and counts">
          <Icon of={Stack} on={sheet === 'left'} />
        </button>
        <button class="iconbtn drawer" onclick={() => (sheet = sheet === 'right' ? null : 'right')} aria-pressed={sheet === 'right'} title="Gaps and details">
          <Icon of={ListChecks} on={sheet === 'right'} />{#if store.openGaps.length}<span class="mono">{store.openGaps.length}</span>{/if}
        </button>
      {/snippet}
    </SceneView>
    </div>
    {#if measurer.bench.open}<div class="under"><Bench {measurer} onfly={flyTo} /></div>{/if}
    {#if store.error}
      <Banner floating ondismiss={() => (store.error = '')}>
        {store.error}
        {#snippet action()}<button class="btn small" onclick={() => store.resync()}>Try again</button>{/snippet}
      </Banner>
    {/if}
  </div>

  <aside class="right scroll" aria-label="Inspector">
    <div class="sheethead"><b>Gaps and details</b><button class="iconbtn" onclick={() => (sheet = null)} aria-label="Close"><Icon of={X} /></button></div>
    {#if pickedCam}
      <PhotoPanel cam={pickedCam} fullPass={fromPass} {...passStanding(store.pass, camKey(pickedCam))} pictureSide={fromPass ? store.passPictureSide : store.previewPictureSide} {thumbs} onclose={() => (picked = null)} />
    {/if}
    <AdvicePanel {store} shared={plan} onshow={() => narrow && (sheet = null)} />
    <!-- Never beside the pass's list: the preview's stands only while the preview advises. -->
    {#if store.previewAdvises || (store.noPreview && !plan.block)}<GapList {store} selected={selectedGap} {thumbs} onselect={selectGap} onshow={showGap} onstand={(c: Camera) => pickPhoto(camKey(c))} />{/if}
    {#if !earlier}
      <WorkflowNote {info} />
      <FullPassPanel {store} bind:open={fullOpen} stored={info.detail?.photo_count ?? 0} workflow={info.detail?.workflow ?? null} />
    {/if}
    <PassesPanel {info} {store} oncompare3d={(pair, back) => (comparing = { pair, back })} />
    {#if !earlier}
      <SharePanel bind:this={sharePanel} {store} />
      <ExportPanel {store} placed={!info.pass && checks?.placement?.state === 'placed'} covers={checks?.placement?.covers} />
    {/if}
    <DatasheetPanel {store} />
    {#if !earlier}<ProtectPanel {info} />{/if}
  </aside>

  <div class="timeline">
    <Timeline cams={walk} fromPass={store.noPreview} unplaced={unplacedInPass} bind:cursor {picked} {thumbs} onpick={pickPhoto} compact={phone} />
  </div>

  <div class="statusbar"><StatusBar {store} /></div>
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
  .view { grid-area: view; position: relative; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
  .stage { flex: 1 1 0; min-height: 200px; position: relative; }
  /* The measuring card lies under the model, and never takes more than half of the height. */
  /* Measuring has the room of the photograph strip, which has nothing to say meanwhile. */
  .app.measuring { grid-template-rows: minmax(0, 1fr) 0 28px; }
  .app.measuring .timeline { display: none; }
  .under { flex: 0 1 auto; max-height: 55%; min-height: 0; display: flex; flex-direction: column; }
  .timeline { grid-area: time; min-width: 0; min-height: 0; }
  .statusbar { grid-area: status; min-width: 0; }
  .sheethead { display: none; }
  .drawer { display: none; }

  /* Below 1,280 px the outliner and the inspector open as drawers over the scene. */
  @media (max-width: 1279px) {
    .app { grid-template-columns: minmax(0, 1fr); grid-template-areas: "view" "time" "status"; }
    .left, .right { position: absolute; top: 0; bottom: 204px; z-index: 4; width: 320px; max-width: 100%; box-shadow: var(--shadow-pop); display: none; }
    .left { left: 0; }
    .right { right: 0; width: 360px; }
    .sheet-left .left, .sheet-right .right { display: block; }
    .drawer { display: inline-flex; }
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
  }
</style>
