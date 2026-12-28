<script lang="ts">
  // The Studio's "Rented render nodes" setting: off until asked for.
  import { onMount } from 'svelte';
  import { api } from './api.ts';
  import Panel from './ui/Panel.svelte';

  let on = $state<boolean | undefined>(undefined);
  let failed = $state('');
  let busy = $state(false);

  onMount(async () => {
    try {
      on = (await api.studioSettings()).rented_nodes;
    } catch (e) {
      // A Studio from before the setting has no such route.
      if ((e as { status?: number }).status !== 404) failed = `The setting did not load: ${(e as Error).message}`;
    }
  });

  async function flip() {
    busy = true;
    failed = '';
    try {
      on = (await api.setStudioSettings({ rented_nodes: !on })).rented_nodes;
    } catch (e) {
      failed = `The setting was not saved: ${(e as Error).message}`;
    } finally {
      busy = false;
    }
  }
</script>

{#if on !== undefined || failed}
  <Panel title="Render nodes">
    {#if on !== undefined}
      <div class="opt">
        <span>Rented render nodes</span>
        <button class="btn" role="switch" aria-checked={on} aria-label="Rented render nodes" disabled={busy} onclick={flip}>{on ? 'ON' : 'OFF'}</button>
      </div>
      <p class="note">Switched on, the Render nodes page shows where nodes come from, as pools: today only your paired ones. Cloud accounts and GPU rental services are not built yet. Switching it on rents nothing and charges nothing.</p>
    {/if}
    {#if failed}<p class="note err" role="alert">{failed}</p>{/if}
  </Panel>
{/if}

<style>
  .opt { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); }
  .btn { height: 36px; min-width: 64px; }
  .btn[aria-checked='true'] { border-color: var(--accent); background: var(--accent-soft); }
  .note { margin: 0; }
  .err { color: var(--error-ink); }
</style>
