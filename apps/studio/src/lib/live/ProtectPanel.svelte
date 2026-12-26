<script lang="ts">
  // The project's protection switch (owner, 2026-12-26): on, nothing of it is deleted by one action.
  import { api } from '../api.ts';
  import { plain } from '../errors.ts';
  import type { ProjectInfo } from '../projectContext.svelte.ts';
  import Panel from '../ui/Panel.svelte';

  let { info }: { info: ProjectInfo } = $props();
  let busy = $state(false);
  let error = $state('');

  async function set(box: HTMLInputElement) {
    busy = true;
    error = '';
    try {
      await api.editProject(info.id, { protected: box.checked });
      await info.reload();
    } catch (e) {
      error = `The protection was not changed: ${plain(e)}`;
      box.checked = !box.checked;
    }
    busy = false;
  }
</script>

{#if info.detail}
  <Panel title="Protection">
    <label class="switch"><input type="checkbox" role="switch" checked={!!info.detail.protected} disabled={busy} onchange={(e) => set(e.currentTarget)} />Protect this project</label>
    <p class="note">While on, the project, its runs, its photographs and its trash cannot be deleted.</p>
    {#if error}<p class="note err" role="alert">{error}</p>{/if}
  </Panel>
{/if}

<style>
  .switch { display: flex; gap: var(--sp-2); align-items: center; margin-bottom: var(--sp-2); }
</style>
