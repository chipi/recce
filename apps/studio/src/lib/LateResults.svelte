<script lang="ts">
  // How long a server takes a result from a node that was out of reach; its owner sets it.
  import { onMount } from 'svelte';
  import { careApi } from './careApi.ts';

  let { server }: { server: string } = $props();
  let hours = $state<number | undefined>(undefined);
  let draft = $state(24);
  let busy = $state(false);
  let failed = $state('');

  onMount(async () => {
    try {
      hours = draft = (await careApi.lateResults(server)).hours;
    } catch (e) {
      // A server from before the setting has no such route.
      if ((e as { status?: number }).status !== 404) failed = `The late-result setting did not load: ${(e as Error).message}`;
    }
  });

  async function save(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    failed = '';
    try {
      hours = draft = (await careApi.setLateResults(server, draft)).hours;
    } catch (err) {
      failed = `The setting was not saved: ${(err as Error).message}`;
    } finally {
      busy = false;
    }
  }
</script>

{#if hours !== undefined}
  <form onsubmit={save}>
    <label class="field">Take a late result for, hours
      <input class="input" type="number" min="1" max="336" step="1" required bind:value={draft} />
    </label>
    <button class="btn" type="submit" disabled={busy || draft === hours}>Save</button>
  </form>
  <p class="note">A node that lost touch may hand in its result this long after. A node keeps one for its own time, set on the Render nodes page.</p>
{/if}
{#if failed}<p class="err" role="alert">{failed}</p>{/if}

<style>
  form { display: flex; flex-wrap: wrap; align-items: end; gap: var(--sp-2); }
  .input { width: 8rem; }
  .btn { height: 36px; }
  .note { color: var(--text-dim); font-size: var(--fs-sm); margin: 0; }
  .err { color: var(--error-ink); margin: 0; }
</style>
