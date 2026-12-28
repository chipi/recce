<script lang="ts">
  // Whether a server places tasks by its nodes' speed; its owner sets it.
  import { onMount } from 'svelte';
  import { api } from './api.ts';
  import { SCORES_HELP, scoresRefused } from './servers.ts';

  /** `scope`: said first where the setting stands among one node's facts. */
  let { server, scope }: { server: string; scope?: string } = $props();
  let on = $state<boolean | undefined>(undefined);
  let note = $state('');
  let failed = $state('');
  let busy = $state(false);

  onMount(async () => {
    try {
      on = (await api.nodeScores(server)).on;
    } catch (e) {
      // A server from before the setting has no such route.
      if ((e as { status?: number }).status !== 404) failed = `The node setting did not load: ${(e as Error).message}`;
    }
  });

  async function flip() {
    const asked = !on;
    busy = true;
    failed = '';
    note = '';
    try {
      on = (await api.setNodeScores(server, asked)).on;
      note = scoresRefused(asked, on);
    } catch (e) {
      failed = `The node setting was not saved: ${(e as Error).message}`;
    } finally {
      busy = false;
    }
  }
</script>

{#if on !== undefined}
  <div class="scores">
    {#if scope}<p class="note">{scope}</p>{/if}
    <span>Give tasks to the fastest node</span>
    <button class="btn" role="switch" aria-checked={on} aria-label="Give tasks to the fastest node" disabled={busy} onclick={flip}>{on ? 'ON' : 'OFF'}</button>
    <p class="note">{on ? SCORES_HELP.on : SCORES_HELP.off}</p>
    {#if note}<p class="warn" role="status">{note}</p>{/if}
  </div>
{/if}
{#if failed}<p class="err" role="alert">{failed}</p>{/if}

<style>
  .scores { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: var(--sp-1) var(--sp-3); }
  .btn { height: 36px; min-width: 64px; }
  .btn[aria-checked='true'] { border-color: var(--accent); background: var(--accent-soft); }
  .note, .warn { grid-column: 1 / -1; font-size: var(--fs-sm); margin: 0; }
  .note { color: var(--text-dim); }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); margin: 0; }
</style>
