<script lang="ts">
  // The tested lengths as a table (ADR-0052): a row draws its length on the model.
  import { two, type Unit } from './checkPoints.ts';
  import { distance, lengthText, tested, type Lengths } from './size.ts';

  let { lengths, unit, index, onpick }: { lengths: Lengths | null; unit: Unit; index: number; onpick: (index: number) => void } = $props();
  const found = $derived(tested(lengths));
</script>

{#if found?.rows.length}
  <div class="lengths">
    <h4>Tested lengths</h4>
    <p class="note">Between surveyed points the model was not lined up on. Lengths share their ends, so they are not independent tests. {found.count > found.rows.length ? `Listed: the longest of ${two(found.count)}, and the worst.` : ''}</p>
    <div class="scroll">
      <table aria-label="Tested lengths">
        <thead><tr><th>From</th><th>To</th><th>On the model</th><th>On site</th><th>Off</th></tr></thead>
        <tbody>
          {#each found.rows as r, i (`${r.from} ${r.to}`)}
            <tr class={[i === ((index % found.rows.length) + found.rows.length) % found.rows.length && 'on']}>
              <td><button type="button" onclick={() => onpick(i)} aria-label="Draw the length from {r.from} to {r.to} on the model">{r.from}</button></td>
              <td>{r.to}</td>
              <td class="mono">{lengthText(r.model, unit, 3)}</td>
              <td class="mono">{lengthText(r.survey, unit, 3)}</td>
              <td class="mono">{distance(r.difference, unit, 'bar')}</td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  </div>
{/if}

<style>
  .lengths { display: grid; gap: var(--sp-2); font-size: var(--fs-md); }
  h4 { margin: 0; font-size: var(--fs-md); font-weight: 600; }
  p { margin: 0; max-width: 64ch; }
  .scroll { overflow: auto; max-height: 320px; }
  table { border-collapse: collapse; font-size: var(--fs-sm); }
  th, td { text-align: left; padding: var(--sp-1) var(--sp-4) var(--sp-1) 0; border-bottom: 1px solid var(--border); white-space: nowrap; }
  th { color: var(--text-dim); font-weight: 500; }
  tbody tr { cursor: pointer; }
  tr.on { background: var(--accent-soft); }
  button { border: 0; background: none; padding: 0; color: var(--accent-ink); text-decoration: underline; cursor: pointer; font-size: inherit; }
</style>
