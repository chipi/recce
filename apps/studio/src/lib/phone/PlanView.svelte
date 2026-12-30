<script lang="ts">
  // The plan in 3D on the phone: the Studio's own scene and marks, turned with one finger.
  import { untrack } from 'svelte';
  import Viewer from './Viewer.svelte';
  import PlanMarks from '../PlanMarks.svelte';
  import type { StudioScene } from '../scene.ts';
  import { api } from '../api.ts';
  import type { Progress } from '../products.ts';
  import { prefs, sceneTheme } from '../frame.svelte.ts';
  import { camKey } from '../model.ts';
  import { drawnPoints } from '../pass.ts';
  import { emptyPoints } from '../reducer.ts';
  import { drawing, flight, groundZ, legend, roughFile } from '../plan.ts';
  import type { NextPass, V3 } from '../nextPass.ts';

  let {
    id,
    block,
    all,
    current,
    flown,
    onpick,
    onload
  }: {
    id: string;
    block: NextPass;
    all: boolean;
    /** The task whose card is read. */
    current: string | null;
    /** Counts the taps that ask to look at it. */
    flown: number;
    onpick: (id: string) => void;
    /** What is loading now, to be said; empty when done. */
    onload: (line: string) => void;
  } = $props();

  let viewer = $state<Viewer>();
  let scene = $state.raw<StudioScene>();
  let tick = $state(0);
  let tinted = $state(false);
  let ground = $state<number | null>(null);

  const cameras = $derived(new Map((block.cameras ?? []).map((c) => [camKey(c), c.position] as const)));
  const upKnown = $derived(!!block.frame?.up);
  const drawn = $derived(drawing(block, { all, lifted: current, chosen: current, ground }, cameras));

  function frame() {
    scene?.framePlan(
      drawn.photos,
      [...drawn.marks.map((m) => m.at), ...drawn.arcs.flatMap((a) => a.points)],
      upKnown
    );
  }

  const megabytes = (bytes: number) => (bytes / 1e6).toFixed(1);

  async function load(s: StudioScene) {
    try {
      if (block.rough) {
        onload('Loading the surface');
        const progress: Progress = (received, total) =>
          onload(`Loading the surface · ${megabytes(received)}${total ? ` of ${megabytes(total)}` : ''} MB`);
        const buf = await api.file(id, roughFile(block.rough.url), undefined, progress);
        onload('Drawing the surface');
        s.setRough(buf, block.rough);
        ground = groundZ(s.roughHeights(), 0);
        tinted = true;
      } else {
        // Without a rough surface the pass's points are what there is to stand the marks in.
        onload('Loading the points');
        const pass = await api.passCameras(id);
        s.syncPoints(drawnPoints({ ...pass, own_frame: true }, emptyPoints()));
        s.setLayers({ surface: false, cameras: false, gaps: false, points: true });
      }
      onload('');
    } catch (e) {
      onload(`The model did not load: ${(e as Error).message}. The cards stand as they are.`);
    }
    frame();
  }

  function ready(s: StudioScene) {
    scene = s;
    s.setLayers({ surface: true, cameras: false, gaps: false, points: false });
    s.onFrame = () => (tick += 1);
    // Framed from the cameras and places at once, so that the marks read while the surface loads.
    untrack(() => {
      s.upKnown = upKnown;
      frame();
      void load(s);
    });
  }

  $effect(() => {
    void prefs.theme;
    scene?.setTheme(sceneTheme());
  });
  $effect(() => {
    scene?.setPlan(drawn);
  });
  // Only a tap moves the view.
  $effect(() => {
    if (!flown) return;
    untrack(() => {
      const thing = block.things.find((t) => t.id === current);
      const to = thing && scene && flight(thing, cameras, upKnown, scene.viewingFrom());
      if (to) scene!.flyTo(to.target, to.position as V3, !window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    });
  });

  const says = (thing: string) => block.things.find((t) => t.id === thing)?.do ?? block.fixed?.find((t) => t.id === thing)?.do ?? '';
</script>

<div class="plan">
  <div class="model">
    <Viewer bind:this={viewer} onready={ready} refit={frame} />
    {#if scene}<PlanMarks {scene} marks={drawn.marks} {tick} lifted={current} large {says} {onpick} />{/if}
    <button class="fit" onclick={() => viewer?.fit()}>Whole plan</button>
  </div>
  <ul class="legend" aria-label="What the plan shows">
    {#each legend(drawn, tinted) as l (l.id)}<li><i class={l.id}></i>{l.text}</li>{/each}
  </ul>
</div>

<style>
  .plan { position: absolute; inset: 0; display: flex; flex-direction: column; }
  .model { position: relative; flex: 1; min-height: 0; overflow: hidden; }
  .legend {
    margin: 0; padding: var(--sp-1) var(--sp-3); list-style: none; display: flex; flex-wrap: wrap; gap: 2px var(--sp-3);
    font-size: 13px; color: var(--text-dim); background: var(--bg-panel); border-top: 1px solid var(--border);
  }
  .legend:empty { display: none; }
  li { display: flex; align-items: center; gap: var(--sp-1); }
  i { width: 10px; height: 10px; border-radius: 50%; flex: none; }
  .photos { background: var(--plan-photo); }
  .seen { background: var(--plan-seen); }
  .weak { background: var(--plan-weak); }
  .stand, i.fixed { background: var(--plan-stand); }
  button.fit {
    position: absolute; right: var(--sp-2); bottom: var(--sp-2); min-height: 44px; padding: 0 var(--sp-3); border: 1px solid var(--border);
    border-radius: 12px; background: var(--bg-field); cursor: pointer; touch-action: manipulation; z-index: 2;
  }
</style>
