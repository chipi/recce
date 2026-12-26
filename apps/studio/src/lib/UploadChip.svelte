<script lang="ts">
  // The send from this computer, wherever the person is: how far it is, a way to it, and Cancel.
  import { page } from '$app/state';
  import { job, sending } from './uploads.svelte.ts';
  import Icon from './Icon.svelte';
  import UploadSimple from 'phosphor-svelte/lib/UploadSimpleIcon';
  import X from 'phosphor-svelte/lib/XIcon';

  const sent = $derived(sending());
  const href = $derived(`/projects/${sent.projectId}/import`);
  // Its own page says all this, and more.
  const shown = $derived(sent.phase !== 'idle' && page.url.pathname !== href);
  const words = $derived(
    sent.phase === 'sending'
      ? `${sent.progress.sent} of ${sent.items.length} sent to “${sent.name}”`
      : sent.phase === 'finishing'
        ? `The Studio is taking them into “${sent.name}”`
        : sent.phase === 'stopped'
          ? `The send to “${sent.name}” stopped`
          : `Sent to “${sent.name}”`
  );
  let asking = $state(false);
</script>

{#if shown}
  <aside class="chip-send" aria-label="Photographs being sent">
    <Icon of={UploadSimple} />
    <span role="status">{asking ? 'Stop the send? What has arrived is removed.' : words}</span>
    {#if asking}
      <button class="btn small" onclick={() => (asking = false)}>Keep sending</button>
      <button class="btn small" onclick={() => ((asking = false), job.cancel())}>Stop</button>
    {:else}
      <a class="btn small" {href}>Open</a>
      {#if sent.phase === 'sending' || sent.phase === 'stopped'}
        <button class="btn small" onclick={() => (asking = true)}>Cancel</button>
      {:else if sent.phase === 'done'}
        <button class="iconbtn" aria-label="Dismiss" onclick={() => job.forget()}><Icon of={X} /></button>
      {/if}
    {/if}
  </aside>
{/if}

<style>
  .chip-send {
    position: fixed; right: var(--sp-4); bottom: var(--sp-4); z-index: 15; max-width: min(460px, calc(100vw - 32px));
    display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); padding: var(--sp-2) var(--sp-3);
    background: var(--bg-raised); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop);
  }
  .chip-send span { min-width: 0; overflow-wrap: anywhere; }
  .chip-send a:hover { text-decoration: none; }
</style>
