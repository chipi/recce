<script lang="ts">
  // One check point on the photographs that see it: where it was given, where the model has it and
  // where the survey has it.
  import { onMount } from 'svelte';
  import { api } from './api.ts';
  import { besideCrop, cropOf, marksShown, MARKS, worstFirst, type Sighting } from './checkViews.ts';
  import PhotoCrop from './PhotoCrop.svelte';
  import PointMark from './PointMark.svelte';

  let { project, point, pass = null, why = null }: { project: string; point: string; pass?: string | null; why?: string | null } = $props();

  let photographs = $state.raw<Sighting[] | null>(null);
  let failed = $state('');
  let whole = $state.raw<Sighting | null>(null);
  const shown = $derived(marksShown(photographs ?? []));

  async function load(signal?: AbortSignal) {
    failed = '';
    try {
      photographs = worstFirst((await api.checkSightings(project, point, signal, pass)).photographs);
    } catch (e) {
      if (!signal?.aborted) failed = (e as Error).message;
    }
  }
  onMount(() => {
    const ctrl = new AbortController();
    void load(ctrl.signal);
    return () => ctrl.abort();
  });
</script>

{#snippet all(s: Sighting, px: number)}
  {#if s.given}<PointMark kind="given" at={s.given} {px} />{/if}
  {#if s.model}<PointMark kind="model" at={s.model} {px} />{/if}
  {#if s.survey}<PointMark kind="survey" at={s.survey} {px} />{/if}
{/snippet}

<div class="photos">
{#if failed}
  <p>The photographs did not load: {failed} <button class="btn small" onclick={() => load()}>Try again</button></p>
{:else if !photographs}
  <p role="status">Reading the photographs.</p>
{:else if !photographs.length}
  <p>No photograph the pass placed sees this point{why ? `: ${why}` : ''}. Add observations of it in photographs the pass placed.</p>
{:else}
  <ul class="legend" aria-label="What the marks mean">
    {#each shown as m (m.kind)}
      <li><svg viewBox="-16 -16 32 32" aria-hidden="true"><PointMark kind={m.kind} at={[0, 0]} px={1} /></svg><span><b>{m.name}</b> ({m.shape}): {m.text}</span></li>
    {/each}
  </ul>
  {#if whole}
    {const s = $derived(whole!)}
    <div class="acts start"><button class="btn small" onclick={() => (whole = null)}>Back to the crops</button></div>
    <p class="name mono">{s.name}</p>
    {#each besideCrop(s, null, why) as line (line)}<p>{line}</p>{/each}
    <PhotoCrop {project} run={s.run_id} photo={s.photo_id} region={{ x: 0, y: 0, w: s.width, h: s.height }} size={2048} {pass} label="{s.name} whole, with the marks of point {point}">
      {#snippet marks(px)}
        <circle class="ring" cx={s.given[0]} cy={s.given[1]} r={30 * px} />
        {@render all(s, px)}
      {/snippet}
    </PhotoCrop>
  {:else}
    <ul class="grid" aria-label="Photographs that see point {point}">
      {#each photographs as s (`${s.run_id}/${s.photo_id}`)}
        {const region = $derived(cropOf(s))}
        <li>
          <p class="name mono">{s.name}</p>
          <PhotoCrop {project} run={s.run_id} photo={s.photo_id} {region} {pass} label="{s.name} about point {point}">
            {#snippet marks(px)}
              {@render all(s, px)}
            {/snippet}
          </PhotoCrop>
          {#each besideCrop(s, region, why) as line (line)}<p>{line}</p>{/each}
          <div class="acts start"><button class="btn small" onclick={() => (whole = s)}>Whole photograph</button></div>
        </li>
      {/each}
    </ul>
  {/if}
{/if}
</div>

<style>
  .photos { display: grid; gap: var(--sp-3); font-family: var(--ui); font-size: var(--fs-md); }
  p { margin: 0; overflow-wrap: anywhere; }
  ul { list-style: none; margin: 0; padding: 0; }
  .legend { display: grid; gap: var(--sp-1); font-size: var(--fs-sm); }
  .legend li { display: flex; align-items: center; gap: var(--sp-2); }
  .legend svg { width: 22px; height: 22px; flex: none; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(280px, 100%), 1fr)); gap: var(--sp-4); }
  .grid li { display: grid; gap: var(--sp-1); align-content: start; font-size: var(--fs-sm); }
  .name { color: var(--text-dim); }
  .acts.start { justify-content: flex-start; }
  .ring { fill: none; stroke: #ffd400; stroke-width: 2; vector-effect: non-scaling-stroke; }
</style>
