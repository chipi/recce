<script lang="ts">
  // The measurements of the project and where the model's size comes from (beside the layers).
  import { formatMetres, lengthText, type Measurement } from '../measure.ts';
  import type { Measurer } from '../measurer.svelte.ts';
  import Panel from '../ui/Panel.svelte';
  import Segmented from '../ui/Segmented.svelte';
  import Icon from '../Icon.svelte';
  import Eye from 'phosphor-svelte/lib/EyeIcon';
  import EyeSlash from 'phosphor-svelte/lib/EyeSlashIcon';
  import Trash from 'phosphor-svelte/lib/TrashIcon';
  import Ruler from 'phosphor-svelte/lib/RulerIcon';

  let { measurer, onframe }: { measurer: Measurer; onframe: (m: Measurement) => void } = $props();
  const scale = $derived(measurer.store.scale);
  const own = $derived(scale?.model_state === 'metric-from-priors' ? "Phone's" : scale?.model_state === 'from-markers' ? "Markers'" : "Model's");
  const percent = (x: number) => `${(x * 100).toFixed(1)}%`;
  let doomed = $state('');
</script>

<Panel title="Measurements" meta={measurer.list.length ? String(measurer.list.length) : ''}>
  {#each measurer.list as m (m.id)}
    {const said = $derived(lengthText(m))}
    {const here = $derived(m.reconstruction === measurer.shown)}
    <div class={['item', measurer.selected === m.id && 'on']}>
      <div class="top">
        <input
          class="name"
          value={m.name}
          maxlength="100"
          aria-label="Name of {m.name}"
          onfocus={() => (measurer.selected = m.id)}
          onchange={(e) => measurer.rename(m, e.currentTarget.value)}
        />
        <button class={['length', 'mono', !said.known && 'faint']} onclick={() => onframe(m)} title={here ? 'Show it in the view' : 'On an earlier model'}>{said.text}</button>
      </div>
      <div class="acts">
        {#if !here}<span class="faint earlier">on an earlier model</span>{/if}
        <span class="grow"></span>
        {#if here}
          <button class="iconbtn" onclick={() => measurer.sizeFrom(m)} title="Set the size from this…" aria-label="Set the size from {m.name}"><Icon of={Ruler} /></button>
          <button class="iconbtn" onclick={() => measurer.show(m, !m.visible)} title={m.visible ? 'Hide' : 'Show'} aria-label="{m.visible ? 'Hide' : 'Show'} {m.name}" aria-pressed={!m.visible}><Icon of={m.visible ? Eye : EyeSlash} /></button>
        {/if}
        {#if doomed === m.id}
          <button class="btn small" onclick={() => (doomed = '')}>Keep</button>
          <button class="btn small danger" onclick={(e) => e.detail < 2 && measurer.remove(m)}>Delete</button>
        {:else}
          <button class="iconbtn" onclick={() => (doomed = m.id)} title="Delete…" aria-label="Delete {m.name}"><Icon of={Trash} /></button>
        {/if}
      </div>
    </div>
  {:else}
    <p class="note">None yet. Press M, then pick two points on the model.</p>
  {/each}
  {#if measurer.error && !measurer.form}<p class="note err">{measurer.error}</p>{/if}
</Panel>

{#if scale}
  <Panel title="Size" meta={scale.factor === null ? 'unknown' : scale.uncertainty === null ? '' : `± ${percent(scale.uncertainty)}`}>
    <p class="note">{scale.statement}</p>
    {#if scale.trust}
      <div class="trust">
        <Segmented
          label="Which scale to use"
          value={scale.trust}
          options={[
            { id: 'model', label: `${own} scale`, title: "Keep the model's own scale; the distances check it" },
            { id: 'reference', label: 'Your distance', title: 'Size the model from the distances you gave' }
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
        <span class="faint mono">± {percent(r.uncertainty)}</span>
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
  .item { display: grid; gap: var(--sp-1); margin: 0 calc(var(--sp-2) * -1); padding: var(--sp-2); border-radius: var(--r-2); }
  .item.on { background: var(--accent-soft); }
  .top { display: flex; gap: var(--sp-2); align-items: center; min-width: 0; }
  .name { flex: 1; min-width: 0; border: 1px solid transparent; background: transparent; border-radius: var(--r-1); padding: 2px var(--sp-1); margin-left: calc(var(--sp-1) * -1); text-overflow: ellipsis; }
  .name:hover, .name:focus { border-color: var(--border-strong); background: var(--bg-field); }
  .length { border: 0; background: transparent; cursor: pointer; padding: 0; white-space: nowrap; }
  .acts { display: flex; gap: var(--sp-1); align-items: center; }
  .grow { flex: 1; }
  .earlier { font-size: var(--fs-sm); }
  .trust { margin-top: var(--sp-3); }
  .note + .note, .note + .btn, .trust + .note { margin-top: var(--sp-3); }
  .ref { display: flex; gap: var(--sp-2); align-items: center; margin-top: var(--sp-2); min-width: 0; }
  .said { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: var(--fs-sm); }
  .danger { color: var(--error-ink); }
</style>
