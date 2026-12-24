<script lang="ts">
  // A job's files: the counts, and the ones left out with why.
  import { api, type JobState } from './api.ts';
  import type { Inventory, InventoryItem } from './inventory.ts';
  import { plain } from './errors.ts';
  import InventoryLine from './InventoryLine.svelte';

  let { project, job, state: jobState }: { project: string; job: string; state: JobState } = $props();
  let counts = $state.raw<Inventory | null>(null);
  let omitted = $state.raw<InventoryItem[] | null>(null);
  let open = $state(false);
  let error = $state('');

  // Asked again when the job moves on. A Studio without the route shows nothing.
  $effect(() => {
    void jobState;
    const ctl = new AbortController();
    api.jobInventory(project, job, false, ctl.signal).then((c) => (counts = c), () => undefined);
    return () => ctl.abort();
  });

  async function show() {
    open = !open;
    if (!open) return;
    error = '';
    try {
      const got = await api.jobInventory(project, job, true);
      omitted = (got.items ?? []).filter((i) => i.status === 'omitted');
    } catch (e) {
      error = plain(e);
    }
  }
</script>

{#if counts?.declared}
  <div class="files">
    <!-- Left out has its own button, which opens the list. -->
    <InventoryLine counts={{ ...counts, omitted: 0 }} />
    {#if counts.omitted}
      <button type="button" class="btn small" aria-expanded={open} onclick={show}>{counts.omitted.toLocaleString('en-US')} left out</button>
    {/if}
  </div>
  {#if open}
    {#if error}<p class="note err">{error}</p>{/if}
    <ul class="out">
      {#each omitted ?? [] as i, n (n)}<li><span class="mono">{i.id}</span><span class="note">{i.reason ?? 'no reason given'}</span></li>{/each}
    </ul>
  {/if}
{/if}

<style>
  .files { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-3); margin-top: var(--sp-3); }
  .out { list-style: none; margin: var(--sp-2) 0 0; padding: 0; display: grid; gap: var(--sp-1); max-height: 240px; overflow: auto; }
  .out li { display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-3); overflow-wrap: anywhere; }
</style>
