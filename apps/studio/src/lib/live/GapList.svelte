<script lang="ts">
  // The gap list as field shot cards, in the engine's priority order, then what was closed.
  import type { Camera, Gap } from '../api.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import { gapLabel } from '../model.ts';
  import { standFor } from '../stats.ts';
  import type { ThumbCache } from '../thumbs.ts';
  import GapCard from '../GapCard.svelte';
  import Panel from '../ui/Panel.svelte';

  let {
    store,
    selected,
    thumbs,
    onselect,
    onshow,
    onstand
  }: {
    store: ProjectStore;
    selected: string | null;
    thumbs: ThumbCache;
    onselect: (g: Gap) => void;
    onshow: (g: Gap) => void;
    onstand: (c: Camera) => void;
  } = $props();
  const leftOutTotal = $derived(Object.values(store.s.leftOut).reduce((a, b) => a + b, 0));
</script>

<Panel title="Gap list" meta={store.noPreview ? '' : `${store.openGaps.length} open`}>
  {#if store.noPreview}
    <p class="note">This project has no live preview. The gap list says which places need more photographs, and is worked out from the preview; the full pass makes none.</p>
  {:else}
  {#if store.pass}<p class="note first">From the preview</p>{/if}
  {#if leftOutTotal}
    <p class="note first">
      The largest of each kind are listed; {leftOutTotal} smaller {leftOutTotal === 1 ? 'place is' : 'places are'} not
      ({Object.entries(store.s.leftOut).map(([k, n]) => `${gapLabel(k)}: ${n}`).join(', ')}).
    </p>
  {/if}
  <div class="cards">
    {#each store.openGaps as g, i (g.id)}
      <GapCard
        gap={g}
        n={i + 1}
        selected={selected === g.id}
        stand={standFor(g, store.placed)}
        {thumbs}
        showRun={store.s.runs.length > 1}
        onselect={() => onselect(g)}
        onshow={() => onshow(g)}
        {onstand}
      />
    {:else}
      <p class="note">
        {#if !store.s.received}
          Gaps appear once photographs arrive.
        {:else if store.pass}
          No open gaps in the preview.
        {:else if store.s.surface}
          No open gaps: every part the photographs reached is covered.
        {:else}
          No gaps listed. Coverage was not measured for this capture.
        {/if}
      </p>
    {/each}
  </div>
  {#if store.closedGaps.length}
    <h3 class="subhead">Closed</h3>
    <ul class="closed">
      {#each store.closedGaps as g (g.id)}
        <li>
          <s>{g.text?.title ?? gapLabel(g.kind)}</s>
          <span class="chip small ok">closed by {g.closed_in_run ?? g.status?.closed_by_run ?? 'a later run'}</span>
        </li>
      {/each}
    </ul>
  {/if}
  {/if}
</Panel>

<style>
  .note.first { margin-bottom: var(--sp-3); }
  .cards { display: grid; gap: var(--sp-3); }
  .subhead { margin: var(--sp-4) 0 var(--sp-2); font-size: var(--fs-xs); letter-spacing: .08em; text-transform: uppercase; color: var(--text-faint); }
  .closed { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); font-size: var(--fs-sm); }
  .closed li { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-2); color: var(--text-dim); }
  .closed s { text-decoration-color: var(--text-faint); }
</style>
