<script lang="ts">
  // The owner's say over the queue: the window fair shares are counted over, and hours when the
  // nodes are the owner's alone.
  import { onMount } from 'svelte';
  import { usageApi } from './usageApi.ts';
  import Segmented from './ui/Segmented.svelte';

  let { server }: { server: string } = $props();

  const ways = [
    { id: 'shared', label: 'Always shared' },
    { id: 'hours', label: "Owner's hours" }
  ];
  let loaded = $state(false);
  let way = $state('shared');
  let window = $state(24);
  let from = $state('18:00');
  let to = $state('23:00');
  let busy = $state(false);
  let saved = $state(false);
  let failed = $state('');

  onMount(async () => {
    try {
      const s = await usageApi.queueSettings(server);
      window = s.window_hours;
      if (s.owner_hours) ((way = 'hours'), ({ from, to } = s.owner_hours));
      loaded = true;
    } catch (e) {
      failed = (e as Error).message;
    }
  });

  async function save(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    failed = '';
    saved = false;
    try {
      await usageApi.setQueueSettings(server, { window_hours: window, owner_hours: way === 'hours' ? { from, to } : null });
      saved = true;
    } catch (err) {
      failed = (err as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<section aria-label="Queue settings">
  {#if loaded}
    <form onsubmit={save} oninput={() => (saved = false)}>
      <label class="field window" title="The member who used the least time in this window goes next">Fair-share window, hours
        <input class="input" type="number" min="1" max="720" step="1" required bind:value={window} />
      </label>
      <div class="way"><Segmented label="Who the nodes are for" options={ways} value={way} onchange={(id) => ((way = id), (saved = false))} /></div>
      {#if way === 'hours'}
        <label class="field">From<input class="input" type="time" required bind:value={from} /></label>
        <label class="field">To<input class="input" type="time" required bind:value={to} /></label>
      {/if}
      <button class="btn primary" type="submit" disabled={busy}>{saved ? 'Saved' : 'Save'}</button>
    </form>
    {#if way === 'hours'}<p class="note">In these hours, on the server's clock, members' tasks wait.</p>{/if}
  {/if}
  {#if failed}<p class="note err" role="alert">{failed}</p>{/if}
</section>

<style>
  section { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); padding: var(--sp-4); background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); min-width: 0; }
  form { display: flex; flex-wrap: wrap; align-items: end; gap: var(--sp-3); }
  .window .input { width: 8rem; }
  .way { flex: 0 1 18rem; min-width: min(100%, 15rem); }
  .input, form .btn { height: 36px; }
  .note { color: var(--text-dim); font-size: var(--fs-sm); margin: 0; }
  .err { color: var(--error-ink); }
</style>
