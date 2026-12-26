<script lang="ts">
  // The project's trash: each delete as a batch, to put back or to remove for good.
  import { onMount } from 'svelte';
  import { api } from '../api.ts';
  import { count, formatBytes, type TrashBatch } from '../library.ts';
  import { plain } from '../errors.ts';
  import { when } from '../stats.ts';
  import { PROTECTED_HINT } from '../projects.ts';
  import Icon from '../Icon.svelte';
  import Undo from 'phosphor-svelte/lib/ArrowUUpLeftIcon';
  import Trash from 'phosphor-svelte/lib/TrashIcon';

  let { project, onchange, locked = false }: { project: string; onchange: () => void; locked?: boolean } = $props();
  let batches = $state.raw<TrashBatch[] | null>(null);
  let error = $state('');
  let sure = $state<string | null>(null);
  let busy = $state(false);

  async function load() {
    try {
      batches = (await api.trash(project)).batches;
    } catch (e) {
      error = plain(e);
    }
  }
  onMount(() => void load());

  async function act(work: () => Promise<void>) {
    busy = true;
    error = '';
    try {
      await work();
      onchange();
    } catch (e) {
      error = plain(e);
    }
    sure = null;
    busy = false;
    await load();
  }
</script>

{#if error}<p class="note err" role="alert">{error}</p>{/if}
{#if batches && !batches.length}
  <p class="note">The trash is empty.</p>
{:else if !batches && !error}
  <p class="note" role="status">Loading…</p>
{/if}
{#if locked && batches?.length}<p class="note">{PROTECTED_HINT}</p>{/if}
<ul>
  {#each batches ?? [] as b (b.id)}
    <li>
      <span><b>{when(b.at)}</b><span class="note">{count(b.photos)} {b.photos === 1 ? 'photograph' : 'photographs'} · {formatBytes(b.bytes)}</span></span>
      {#if sure === b.id}
        <span class="acts">
          <button type="button" class="btn small" onclick={() => (sure = null)}>Cancel</button>
          <button type="button" class="btn small danger" disabled={busy} onclick={(e) => e.detail < 2 && act(() => api.deleteTrash(project, b.id))}>Free {formatBytes(b.bytes)} for good</button>
        </span>
      {:else}
        <span class="acts">
          <button type="button" class="btn small" disabled={busy} onclick={() => act(() => api.restoreTrash(project, b.id))}><Icon of={Undo} />Put back</button>
          <button type="button" class="btn small danger" disabled={busy || locked} title={locked ? PROTECTED_HINT : undefined} onclick={() => (sure = b.id)}><Icon of={Trash} />Delete for good</button>
        </span>
      {/if}
    </li>
  {/each}
</ul>

<style>
  ul { list-style: none; margin: 0; padding: 0; display: grid; max-height: 50dvh; overflow: auto; }
  li { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: var(--sp-2); padding: var(--sp-2) 0; border-top: 1px solid var(--border); }
  li > span:first-child { display: grid; }
  .acts { display: flex; gap: var(--sp-2); }
  .danger { color: var(--error-ink); }
</style>
