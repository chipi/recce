<script lang="ts">
  // The printed scale sheet in the photographs: looked for again when asked, to be seen.
  import { api } from './api.ts';
  import { cornerCrop, cornerLine, lengthLine, lookedLine, type SheetLook } from './checkViews.ts';
  import PhotoCrop from './PhotoCrop.svelte';

  let { project, pass = null }: { project: string; pass?: string | null } = $props();

  let look = $state.raw<SheetLook | null>(null);
  let busy = $state(false);
  let failed = $state('');

  async function find() {
    busy = true;
    failed = '';
    try {
      look = await api.sheetLook(project, undefined, pass);
    } catch (e) {
      failed = (e as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<div class="sheet" id="scale-sheet">
  <h4>Printed scale sheet</h4>
  <p class="note">The pass keeps the size the markers gave, not where each photograph showed them. This looks at the photographs again; it is a fresh look, not the pass's own record, and changes nothing.</p>
  {#if !look}
    <div class="acts"><button class="btn small" disabled={busy} onclick={find}>{busy ? 'Looking through the photographs' : 'Show it in the photographs'}</button></div>
    {#if failed}<p class="err" role="alert">{failed}</p>{/if}
  {:else if look.state === 'none'}
    <p>Nothing to show: {look.why}.</p>
  {:else}
    <p>{lookedLine(look)}</p>
    {#if look.lengths?.length}
      <ul aria-label="Lengths of the sheet in this look">{#each look.lengths as l (l.what)}<li>{lengthLine(l, !!look.sized_by_markers)}</li>{/each}</ul>
    {:else}
      <p class="warn">No marker was found in two or more photographs from apart enough, so no length is measured in this look.</p>
    {/if}
    {#each look.markers ?? [] as m (m.id)}
      <details open={(look.markers ?? []).indexOf(m) === 0}>
        <summary>Marker {m.id}: found in {m.photographs.length} {m.photographs.length === 1 ? 'photograph' : 'photographs'}{m.why ? `; ${m.why}` : ''}</summary>
        <p class="note">Green outline: the four corners as found in the photograph; the dot is the first corner.</p>
        <ul class="grid">
          {#each m.photographs as p (`${p.run_id}/${p.photo_id}`)}
            <li>
              <p class="name mono">{p.name}</p>
              <PhotoCrop {project} run={p.run_id} photo={p.photo_id} region={cornerCrop(p)} {pass} label="{p.name} about marker {m.id}">
                {#snippet marks(px)}
                  {const outline = $derived(p.corners.map((c) => c.join(',')).join(' '))}
                  <polygon class="edge" points={outline} />
                  <polygon class="quad" points={outline} />
                  <circle cx={p.corners[0][0]} cy={p.corners[0][1]} r={4 * px} />
                  <text x={p.corners[0][0]} y={p.corners[0][1] - 8 * px} font-size={14 * px} stroke-width={3 * px}>{m.id}</text>
                {/snippet}
              </PhotoCrop>
              <p>{cornerLine(p)}</p>
            </li>
          {/each}
        </ul>
      </details>
    {/each}
  {/if}
</div>

<style>
  .sheet { display: grid; gap: var(--sp-2); margin-bottom: var(--sp-3); font-family: var(--ui); font-size: var(--fs-md); }
  h4 { margin: 0; font-size: var(--fs-md); font-weight: 600; }
  p { margin: 0; max-width: 64ch; overflow-wrap: anywhere; }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
  ul { margin: 0; padding-left: var(--sp-4); }
  summary { cursor: pointer; }
  .grid { list-style: none; padding: 0; margin-top: var(--sp-2); display: grid; grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr)); gap: var(--sp-3); }
  .grid li { display: grid; gap: var(--sp-1); align-content: start; font-size: var(--fs-sm); }
  .name { color: var(--text-dim); }
  polygon { fill: none; vector-effect: non-scaling-stroke; }
  .edge { stroke: #000; stroke-width: 4.5; stroke-opacity: .7; }
  .quad { stroke: #3dff8b; stroke-width: 2; }
  circle { fill: #3dff8b; }
  text { fill: #3dff8b; stroke: #000; paint-order: stroke; font-weight: 700; }
</style>
