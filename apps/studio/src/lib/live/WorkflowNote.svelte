<script lang="ts">
  // A newer version of the project's workflow is offered, never applied: a full pass follows by hand.
  import { api } from '../api.ts';
  import type { ProjectInfo } from '../projectContext.svelte.ts';
  import Banner from '../ui/Banner.svelte';

  let { info }: { info: ProjectInfo } = $props();
  const workflow = $derived(info.detail?.workflow ?? null);
  let busy = $state(false);
  let error = $state('');

  async function move(id: string, version: number) {
    busy = true;
    error = '';
    try {
      await api.editProject(info.id, { workflow: { id, version } });
      await info.reload();
    } catch (e) {
      error = `The version was not changed: ${(e as Error).message}`;
    } finally {
      busy = false;
    }
  }
</script>

{#if workflow && workflow.latest_version > workflow.version}
  <section class="sec">
    <p class="note">Workflow <b>{workflow.name}</b> has version {workflow.latest_version}; this project {info.detail?.has_full_pass ? 'ran' : 'is on'} version {workflow.version}.</p>
    <button class="btn small" disabled={busy} onclick={() => move(workflow.id, workflow.latest_version)}>Use version {workflow.latest_version}</button>
    {#if error}<Banner ondismiss={() => (error = '')}>{error}</Banner>{/if}
  </section>
{/if}

<style>
  .sec { display: grid; gap: var(--sp-2); justify-items: start; }
</style>
