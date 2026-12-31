<script lang="ts">
  // A region of a photograph with marks drawn on it, in the photograph's own pixels at full size.
  // It is fetched once it comes into view: each one is cut from a whole photograph.
  import type { Snippet } from 'svelte';
  import { api } from './api.ts';
  import { copyLine, type Region } from './checkViews.ts';

  let {
    project,
    run,
    photo,
    region,
    size = 960,
    pass = null,
    label,
    marks
  }: {
    project: string;
    run: string;
    photo: string;
    region: Region;
    /** The longest side asked for; the picture is never enlarged. */
    size?: number;
    pass?: string | null;
    label: string;
    /** Drawn over the picture; `px` is one pixel of the screen in the photograph's pixels. */
    marks: Snippet<[number]>;
  } = $props();

  let shown = $state(false);
  let width = $state(0);
  let picture = $state.raw<{ url: string; copy: string; copyPx: number } | null>(null);
  let failed = $state('');

  function seen(node: Element) {
    const io = new IntersectionObserver((entries) => {
      if (!entries.some((e) => e.isIntersecting)) return;
      shown = true;
      io.disconnect();
    }, { rootMargin: '200px' });
    io.observe(node);
    return () => io.disconnect();
  }

  $effect(() => {
    if (!shown) return;
    const [r, p] = [region, photo];
    const ctrl = new AbortController();
    let url = '';
    picture = null;
    failed = '';
    api.region(project, run, p, r, size, ctrl.signal, pass).then(
      (got) => ((url = got.url), ctrl.signal.aborted ? URL.revokeObjectURL(url) : (picture = got)),
      (e: Error) => {
        if (!ctrl.signal.aborted) failed = e.message;
      }
    );
    return () => {
      ctrl.abort();
      if (url) URL.revokeObjectURL(url);
    };
  });
</script>

<div class="crop" style:aspect-ratio="{region.w} / {region.h}" bind:clientWidth={width} {@attach seen}>
  <svg viewBox="{region.x} {region.y} {region.w} {region.h}" role="img" aria-label={label}>
    {#if picture}<image href={picture.url} x={region.x} y={region.y} width={region.w} height={region.h} preserveAspectRatio="none" />{/if}
    {#if width}{@render marks(region.w / width)}{/if}
  </svg>
  {#if failed}<p class="state err">{failed}</p>{:else if !picture}<p class="state">Cutting from the photograph.</p>{/if}
</div>
{#if picture}<p class="copy">{copyLine(picture.copy, picture.copyPx)}</p>{/if}

<style>
  .crop { position: relative; width: 100%; background: var(--bg-field); border: 1px solid var(--border); border-radius: var(--r-2); overflow: hidden; }
  svg { display: block; width: 100%; height: 100%; }
  .state { position: absolute; left: var(--sp-2); bottom: var(--sp-2); margin: 0; padding: var(--sp-1) var(--sp-2); background: var(--bg-panel); border-radius: var(--r-2); font-size: var(--fs-sm); }
  .copy { margin: 0; color: var(--text-dim); font-size: var(--fs-xs, var(--fs-sm)); }
</style>
