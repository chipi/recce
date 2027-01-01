<script lang="ts">
  // The model on the report, large and turnable: the Live page's 3D scene with the viewing copy
  // alone, loaded once it is scrolled into view. Without WebGL or a model nothing is drawn here,
  // and the sentence under it stands alone.
  import { untrack } from 'svelte';
  import { api, type Datasheet } from './api.ts';
  import { tooLarge, type CompareKind } from './compare.ts';
  import { prefs, sceneTheme } from './frame.svelte.ts';
  import { progressText, toDraw } from './products.ts';
  import type { StudioScene } from './scene.ts';
  import { viewDirection } from './sceneFit.ts';
  import type { Drawing, V3 } from './size.ts';
  import TapeLayer from './TapeLayer.svelte';

  let { project, sheet, pass = null, draw, up = null }: { project: string; sheet: Datasheet; pass?: string | null; draw: Drawing; up?: V3 | null } = $props();

  const KINDS = ['mesh_textured', 'mesh', 'mesh_dense', 'points'] as const;
  const model = $derived.by(() => {
    for (const kind of KINDS) {
      const p = sheet.products?.find((x) => x.kind === kind && x.path);
      if (!p?.path) continue;
      const found = toDraw({ ...p, path: p.path }, null);
      // A large dense mesh with no copy for viewing is not drawn here.
      const whole = found.path === p.path;
      if (!found.making && !tooLarge(kind as CompareKind, { state: 'ready', path: p.path, copy: !whole }, p.bytes ?? 0)) return found;
    }
    return null;
  });

  let seen = $state(false);
  let failed = $state(false);
  let drawn = $state(false);
  let loading = $state('Loading the model');
  let scene = $state.raw<StudioScene | null>(null);
  let tick = $state(0);

  function visible(node: Element) {
    const io = new IntersectionObserver((entries) => {
      if (!entries.some((e) => e.isIntersecting)) return;
      seen = true;
      io.disconnect();
    }, { rootMargin: '100px' });
    io.observe(node);
    return () => io.disconnect();
  }

  function stage(host: HTMLElement) {
    const wanted = model?.path;
    const kind = model?.kind;
    const ctrl = new AbortController();
    let made: StudioScene | null = null;
    void untrack(async () => {
      try {
        const { StudioScene: Scene } = await import('./scene.ts');
        if (ctrl.signal.aborted || !wanted) return;
        made = new Scene(host);
        made.onFrame = () => (tick += 1);
        made.setTheme(sceneTheme());
        made.setLayers({ surface: true, cameras: false, gaps: false, points: false, grid: false });
        const [buf, cameras] = await Promise.all([
          api.file(project, wanted, ctrl.signal, (received, total) => (loading = progressText('model', received, total))),
          api.passCameras(project, ctrl.signal, pass).catch(() => null)
        ]);
        if (ctrl.signal.aborted) return;
        made.setVertical(up);
        if (kind === 'points') await made.setCloud(buf);
        else await made.setMeshGlb(buf);
        // Seen from where it was photographed.
        const shots = (cameras?.cameras ?? []).map((c) => ({ position: c.position, forward: [c.rotation[0][2], c.rotation[1][2], c.rotation[2][2]] as V3 }));
        const xs = shots.map((s) => s.position);
        const bounds = made.across();
        const from = bounds && xs.length ? viewDirection(shots, { min: bounds[0], max: bounds[1] }, up ?? (cameras?.frame.up ? [0, 0, 1] : null)) : null;
        if (from) made.lookFrom(from);
        scene = made;
        drawn = true;
      } catch {
        if (!ctrl.signal.aborted) failed = true;
      }
    });
    return () => {
      ctrl.abort();
      scene = null;
      drawn = false;
      made?.dispose();
    };
  }

  $effect(() => scene?.setVertical(up));
  $effect(() => {
    void prefs.theme;
    scene?.setTheme(sceneTheme());
  });
</script>

{#if model && !failed}
  <div class="picture" {@attach visible}>
    {#if seen}
      {#key model.path}<div class="canvas" {@attach stage}></div>{/key}
    {/if}
    {#if scene}<TapeLayer {scene} {draw} {tick} />{/if}
    {#if !drawn}<p class="state" role="status">{loading}</p>{/if}
  </div>
{/if}

<style>
  .picture {
    position: relative; height: clamp(240px, 42vh, 440px); overflow: hidden;
    background: radial-gradient(120% 90% at 50% 40%, var(--view-glow) 0%, var(--view-edge) 70%);
  }
  .canvas { position: absolute; inset: 0; touch-action: none; }
  .state { position: absolute; left: var(--sp-4); bottom: var(--sp-4); margin: 0; color: var(--text-dim); font-size: var(--fs-sm); }
  @media (max-width: 760px) {
    .picture { height: 240px; }
  }
</style>
