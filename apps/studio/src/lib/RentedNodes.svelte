<script lang="ts">
  // The Studio's "Rented render nodes" setting: off until asked for.
  import Switch from './ui/Switch.svelte';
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
        <Switch {on} label="Rented render nodes" disabled={busy} onflip={flip} />
      </div>
      <p class="note">Switched on, the Render nodes page shows where nodes come from, as pools: today only your paired ones. Cloud accounts and GPU rental services are not built yet. Switching it on rents nothing and charges nothing.</p>
    {/if}
    {#if failed}<p class="note err" role="alert">{failed}</p>{/if}
  </Panel>
{/if}

<style>
  .opt { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); }
  .note { margin: 0; }
  .err { color: var(--error-ink); }
</style>
