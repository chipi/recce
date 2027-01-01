<script lang="ts">
  // The scene and what sits on it (RC-05 section 6): caption, view buttons, legend, scale bar,
  // the empty and loading states. It owns the StudioScene and keeps it in step with the store.
  import { onMount, untrack, type Snippet } from 'svelte';
  import { type Camera, api } from '../api.ts';
  import { StudioScene, type Layers } from '../scene.ts';
  import { prefs, sceneTheme } from '../frame.svelte.ts';
  import { camKey, gapLabel, gapVar, runVar } from '../model.ts';
  import { scaleBar } from '../stats.ts';
  import { fitPhoto, passMissed, splatStands, standCamera, standOf } from '../pass.ts';
  import { camerasOnly, camerasOnlyLine, distinct, productStep, progressText, toDraw, type Product } from '../products.ts';
  import { bestStand, keptStand, refit, type Stand } from '../sceneFit.ts';
  import { additions, type Addition, type AdditionStep } from '../additions.ts';
  import RunsOnControl from '../RunsOnControl.svelte';
  import { whatOnly } from '../runsOn.ts';
  import { hereFor } from '../programs.ts';
  import { askFor } from '../programs.svelte.ts';
  import { earlierNotes, failedMark } from '../placement.ts';
  import { passOfPath, viewPicture, withPass } from '../passes.ts';
  import { projectInfo } from '../projectContext.svelte.ts';
  import type { NodesView } from '../api.ts';
  import { nodesOf } from '../servers.ts';
  import Plus from 'phosphor-svelte/lib/PlusIcon';
  import type { ProjectStore } from '../project.svelte.ts';
  import { drawing, flight, legend, planAvailable, planOn, roughFile, seenBy } from '../plan.ts';
  import type { PlanState } from '../plan.svelte.ts';
  import type { V3 } from '../nextPass.ts';
  import PlanMarks from '../PlanMarks.svelte';
  import PlanPicture from '../PlanPicture.svelte';
  import MapTrifold from 'phosphor-svelte/lib/MapTrifoldIcon';
  import type { ThumbCache } from '../thumbs.ts';
  import Icon from '../Icon.svelte';
  import ProductIcon from '../ProductIcon.svelte';
  import { Measurer } from '../measurer.svelte.ts';
  import MeasureLayer from './MeasureLayer.svelte';
  import ShapeLayer from './ShapeLayer.svelte';
  import { closesOn } from '../bench.ts';
  import TapeLayer from '../TapeLayer.svelte';
  import type { Drawing } from '../size.ts';
  import CheckMarks from '../CheckMarks.svelte';
  import CheckLegend from '../CheckLegend.svelte';
  import { placing, type CheckPoints } from '../checkPoints.ts';
  import { drawnRows, viewOf } from '../checkViews.ts';
  import Crosshair from 'phosphor-svelte/lib/CrosshairIcon';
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
    walk: walked,
    layers,
    stored = 0,
    covered = false,
    onpick,
    onview,
    tools,
    plan,
    checks = null,
    checkChosen = null,
    oncheck,
    onchecks,
    sizeCard,
    sizeOpen = false,
    sizeDraw = null,
    sizedOn = null,
    onsize
  }: {
    store: ProjectStore;
    measurer: Measurer;
    thumbs: ThumbCache;
    picked: string | null;
    selectedGap: string | null;
    cursor: number | null;
    /** The timeline's photographs: the cursor counts in these. */
    walk: Camera[];
    layers: Layers;
    /** Photographs the project holds, placed or not: the catalog's count. */
    stored?: number;
    /** Another view covers this one. */
    covered?: boolean;
    onpick: (key: string | null) => void;
    /** Turns the cameras or the coverage on and off. */
    onview?: (next: { cameras?: boolean; coverage?: boolean }) => void;
    tools?: Snippet;
    /** The plan before the next pass, which the panel's cards share. */
    plan?: PlanState;
    /** The project's check points, as the service judged them. */
    checks?: CheckPoints | null;
    /** The point to turn the view to; `n` counts, so that it can be asked again. */
    checkChosen?: { label: string; n: number } | null;
    oncheck?: (label: string) => void;
    /** Shows or hides the check points. */
    onchecks?: (on: boolean) => void;
    /** "Size" (ADR-0052): the card over the view, what it draws, and on which reconstruction. */
    sizeCard?: Snippet;
    sizeOpen?: boolean;
    sizeDraw?: Drawing;
    sizedOn?: string | null;
    onsize?: (open: boolean) => void;
  } = $props();

  const info = projectInfo();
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
  let toolsHeight = $state(0);
  let framed = { frame: 'preview', placed: 0 };
  const bare = $derived(camerasOnly(store.datasheet, store.pass));

  /** Whether z is up in the frame on screen: the shown pass's own, else the preview's. */
  const upKnown = () => placedUp !== null || (store.ownPass ? store.ownPass.frame.up !== null : store.s.frameName.endsWith(' up'));

  export function fit() {
    const key = shownProduct === 'splat' && shownPhoto ? fitPhoto(store.pass, store.cam(picked), picked, shownPhoto) : shownPhoto;
    if (!standAt(key)) scene?.fit(true);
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
    s.onMeasureClick = (pick) => {
      const first = measurer.bench.spots[0];
      const at = pick && s.projectPoint(pick.point);
      const closes = !!first && !!at && closesOn(s.projectPoint(first.point), at, window.matchMedia('(pointer: coarse)').matches);
      measurer.send({ type: 'pick', pick, closes });
    };
    // For automated screenshots (scripts/ and the e2e checks): views and picks by key.
    (window as unknown as { recceScene?: StudioScene }).recceScene = s;
    scene = s;
    return () => s.dispose();
  });

  // Each effect pushes one whole value; the scene works out what changed.
  $effect(() => {
    if (scene) scene.paused = covered;
  });
  $effect(() => {
    void prefs.theme;
    scene?.setTheme(sceneTheme());
  });
  // Before the cameras: the view is framed on what it holds when they arrive.
  $effect(() => {
    void store.pointsTick;
    scene?.syncPoints(store.drawnPoints);
  });
  $effect(() => {
    if (!scene) return;
    const s = store.s;
    scene.upKnown = upKnown();
    scene.bare = bare;
    // A lookup, not runIndex(): an effect must not write the state it reads.
    scene.syncCameras(store.drawnCams, (r) => Math.max(0, s.runs.indexOf(r)), s.latest);
    // Counted from the state, not from placement events: photographs the images place can
    // arrive all at once through a reset of the model.
    const next = refit(framed, store.ownPass?.reconstruction ?? 'preview', store.placed.length);
    framed = next.framed;
    if (next.how === 'whole') scene.fit(true);
    // Nobody asked for this one: it makes room for what came, and does not turn the view.
    else if (next.how === 'grown') scene.fit(true, 'kept');
    else scene.fit();
  });

  // The project's picture for its card on the Projects page (owner, 2026-12-24): taken a moment
  // after a full-pass model is shown, and from the live preview at most once a minute.
  let pictureTimer: ReturnType<typeof setTimeout> | undefined;
  let pictureAt = 0;
  function takePicture(delayMs: number) {
    // The project's picture is the newest's: an earlier pass is not what its card shows.
    if (store.named) return;
    clearTimeout(pictureTimer);
    pictureTimer = setTimeout(async () => {
      if (!scene || Date.now() - pictureAt < 60_000) return;
      const jpeg = await scene.snapshot();
      if (jpeg) await keepCard(jpeg, 'preview');
    }, delayMs);
  }
  async function keepCard(jpeg: Blob, of?: 'preview') {
    pictureAt = Date.now();
    // A picture that stays (pinned, or of a product where this one is not) answers 409.
    await api.setThumbnail(store.id, jpeg, false, of).catch(() => undefined);
  }
  // A full pass's model is on screen: one capture, for the card and for the pass's row.
  let modelTimer: ReturnType<typeof setTimeout> | undefined;
  function pictureModel(path: string, delayMs = 2500) {
    clearTimeout(modelTimer);
    modelTimer = setTimeout(async () => {
      if (!scene) return;
      const todo = viewPicture({ rows: info.passes, pass: passOfPath(path), named: !!store.named, held: scene.held, hidden: document.hidden, moved: scene.moved });
      if (todo === 'wait') return pictureModel(path, 1000);
      if (!todo.card && !todo.pass) return;
      const jpeg = await scene.snapshot();
      if (!jpeg) return;
      if (todo.card) {
        clearTimeout(pictureTimer);
        await keepCard(jpeg);
      }
      if (!todo.pass) return;
      const kept = await api.setPassPicture(store.id, todo.pass, jpeg).catch(() => null);
      if (kept?.ok) await info.reloadPasses();
    }, delayMs);
  }
  onMount(() => () => {
    clearTimeout(pictureTimer);
    clearTimeout(modelTimer);
  });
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
    scene?.setFloor(store.floorKnown ? store.s.floorZ : null);
  });
  // The timeline's cursor: only the walk up to it. Live, nothing to compute.
  const walkKeys = $derived(walked.map(camKey));
  const cursorKeys = $derived(cursor === null ? null : walkKeys.slice(0, cursor));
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
  const productLabels: Record<string, string> = { mesh_textured: 'Textured', mesh_dense: 'Dense', points: 'Dense points', splat: 'Splat', mesh: 'Plain' };
  const products = $derived(
    store.datasheet?.kind === 'full'
      ? distinct(
          (['mesh_textured', 'mesh_dense', 'points', 'splat', 'mesh'] as const)
            .map((kind) => store.datasheet!.products?.find((p) => p.kind === kind && p.path))
            .filter((p): p is { kind: string; path: string; view_path?: string; view_making?: boolean; bytes?: number; same_as?: string } => !!p)
        )
          // The browser draws the lighter copy of a large cloud or mesh; the file stays the product.
          .map((p) => toDraw(p, fullKind))
      : []
  );
  const productNames: Record<string, string> = { mesh_textured: 'textured mesh', mesh_dense: 'dense mesh', points: 'dense points', splat: 'splat', mesh: 'plain mesh' };
  let chosenProduct = $state<string | null>(null);
  // The mesh asked for in full detail; another product starts with its viewing copy again.
  let fullKind = $state<string | null>(null);
  let drawnPath = $state<string | null>(null);
  let failedPath = $state<string | null>(null);
  let loading = $state.raw<{ product: Product; abort: AbortController; received: number; total: number | null; drawing: boolean } | null>(null);
  const step = $derived(productStep(products, chosenProduct, drawnPath));
  const shownProduct = $derived(step.drawn);
  const detail = $derived(products.find((p) => p.kind === shownProduct)?.detail);
  $effect(() => {
    store.overSplat = shownProduct === 'splat' || shownProduct === 'points';
  });

  // One load at a time. A download no longer wanted is dropped; a model being drawn is not.
  $effect(() => {
    const next = step.load;
    const current = loading;
    if (!scene) return;
    if (current) {
      if (!current.drawing && next?.path !== current.product.path) current.abort.abort();
    } else if (next && next.path !== failedPath) untrack(() => void load(next));
  });
  async function load(product: Product) {
    const abort = new AbortController();
    let shown = { product, abort, received: 0, total: null as number | null, drawing: false };
    loading = shown;
    try {
      const buf = await api.file(store.id, product.path, abort.signal, (received, total) => {
        shown = { ...shown, received, total };
        loading = shown;
      });
      if (abort.signal.aborted || !scene) return;
      loading = { ...shown, drawing: true };
      const overlay = product.kind === 'splat' || product.kind === 'points';
      if (product.kind === 'splat') await scene.setSplat(buf);
      else if (product.kind === 'points') await scene.setCloud(buf);
      else if (shownProduct) {
        await scene.swapMeshGlb(buf);
        scene.level();
      } else {
        await scene.setSplat(null);
        await scene.setMeshGlb(buf);
      }
      if (!overlay) meshPath = loadedMesh = product.path;
      drawnPath = product.path;
      pictureModel(product.path);
    } catch (err) {
      if (abort.signal.aborted) return;
      failedPath = product.path;
      store.error = `The ${productNames[product.kind]} did not load: ${(err as Error).message}`;
    } finally {
      loading = null;
    }
  }
  function showProduct(kind: string) {
    // The plan lies on the rough surface: a product asked for is shown instead.
    if (planBlock && plan) plan.choice = false;
    if (kind !== chosenProduct) fullKind = null;
    chosenProduct = kind;
    failedPath = null;
  }
  function showDetail(full: boolean) {
    chosenProduct = shownProduct;
    fullKind = full ? shownProduct : null;
    failedPath = null;
  }
  function loadFullNow() {
    chosenProduct = fullKind = step.wanted!.kind;
    failedPath = null;
  }
  onMount(() => () => loading?.abort.abort());

  // What the pass does not have yet is offered beside what it has.
  let view = $state.raw<NodesView | null>(null);
  // The server the project's workflow runs on: additions go there.
  let runsOn = $state.raw<string | null>(null);
  const nodes = $derived(nodesOf(view, runsOn));
  let named = $state.raw<Partial<Record<AdditionStep, string[] | null>>>({});
  const hasPass = $derived(store.datasheet?.kind === 'full');
  function readNodes() {
    void api.nodes().then((v) => (view = v)).catch(() => (view = null));
  }
  $effect(() => {
    if (!hasPass) return;
    untrack(() => {
      readNodes();
      void api
        .project(store.id)
        .then((p) => (p.workflow ? api.workflow(p.workflow.id, p.workflow.version) : null))
        .then((w) => ((runsOn = w?.server ?? null), (named = { fused: w?.steps.fused?.nodes ?? null, dense: w?.steps.dense?.nodes ?? null, splat: w?.steps.splat?.nodes ?? null })))
        .catch(() => (named = {}));
    });
  });
  const offered = $derived(
    hasPass && !store.named ? additions(products.map((p) => p.kind), nodes, named, !!store.datasheet?.sfm, store.datasheet?.failed, hereFor(view, runsOn)) : []
  );
  let asking = $state.raw<Addition | null>(null);
  let adding = $state.raw<{ step: AdditionStep; job: string } | null>(null);
  let redone = $state(false);
  let runsOnChoice = $state<string | undefined>();
  let choosing = $state(false);
  const job = $derived(store.s.job);
  const jobRuns = $derived(job?.state === 'queued' || job?.state === 'running');
  function ask(a: Addition) {
    readNodes();
    asking = asking?.step === a.step ? null : a;
  }
  async function add(step: AdditionStep) {
    asking = null;
    try {
      const got = await api.addProducts(store.id, [step], runsOnChoice);
      redone = got.redo;
      adding = { step, job: got.job_id };
      store.followJob(got.job_id);
    } catch (e) {
      if (!askFor(e, () => add(step))) store.error = `Nothing was added: ${(e as Error).message}`;
    }
  }

  // A splat reads well only from near where a photograph was taken, with the camera of the frame the
  // splat was trained in: from one that sees much of the subject, and from the photograph the
  // timeline is on once it is on one.
  const firstStand = keptStand();
  const shownPhoto = $derived.by(() => {
    if (shownProduct !== 'splat' || !splatStands(store.pass, store.datasheet?.mesh?.poses)) return null;
    if (!cursorKeys && drawnPath) {
      // The light and the full splat of a pass are one product.
      const best = firstStand(passOfPath(drawnPath) ?? drawnPath, () => {
        const stands = store.drawnCams
          .filter((c) => store.ownPass || !passMissed(store.pass, camKey(c)))
          .map(standOf)
          .filter((s): s is Stand => !!s);
        return bestStand(stands, store.drawnPoints.xyz);
      });
      if (best) return best;
    }
    const walk = cursorKeys ?? walkKeys;
    for (let i = walk.length - 1; i >= 0; i -= 1) if (store.drawnByKey.get(walk[i])?.position) return walk[i];
    // The preview placed none of them: the pass still did.
    const last = store.ownPass && store.drawnCams[store.drawnCams.length - 1];
    return last ? camKey(last) : null;
  });
  const standAt = (key: string | null) => !!key && !!scene?.viewFromPhoto(key, upKnown());
  // Only another photograph moves the view: between steps it is the person's to orbit.
  $effect(() => {
    const key = shownPhoto;
    untrack(() => standAt(key));
  });

  // A chosen photograph is stood at once; an orbit afterwards is the person's.
  $effect(() => {
    const key = picked;
    untrack(() => {
      if (!key || shownProduct !== 'splat' || !splatStands(store.pass, store.datasheet?.mesh?.poses)) return;
      if (standCamera(store.pass, store.cam(key), key)) standAt(key);
    });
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
    scene.measuring = measurer.clicking;
    // Again when another model comes into view.
    void shownRec;
    void shownProduct;
    if (measurer.clicking) untrack(() => scene!.preparePicking());
  });
  $effect(() => {
    const rec = shownRec;
    untrack(() => {
      measurer.shown = rec;
      measurer.send({ type: 'model' });
    });
  });
  $effect(() => {
    measurer.available = !roughReady && !store.named && shownRec !== null && (layers.surface || shownProduct === 'splat' || shownProduct === 'points');
  });
  // What the spots are clicked on, which the service is told.
  $effect(() => {
    measurer.on = shownProduct ?? (meshShown ? 'mesh' : 'rough');
  });
  $effect(() => {
    const mesh = products.find((p) => ['mesh_textured', 'mesh_dense', 'mesh'].includes(p.kind));
    measurer.showMesh = mesh ? () => showProduct(mesh.kind) : null;
  });
  // The plan before the next pass: its marks, and the rough surface under them.
  // Check points are drawn on the model of the pass they were judged on, and on no other.
  const judged = $derived(checks?.result && drawnRows(checks.result).length ? checks : null);
  const onItsPass = $derived(!!judged && (meshPath ? shownRec : (store.ownPass?.reconstruction ?? null)) === judged.reconstruction);
  const checksOn = $derived(!!judged && layers.checks !== false);
  let flownTo = 0;
  $effect(() => {
    const asked = checkChosen;
    // Once the model is in: a model that arrives later frames the view anew.
    if (!scene || !asked || asked.n === flownTo || !checksOn || !onItsPass || loading || step.load) return;
    untrack(() => {
      const row = drawnRows(judged!.result!).find((r) => r.label === asked.label);
      if (!row) return;
      flownTo = asked.n;
      const at = drawnRows(judged!.result!).map((r) => r.at);
      const extent = Math.max(...at.map((p) => Math.hypot(p[0] - row.at[0], p[1] - row.at[1], p[2] - row.at[2])));
      const to = viewOf(row.at, [...planCameras.values()], extent, scene!.viewingFrom());
      scene!.flyTo(to.target, to.position, !window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    });
  });
  const offeredPlan = $derived(plan?.block && planAvailable(plan.block) ? plan.block : null);
  const planBlock = $derived(plan && planOn(plan.choice, bare, plan.block) ? plan.block : null);
  // On the pass the points place, up is theirs; the plan keeps the pass's own vertical.
  const placedUp = $derived(onItsPass && !planBlock ? (checks?.placement?.up ?? null) : null);
  $effect(() => scene?.setVertical(placedUp));
  $effect(() => {
    measurer.up = placedUp ?? [0, 0, 1];
  });
  const planCameras = $derived(
    new Map(store.drawnCams.flatMap((c) => (c.position ? [[camKey(c), [c.position.x, c.position.y, c.position.z] as V3] as const] : [])))
  );
  let rough = $state.raw<{ url: string } | null>(null);
  let roughWanted: string | null = null;
  async function loadRough(rule: NonNullable<NonNullable<PlanState['block']>['rough']>) {
    roughWanted = rule.url;
    // Another pass's surface must not lie under this one's marks while it loads.
    if (rough && rough.url !== rule.url) {
      scene?.setRough(null, null);
      rough = null;
    }
    try {
      const buf = await api.file(store.id, roughFile(rule.url));
      if (!scene || roughWanted !== rule.url) return;
      scene.setRough(buf, rule);
      rough = { url: rule.url };
    } catch (err) {
      store.error = `The plan's surface did not load: ${(err as Error).message}`;
    }
  }
  $effect(() => {
    const rule = planBlock?.rough;
    if (scene && rule && rule.url !== roughWanted) untrack(() => void loadRough(rule));
  });
  // A pass without a rough surface must not be drawn on the last one's.
  $effect(() => {
    if (!scene || !plan?.block || plan.block.rough) return;
    scene.setRough(null, null);
    roughWanted = null;
    rough = null;
  });
  const roughReady = $derived(!!planBlock?.rough && rough?.url === planBlock.rough.url);
  const drawn = $derived(
    planBlock && plan
      ? drawing(planBlock, { all: plan.all, lifted: plan.lifted, chosen: plan.chosen?.id ?? null }, planCameras)
      : null
  );
  $effect(() => {
    scene?.setPlan(drawn);
  });
  // Only a choice moves the view.
  $effect(() => {
    const chosen = plan?.chosen;
    untrack(() => {
      const thing = chosen && planBlock?.things.find((t) => t.id === chosen.id);
      if (!thing || !scene) return;
      const to = flight(thing, planCameras, upKnown(), scene.viewingFrom());
      if (to) scene.flyTo(to.target, to.position, !window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    });
  });
  const chosenThing = $derived(planBlock && plan?.chosen ? planBlock.things.find((t) => t.id === plan.chosen!.id) : undefined);
  const shownSeeing = $derived(
    chosenThing
      ? seenBy(chosenThing).slice(0, 6).map((r) => {
          const own = chosenThing.picture && camKey(chosenThing.picture) === camKey(r) ? chosenThing.picture : null;
          const edge = chosenThing.between?.find((p) => camKey(p) === camKey(r));
          const name = edge?.number ? `Photograph ${edge.number}` : `Photograph ${r.photo_id}`;
          return { key: camKey(r), ref: r, turn: own?.turn ?? edge?.turn ?? store.cam(camKey(r))?.turn ?? 0, mark: own?.mark ?? null, name };
        })
      : []
  );
  const planLegend = $derived(drawn ? legend(drawn, roughReady) : []);
  // The plan hides the cameras and the coverage: asking for either leaves it.
  function leavePlan(next: { cameras?: boolean; coverage?: boolean }) {
    if (plan) plan.choice = false;
    onview?.(next);
  }
  const says = (id: string) => planBlock?.things.find((t) => t.id === id)?.do ?? planBlock?.fixed?.find((t) => t.id === id)?.do ?? '';

  const s = $derived(store.s);
  // The caption and the legend explain the coverage; with it off the view shows only the model.
  const coverage = $derived((layers.cameras || layers.gaps) && !planBlock);
  const caption = $derived.by(() => {
    if (!s.received && !store.noPreview) return null;
    const res = store.results;
    const big =
      cursor === null ? `${res.placed} of ${res.received} photographs placed` : `The walk at photograph ${cursor} of ${store.noPreview ? walkKeys.length : s.received}`;
    if (res.source === 'pass') {
      const px = store.passReprojection;
      const small = [store.sourceLabel, px === null ? '' : `${px.toFixed(1)} px reprojection error (mean${store.passPictureSide ? `, ${store.passPictureSide} px pictures` : ''})`, meshShown ? 'the full pass mesh' : ''];
      return { big, small: small.filter(Boolean).join(' · ') };
    }
    const parts = [
      res.pass === 'none' ? '' : 'Preview',
      store.byDevice ? `${store.byDevice} by the phone` : '',
      `${store.confirmed.length} confirmed by the images${store.reprojection !== null ? `, ${store.reprojection.toFixed(1)} px reprojection error (median${store.previewPictureSide ? `, pictures up to ${store.previewPictureSide} px` : ''})` : ''}`,
      meshShown ? 'the full pass mesh' : s.surface ? `surface from ${s.surface.views} depth maps` : ''
    ].filter(Boolean);
    return { big, small: parts.join(' · ') };
  });
  const kinds = $derived([...new Set(store.openGaps.map((g) => g.kind))]);
  // A run with nothing confirmed has no filled marker to explain.
  const confirmedRuns = $derived(store.perRun.map((r, i) => ({ ...r, i })).filter((r) => r.confirmed > 0));
</script>

<section class={['view', measurer.clicking && 'clicking']} aria-label="3D scene">
  <div class="canvas" bind:this={host}></div>
  {#if scene && !planBlock}<ShapeLayer {measurer} {scene} tick={frameTick} clear={toolsHeight} />{/if}
  <MeasureLayer {measurer} />
  {#if scene && sizeOpen && meshShown && shownRec === sizedOn && !planBlock}
    <TapeLayer {scene} draw={sizeDraw} tick={frameTick} />
  {/if}
  {#if sizeOpen}<div class="sizecard">{@render sizeCard?.()}</div>{/if}
  {#if scene && judged && checksOn && onItsPass && !planBlock && !sizeOpen && !measurer.bench.open}
    <CheckMarks {scene} result={judged.result!} unit={judged.given?.unit ?? 'unknown'} tick={frameTick} chosen={checkChosen?.label ?? null} onpick={(label) => oncheck?.(label)} />
  {/if}
  {#if scene && drawn && plan}
    <PlanMarks {scene} marks={drawn.marks} tick={frameTick} lifted={plan.lifted} {says} onpick={(id) => plan.choose(id)} onlift={(id) => (plan.lifted = id)} />
  {/if}

  <!-- In flow, one under the other: whatever height the toolbar takes, nothing lies beneath it. -->
  <div class="top" bind:clientHeight={toolsHeight}>
    <div class="viewtools">
      {@render tools?.()}
      {#if products.length > 1 || offered.length}
        <div class="seg products" role="group" aria-label="Product shown">
          {#each products as p (p.kind)}
            <button aria-pressed={shownProduct === p.kind} disabled={loading?.drawing} onclick={() => showProduct(p.kind)} title="Show the {productLabels[p.kind]?.toLowerCase()} product"><ProductIcon name={p.kind} size={14} on={shownProduct === p.kind} />{productLabels[p.kind] ?? p.kind}</button>
          {/each}
          {#each offered as a (a.step)}
            {#if jobRuns && adding?.job === job?.id && adding?.step === a.step}
              <a class="add" href={`/projects/${store.id}/jobs`} title="See the job"><ProductIcon name={a.product} size={14} />{a.label} {Math.round((job?.progress ?? 0) * 100)}%</a>
            {:else}
              <button class="add" disabled={!!a.reason || jobRuns} aria-expanded={asking?.step === a.step} onclick={() => ask(a)} title={a.reason ?? (jobRuns ? 'A job is running' : a.confirm)}><Icon of={Plus} /><i class={['of', a.failed && 'lost']}><ProductIcon name={a.product} size={14} /></i>{a.label}</button>
            {/if}
          {/each}
        </div>
      {/if}
      {#if detail}
        <!-- Pressed is what is on screen, not what was asked for and is still on its way. -->
        <div class="seg" role="group" aria-label="Detail">
          <button aria-pressed={drawnPath === detail.light} disabled={loading?.drawing} onclick={() => showDetail(false)} title="The lighter copy, made for viewing">Viewing copy</button>
          <button aria-pressed={drawnPath === detail.full} disabled={loading?.drawing} onclick={() => showDetail(true)} title="Load the file as it was built">Full detail{detail.bytes ? ` (${Math.round(detail.bytes / 1e6)} MB)` : ''}</button>
        </div>
      {/if}
      <div class="seg" role="group" aria-label="Measure">
        <button
          aria-pressed={measurer.bench.open}
          disabled={!measurer.available && !measurer.bench.open && !measurer.list.length && !measurer.shapes.length}
          onclick={() => measurer.send({ type: 'toggle' })}
          title={measurer.available || store.named ? 'Measure on the model (M)' : 'Measuring needs a mesh to pick points on'}
        ><Icon of={Ruler} on={measurer.bench.open} /><span>Measure</span></button>
      </div>
      {#if onsize && hasPass}
        <div class="seg" role="group" aria-label="Size">
          <button aria-pressed={sizeOpen} onclick={() => ((planBlock ? (plan!.choice = false) : null), onsize(!sizeOpen))} title="Can I trust a length on this model?"><Icon of={Ruler} on={sizeOpen} /><span>Size</span></button>
        </div>
      {/if}
      {#if judged && onchecks}
        <div class="seg" role="group" aria-label="Check points">
          <button aria-pressed={!planBlock && checksOn} onclick={() => ((planBlock ? (plan!.choice = false) : null), onchecks(planBlock ? true : !checksOn))} title="The surveyed points and the error at them, on the model"><Icon of={Crosshair} on={!planBlock && checksOn} /><span>{placing(judged) ? 'Survey points' : 'Check points'}</span></button>
        </div>
      {/if}
      {#if offeredPlan && plan}
        <div class="seg" role="group" aria-label="Plan">
          <button aria-pressed={!!planBlock} onclick={() => (plan.choice = !planBlock)} title="What to photograph before the next pass, on the model (P)"><Icon of={MapTrifold} on={!!planBlock} /><span>Plan</span></button>
        </div>
      {/if}
      {#if onview}
        <div class="seg" role="group" aria-label="Show on the model">
          <button aria-pressed={!planBlock && !!layers.frusta} onclick={() => (planBlock ? leavePlan({ cameras: true }) : onview({ cameras: !layers.frusta }))} title="Each photograph as a camera with its picture (C)"><Icon of={VideoCamera} /><span>Cameras</span></button>
          <button aria-pressed={coverage} onclick={() => (planBlock ? leavePlan({ coverage: true }) : onview({ coverage: !coverage }))} title="What was seen and what is missing: dots, gap pins, legend (V)"><Icon of={MapPin} /><span>Coverage</span></button>
        </div>
      {/if}
      <div class="seg" role="group" aria-label="View">
        <button onclick={fit} title="Fit (F)"><Icon of={CornersOut} /><span>Fit</span></button>
        <button onclick={() => viewFrom([0, 0, 1])}>Top</button>
        <button onclick={() => viewFrom([0, -1, 0.35])}>Front</button>
        <button onclick={() => viewFrom([1, 0, 0.35])}>Side</button>
      </div>
    </div>
    {#if planBlock?.rough && !roughReady}
      <p class="loading" role="status">Loading the plan's surface</p>
    {/if}
    {#if asking}
      <div class="ask" role="dialog" aria-label="Add {asking.label.toLowerCase()}">
        <p>{choosing ? whatOnly(asking.confirm) : asking.confirm}</p>
        <RunsOnControl project={store.id} add={asking.step} bind:choice={runsOnChoice} bind:shown={choosing} />
        <div>
          <button class="btn small primary" onclick={() => add(asking!.step)}>Start</button>
          <button class="btn small" onclick={() => (asking = null)}>Cancel</button>
        </div>
      </div>
    {/if}
    {#if hasPass && !products.length && failedMark(store.datasheet?.product_states)}
      <p class="why">No surface was made. The cameras and their points are what this pass has.</p>
    {:else if bare && store.pass && !planBlock}
      <p class="why">{camerasOnlyLine(store.pass.cameras.length, store.pass.points?.length ?? null, offered.filter((a) => !a.reason).map((a) => a.label))}</p>
    {/if}
    {#each hasPass ? earlierNotes(store.datasheet?.product_states) : [] as note (note.text)}
      <p class="why">{#if note.pass}<a href={withPass(`/projects/${store.id}`, note.pass)}>{note.text}</a>{:else}{note.text}{/if}</p>
    {/each}
    {#each offered.filter((a) => a.failed) as a (a.step)}
      <p class="why"><i class="of lost"><ProductIcon name={a.product} size={14} /></i>{a.failed}</p>
    {/each}
    {#each offered.filter((a) => a.reason) as a (a.step)}
      <p class="why"><i class="of refused"><ProductIcon name={a.product} size={14} /></i>{a.label}: {a.reason}</p>
    {/each}
    {#if redone && jobRuns && adding?.job === job?.id}
      <p class="why">The pass was out of date: all of it is made again.</p>
    {/if}
    {#if step.wanted?.making}
      <div class="ask" role="status">
        <p>Making a viewing copy of the {productNames[step.wanted.kind]}</p>
        <div><button class="btn small" disabled={loading?.drawing} onclick={loadFullNow}>Load full detail{step.wanted.bytes ? ` (${Math.round(step.wanted.bytes / 1e6)} MB)` : ''}</button></div>
      </div>
    {/if}
    {#if loading && scene}
      <p class="loading" role="status"><i class="of busy"><ProductIcon name={loading.product.kind} size={14} /></i>{loading.drawing ? `Drawing the ${productNames[loading.product.kind]}` : progressText(productNames[loading.product.kind], loading.received, loading.total)}</p>
    {/if}
    {#if judged && checksOn && !planBlock && !sizeOpen && !measurer.bench.open}
      {#if onItsPass}
        <CheckLegend result={judged.result!} unit={judged.given?.unit ?? 'unknown'} />
      {:else if !loading}
        <p class="why">Check points are drawn on the model of the full pass they were judged on, which is not in view.</p>
      {/if}
    {/if}
    {#if caption && coverage && !sizeOpen}
      <div class="caption" aria-live="polite">
        <div class="big">{caption.big}</div>
        <div class="small">{caption.small}</div>
      </div>
    {/if}
  </div>

  {#if store.noPreview}
    <!-- The full pass's model is on its way or shown: nothing is missing that a phone would bring. -->
  {:else if store.loaded && !s.received && !s.rebuilding && stored > 0 && !store.error && !meshShown}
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
        <a class="btn" href={`/projects/${store.id}/import`}>Add photographs</a>
      {/snippet}
    </EmptyState>
  {:else if !store.loaded}
    <EmptyState overlay title="Loading the project">
      <p>Cameras and points first, then the surface.</p>
    </EmptyState>
  {/if}

  {#if planBlock}
    <div class="planfoot">
    {#if shownSeeing.length}
      <ul class="seeing" aria-label="Photographs that see task {chosenThing!.number}">
        {#each shownSeeing as p (p.key)}
          <li>
            <button onclick={() => onpick(p.key)} aria-pressed={picked === p.key} title={p.name}>
              <PlanPicture load={() => thumbs.get(p.ref.run_id, p.ref.photo_id)} turn={p.turn} mark={p.mark} label={p.name} />
            </button>
          </li>
        {/each}
      </ul>
    {/if}
    <ul class="legend" aria-label="What the plan shows">
      {#each planLegend as l (l.id)}<li><i class={['dotk', `plan-${l.id}`]}></i>{l.text}</li>{/each}
    </ul>
    </div>
  {:else if s.received && coverage && !sizeOpen}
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
  /* While a tool waits for clicks, what lies over the model lets them through and steps back. */
  .clicking :global(:is(.marks, .shapes) :is(button, a)) { pointer-events: none !important; }
  .clicking :global(.marks) { opacity: .35; }
  .sizecard {
    position: absolute; left: var(--sp-4); bottom: var(--sp-4); width: min(440px, calc(100% - 2 * var(--sp-4))); max-height: 60%; overflow: auto; z-index: 3;
    border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop);
  }
  .top { position: absolute; left: var(--sp-4); right: var(--sp-4); top: var(--sp-4); display: flex; flex-direction: column; gap: var(--sp-2); pointer-events: none; z-index: 2; }
  .caption .big { font-size: var(--fs-2xl); font-weight: 500; letter-spacing: -.01em; line-height: 1.3; }
  .caption .small { color: var(--text-dim); margin-top: var(--sp-1); }
  .viewtools { align-self: flex-end; display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--sp-2); align-items: center; pointer-events: auto; }
  .seg { display: inline-flex; background: var(--bg-field); border: 1px solid var(--border); border-radius: var(--r-3); padding: 2px; }
  .seg button {
    height: 24px; border: 0; background: transparent; padding: 0 var(--sp-3); border-radius: var(--r-2); color: var(--text-dim);
    cursor: pointer; display: inline-flex; align-items: center; gap: var(--sp-1); transition: background var(--dur-fast), color var(--dur-fast);
  }
  .seg button[aria-pressed='true'] { color: var(--accent-ink); background: var(--accent-soft); box-shadow: var(--seg-shadow); }
  .seg button:hover:not(:disabled) { color: var(--text); background: var(--bg-raised); box-shadow: var(--seg-shadow); }
  .seg button:disabled { opacity: .5; cursor: default; }
  .seg.products { flex-wrap: wrap; justify-content: flex-end; max-width: 100%; }
  .seg .add { white-space: nowrap; }
  .of { display: inline-flex; vertical-align: -2px; }
  .why .of, .loading .of { margin-right: var(--sp-1); }
  .of.lost { color: var(--error-ink); }
  .of.refused { color: var(--text-faint); }
  .of.busy { color: var(--accent-ink); }
  .seg a.add { height: 24px; display: inline-flex; align-items: center; gap: var(--sp-1); padding: 0 var(--sp-3); color: var(--accent); }
  .ask, .why { align-self: flex-end; margin: 0; max-width: min(100%, 360px); padding: var(--sp-2) var(--sp-3); background: var(--bg-label); border: 1px solid var(--border); border-radius: var(--r-2); font-size: var(--fs-sm); pointer-events: auto; }
  .why { color: var(--text-dim); }
  .ask { display: grid; gap: var(--sp-2); }
  .ask p { margin: 0; }
  .ask div { display: flex; gap: var(--sp-2); }
  .loading {
    align-self: center; margin: 0; max-width: 100%;
    padding: var(--sp-1) var(--sp-3); background: var(--bg-label); border: 1px solid var(--border); border-radius: var(--r-2); color: var(--text-dim); font-size: var(--fs-sm);
  }
  .legend {
    position: absolute; left: var(--sp-4); bottom: var(--sp-4); right: 160px; margin: 0; list-style: none;
    display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-4); color: var(--text-dim); pointer-events: none; font-size: var(--fs-sm);
    width: fit-content; padding: var(--sp-2) var(--sp-3); background: var(--bg-label); border: 1px solid var(--border); border-radius: var(--r-2); backdrop-filter: blur(4px);
  }
  .legend li { display: flex; align-items: center; gap: var(--sp-2); white-space: nowrap; }
  .dotk { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: none; }
  .dotk.hollow { background: none; border: 1.5px solid var(--unconfirmed); }
  .plan-photos { background: var(--plan-photo); }
  .plan-seen { background: var(--plan-seen); }
  .plan-weak { background: var(--plan-weak); }
  .plan-stand, .plan-fixed { background: var(--plan-stand); }
  .planfoot { position: absolute; left: var(--sp-4); right: var(--sp-4); bottom: var(--sp-4); display: flex; flex-direction: column; gap: var(--sp-2); z-index: 2; pointer-events: none; }
  .planfoot .legend { position: static; }
  .seeing { margin: 0; padding: 0; list-style: none; display: flex; gap: var(--sp-2); overflow-x: auto; }
  .seeing li { flex: none; pointer-events: auto; }
  .seeing button { display: block; width: 112px; height: 84px; padding: 2px; border: 1px solid var(--border); border-radius: var(--r-2); background: var(--bg-label); cursor: pointer; }
  .seeing button { display: grid; place-items: center; overflow: hidden; }
  .seeing button[aria-pressed='true'] { border-color: var(--accent); }
  .scalebar { position: absolute; right: var(--sp-4); bottom: var(--sp-4); display: flex; flex-direction: column; align-items: flex-end; gap: var(--sp-1); color: var(--text-dim); pointer-events: none; }
  .scalebar div { height: 6px; border: 1px solid var(--text-dim); border-top: 0; }
  @media (max-width: 760px) {
    .caption .big { font-size: var(--fs-xl); }
    .top { left: var(--sp-3); right: var(--sp-3); top: var(--sp-3); }
    .viewtools { align-self: stretch; justify-content: space-between; }
    .seg button span { display: none; }
    .legend { display: none; }
    .planfoot { bottom: var(--sp-3); }
    .sizecard { left: var(--sp-2); bottom: var(--sp-2); width: calc(100% - 2 * var(--sp-2)); max-height: 55%; }
  }
</style>
