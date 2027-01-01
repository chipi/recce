<script lang="ts">
  // Where the model's size comes from (beside the layers). What was measured is listed under the model.
  import { formatMetres, ownScale, plusMinus, sizeMeta, trustWords } from '../measure.ts';
  import type { Measurer } from '../measurer.svelte.ts';
  import Panel from '../ui/Panel.svelte';
  import Segmented from '../ui/Segmented.svelte';
  import Icon from '../Icon.svelte';
  import Trash from 'phosphor-svelte/lib/TrashIcon';
  import Ruler from 'phosphor-svelte/lib/RulerIcon';

  let { measurer }: { measurer: Measurer } = $props();
  const scale = $derived(measurer.store.scale);
  const own = $derived(ownScale(scale));
  const given = $derived(trustWords(scale));
  let doomed = $state('');
</script>

{#if scale}
  <Panel title="Size" meta={sizeMeta(scale)}>
    <p class="note">{scale.statement}</p>
    {#if scale.trust}
      <div class="trust">
        <Segmented
          label="Which scale to use"
          value={scale.trust}
          options={[
            { id: 'model', label: `${own} scale`, title: given.check },
            { id: 'reference', label: given.label, title: given.title }
          ]}
          onchange={(id) => measurer.trust(id as 'model' | 'reference')}
        />
      </div>
    {/if}
    {#if scale.earlier}
      <p class="note">Apply your reference distance ({scale.earlier.typed ?? formatMetres(scale.earlier.distance_m)}{scale.earlier.note ? `, ${scale.earlier.note}` : ''}) to this model? Its frame is new, so pick the same two points again.</p>
      <button class="btn" onclick={() => measurer.giveAgain()} disabled={!measurer.available}><Icon of={Ruler} />Pick the two points</button>
    {/if}
    {#each measurer.references.filter((r) => r.reconstruction === scale.reconstruction) as r (r.id)}
      <div class="ref">
        <span class="mono">{r.typed ?? formatMetres(r.distance_m)}</span>
        <span class="faint said" title={r.note ?? ''}>{r.note ?? ''}</span>
        <span class="faint mono">{plusMinus(r.uncertainty)}</span>
        {#if doomed === r.id}
          <button class="btn small" onclick={() => (doomed = '')}>Keep</button>
          <button class="btn small danger" onclick={(e) => e.detail < 2 && measurer.removeReference(r)}>Remove</button>
        {:else}
          <button class="iconbtn" onclick={() => (doomed = r.id)} title="Remove this distance…" aria-label="Remove the distance {r.typed}"><Icon of={Trash} /></button>
        {/if}
      </div>
    {/each}
  </Panel>
{/if}

<style>
  .trust { margin-top: var(--sp-3); }
  .note + .note, .note + .btn, .trust + .note { margin-top: var(--sp-3); }
  .ref { display: flex; gap: var(--sp-2); align-items: center; margin-top: var(--sp-2); min-width: 0; }
  .said { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: var(--fs-sm); }
  .danger { color: var(--error-ink); }
</style>
