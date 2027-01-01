<script lang="ts">
  // Up to three photographs of a spot that does not fit: the mark, and where the survey puts it.
  import { onMount } from 'svelte';
  import { api } from './api.ts';
  import { cropOf, worstFirst, type Sighting } from './checkViews.ts';
  import PhotoCrop from './PhotoCrop.svelte';

  let { project, point, pass = null }: { project: string; point: string; pass?: string | null } = $props();

  let photographs = $state.raw<Sighting[] | null>(null);
  let failed = $state('');

  onMount(() => {
    const ctrl = new AbortController();
    api.checkSightings(project, point, ctrl.signal, pass).then(
      (got) => (photographs = worstFirst(got.photographs).slice(0, 3)),
      (e: Error) => {
        if (!ctrl.signal.aborted) failed = e.message;
      }
    );
    return () => ctrl.abort();
  });
</script>

{#if failed}
  <p class="note">The photographs did not load: {failed}</p>
{:else if !photographs}
  <p class="note" role="status">Reading the photographs.</p>
{:else if photographs.length}
  <ul class="key" aria-label="What the marks mean">
    <li><svg viewBox="-10 -10 20 20" aria-hidden="true"><path class="mark" d="M-8 0H8M0-8V8" /></svg>the mark in the photograph</li>
    {#if photographs.some((s) => s.survey)}<li><svg viewBox="-10 -10 20 20" aria-hidden="true"><path class="survey" d="M-6-6 6 6M-6 6 6-6" /></svg>where the survey puts it</li>{/if}
  </ul>
  <ul class="crops">
    {#each photographs as s (`${s.run_id}/${s.photo_id}`)}
      <li>
        <PhotoCrop {project} run={s.run_id} photo={s.photo_id} region={cropOf(s)} {pass} label="{s.name} about this spot">
          {#snippet marks(px)}
            <path class="halo" d="M{s.given[0] - 11 * px} {s.given[1]}h{22 * px}M{s.given[0]} {s.given[1] - 11 * px}v{22 * px}" />
            <path class="mark" d="M{s.given[0] - 11 * px} {s.given[1]}h{22 * px}M{s.given[0]} {s.given[1] - 11 * px}v{22 * px}" />
            {#if s.survey}
              {const d = $derived(`M${s.survey![0] - 8 * px} ${s.survey![1] - 8 * px}l${16 * px} ${16 * px}m0 ${-16 * px}l${-16 * px} ${16 * px}`)}
              <path class="halo" {d} />
              <path class="survey" {d} />
            {/if}
          {/snippet}
        </PhotoCrop>
      </li>
    {/each}
  </ul>
{/if}

<style>
  ul { list-style: none; margin: 0; padding: 0; }
  .key { display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-4); color: var(--text-dim); font-size: var(--fs-sm); }
  .key li { display: flex; align-items: center; gap: var(--sp-2); }
  .key svg { width: 18px; height: 18px; background: #222; border-radius: var(--r-1, 3px); }
  .crops { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--sp-2); }
  .mark, .survey, .halo { fill: none; stroke-width: 2.5; vector-effect: non-scaling-stroke; }
  .halo { stroke: #000; stroke-width: 5; vector-effect: non-scaling-stroke; }
  .mark { stroke: #ffd400; }
  .survey { stroke: #ff6ad5; }
  @media (max-width: 520px) {
    .crops { grid-template-columns: minmax(0, 1fr); }
  }
</style>
