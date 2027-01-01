<script lang="ts">
  // "The numbers": every distance and shape in one table.
  import Icon from '../Icon.svelte';
  import Eye from 'phosphor-svelte/lib/EyeIcon';
  import EyeSlash from 'phosphor-svelte/lib/EyeSlashIcon';
  import Trash from 'phosphor-svelte/lib/TrashIcon';
  import Down from 'phosphor-svelte/lib/DownloadSimpleIcon';
  import { api } from '../api.ts';
  import { formatMetres, formatUnits, lengthNote } from '../measure.ts';
  import { elsewhere, plusOfLength, tableRow } from '../shapeCard.ts';
  import { inFrame } from '../shapeDrawing.ts';
  import type { Measurer } from '../measurer.svelte.ts';

  let { measurer, onfly }: { measurer: Measurer; onfly: (id: string) => void } = $props();

  const rows = $derived([
    ...measurer.distances.map((m) => {
      const figure = m.length_m === null ? formatUnits(m.length_units) : formatMetres(m.length_m);
      const plus = m.length_m === null ? '' : plusOfLength(m.length_m, m.uncertainty_m);
      return { id: m.id, shape: false, name: m.name, visible: m.visible, away: elsewhere(m, measurer.shown), reconstruction: m.reconstruction, what: 'Length', figure, plus };
    }),
    ...measurer.measured.map((s) => ({ id: s.id, shape: true, name: s.name, visible: s.visible, away: elsewhere(s, measurer.shown) || (inFrame(s, measurer.on) ? '' : 'on the other model'), reconstruction: s.reconstruction, ...tableRow(s) }))
  ]);
  const may = $derived(measurer.owner === true);

  async function download() {
    measurer.error = '';
    try {
      const url = URL.createObjectURL(await api.measurementsCsv(measurer.store.id));
      const a = document.createElement('a');
      a.href = url;
      a.download = 'measurements.csv';
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (e) {
      measurer.error = `The table did not download: ${(e as Error).message}`;
    }
  }
</script>

<div class="numbers">
  {#if rows.length}
    <table>
      <thead>
        <tr>
          {#if may}<th scope="col"><span class="sr">Shown</span></th>{/if}
          <th scope="col">Name</th>
          <th scope="col" class="what">What</th>
          <th scope="col">Figure</th>
          <th scope="col" class="plus">±</th>
          {#if may}<th scope="col"><span class="sr">Delete</span></th>{/if}
        </tr>
      </thead>
      <tbody>
        {#each rows as r (r.id)}
          {const here = $derived(!!measurer.shown && (!r.reconstruction || r.reconstruction === measurer.shown))}
          <tr class={[measurer.selected === r.id && 'on']} onclick={(e) => !(e.target as Element).closest('input, button') && onfly(r.id)}>
            {#if may}
              <td class="icon"><button class="iconbtn" disabled={!here} onclick={() => measurer.show(r.id, r.shape, !r.visible)} aria-label="{r.visible ? 'Hide' : 'Show'} {r.name}" aria-pressed={!r.visible} title={r.visible ? 'Hide' : 'Show'}><Icon of={r.visible ? Eye : EyeSlash} /></button></td>
            {/if}
            <td class="name">
              {#if may}
                <input value={r.name} maxlength="100" aria-label="Name of {r.name}" onfocus={() => measurer.select(r.id)} onchange={(e) => measurer.rename(r.id, r.shape, e.currentTarget.value)} />
              {:else}<span>{r.name}</span>{/if}
              {#if r.away}<small>{r.away}</small>{/if}
            </td>
            <td class="what">{r.what}</td>
            <td class="figure"><button onclick={() => onfly(r.id)} aria-label="Show {r.name}: {r.figure}">{r.figure}</button></td>
            <td class="plus">{r.plus}</td>
            {#if may}
              <td class="icon"><button class="iconbtn" onclick={() => measurer.remove(r.id, r.shape, r.name)} aria-label="Delete {r.name}" title="Delete"><Icon of={Trash} /></button></td>
            {/if}
          </tr>
        {/each}
      </tbody>
    </table>
    {#if lengthNote(measurer.distances, measurer.store.scale)}<p class="note">Lengths: {lengthNote(measurer.distances, measurer.store.scale)}</p>{/if}
    {#if may}<button class="download" onclick={download}><Icon of={Down} />Download the table</button>{/if}
  {:else}
    <p class="note">Nothing is measured yet.</p>
  {/if}
</div>

<style>
  .numbers { display: grid; gap: var(--sp-2); justify-items: start; min-width: 0; }
  table { width: 100%; border-collapse: collapse; font-size: var(--fs-lg); }
  th { text-align: left; font-weight: 500; color: var(--text-faint); font-size: var(--fs-sm); padding: 0 var(--sp-2) var(--sp-1); }
  td { border-top: 1px solid var(--border); padding: 0 var(--sp-2); height: 48px; vertical-align: middle; }
  tbody tr { cursor: pointer; }
  tbody tr:hover { background: var(--bg-hover); }
  tr.on { background: var(--accent-soft); }
  .icon { width: 44px; padding: 0; }
  .icon button { width: 44px; height: 44px; }
  .name { width: 40%; }
  input { width: 100%; min-width: 0; height: 44px; font: inherit; color: var(--text); background: transparent; border: 1px solid transparent; border-radius: var(--r-2); padding: 0 var(--sp-2); margin-left: calc(-1 * var(--sp-2)); text-overflow: ellipsis; }
  input:hover, input:focus { border-color: var(--border-strong); background: var(--bg-field); }
  small { display: block; color: var(--text-faint); }
  .figure button { font: inherit; font-weight: 600; font-variant-numeric: tabular-nums; color: var(--text); background: none; border: 0; padding: 0; min-height: 44px; min-width: 44px; cursor: pointer; text-align: left; }
  .plus { color: var(--text-dim); white-space: nowrap; font-variant-numeric: tabular-nums; }
  .what { color: var(--text-dim); }
  button:focus-visible { outline: 3px solid var(--accent-ink); outline-offset: 1px; }
  .note { margin: 0; color: var(--text-dim); font-size: var(--fs-md); max-width: 72ch; }
  .download { display: inline-flex; align-items: center; gap: var(--sp-2); font: inherit; min-height: 44px; padding: 0 var(--sp-4); border-radius: var(--r-3); background: var(--bg-hover); color: var(--text); border: 1px solid var(--border); cursor: pointer; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  @media (max-width: 760px) {
    table { font-size: var(--fs-md); }
    .what, .plus { display: none; }
    td, th { padding-left: var(--sp-1); padding-right: var(--sp-1); }
  }
</style>
