<script lang="ts">
  // All runs, then each: its count, its files and a way to delete it.
  import { count, type LibraryRun } from '../library.ts';
  import type { InventoryCounts } from '../inventory.ts';
  import { when } from '../stats.ts';
  import { PROTECTED_HINT } from '../projects.ts';
  import InventoryLine from '../InventoryLine.svelte';
  import Icon from '../Icon.svelte';
  import Check from 'phosphor-svelte/lib/CheckIcon';
  import Trash from 'phosphor-svelte/lib/TrashIcon';
  import Dots from 'phosphor-svelte/lib/DotsThreeIcon';

  let {
    runs,
    value,
    inventories,
    onpick,
    ondelete,
    locked = false
  }: { runs: LibraryRun[]; value: string | null; inventories: Map<string, InventoryCounts>; onpick: (run: string | null) => void; ondelete: (run: LibraryRun) => void; locked?: boolean } = $props();
  let more = $state<string | null>(null);
  const total = $derived(runs.reduce((n, r) => n + r.photos, 0));
</script>

<ul>
  <li>
    <button type="button" class="pick" aria-pressed={value === null} onclick={() => onpick(null)}>
      <span class="tick">{#if value === null}<Icon of={Check} />{/if}</span><span class="name">All runs</span><span class="mono">{count(total)}</span>
    </button>
    <span class="gap"></span>
  </li>
  {#each runs as r (r.run_id)}
    {const inv = $derived(inventories.get(r.run_id))}
    <li>
      <button type="button" class="pick" aria-pressed={value === r.run_id} onclick={() => onpick(r.run_id)}>
        <span class="tick">{#if value === r.run_id}<Icon of={Check} />{/if}</span>
        <span class="name">{r.label}{#if r.started_at}<small class="faint">{when(r.started_at)}</small>{/if}</span>
        <span class="mono">{count(r.photos)}</span>
        {#if inv}<span class="inv"><InventoryLine counts={inv} /></span>{/if}
      </button>
      <button type="button" class="iconbtn" aria-label="More for {r.label}" title="More" aria-expanded={more === r.run_id} onclick={() => (more = more === r.run_id ? null : r.run_id)}><Icon of={Dots} /></button>
      {#if more === r.run_id}
        <button type="button" class="btn small del" disabled={locked} title={locked ? PROTECTED_HINT : undefined} onclick={() => ((more = null), ondelete(r))}><Icon of={Trash} />Delete this run…</button>
        {#if locked}<p class="why">{PROTECTED_HINT}</p>{/if}
      {/if}
    </li>
  {/each}
</ul>

<style>
  ul { list-style: none; margin: 0; padding: 0; min-width: min(300px, 100%); }
  li { display: grid; grid-template-columns: minmax(0, 1fr) 28px; align-items: center; gap: var(--sp-1); }
  .pick { display: grid; grid-template-columns: 16px minmax(0, 1fr) auto; align-items: center; gap: 0 var(--sp-2); min-height: 36px; padding: var(--sp-1) var(--sp-2); border: 0; border-radius: var(--r-2); background: transparent; color: var(--text); text-align: left; cursor: pointer; }
  .pick:hover { background: var(--bg-hover); }
  .name { display: grid; overflow-wrap: anywhere; }
  .inv { grid-column: 2 / -1; }
  .gap { width: 28px; }
  .why { grid-column: 1 / -1; justify-self: end; margin: 0 0 var(--sp-1); font-size: var(--fs-xs); color: var(--text-dim); }
  .del { grid-column: 1 / -1; justify-self: end; color: var(--error-ink); margin: 0 0 var(--sp-1); }
</style>
