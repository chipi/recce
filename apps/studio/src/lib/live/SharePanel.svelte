<script lang="ts">
  // A quick anonymous share from the live view; choosing and revoking is on the Shares page.
  import { api } from '../api.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import Panel from '../ui/Panel.svelte';
  import Icon from '../Icon.svelte';
  import ShareNetwork from 'phosphor-svelte/lib/ShareNetworkIcon';
  import Copy from 'phosphor-svelte/lib/CopyIcon';
  import Check from 'phosphor-svelte/lib/CheckIcon';

  let { store }: { store: ProjectStore } = $props();
  let url = $state('');
  let error = $state('');
  let busy = $state(false);
  let copied = $state(false);

  export async function make() {
    error = '';
    busy = true;
    try {
      url = (await api.share(store.id)).url;
    } catch (err) {
      error = `No share link: ${(err as Error).message}`;
    } finally {
      busy = false;
    }
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      copied = true;
      setTimeout(() => (copied = false), 1500);
    } catch {
      /* clipboard refused: the link stays selectable */
    }
  }
</script>

<Panel title="Share">
  {#if url}
    <div class="share">
      <a class="mono url" href={url} target="_blank" rel="noreferrer">{url}</a>
      <button class="iconbtn" onclick={copy} aria-label="Copy the link" title="Copy"><Icon of={copied ? Check : Copy} on={copied} /></button>
    </div>
    <p class="note">Anyone with the link sees the model and its About card.</p>
  {:else}
    <p class="note first">A share needs a finished full pass: it publishes that mesh and its About card on the Recce server.</p>
    <div class="acts"><button class="btn" onclick={make} disabled={busy || !store.fullMeshPath}><Icon of={ShareNetwork} />Make a share link</button></div>
  {/if}
  {#if error}<p class="note err">{error}</p>{/if}
  <p class="note"><a href={`/projects/${store.id}/shares`}>Every share of this project</a></p>
</Panel>

<style>
  .share { display: flex; gap: var(--sp-2); align-items: center; margin-bottom: var(--sp-2); }
  .url { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .note.first { margin-bottom: var(--sp-3); }
  .note { margin-top: var(--sp-2); }
  .acts { display: flex; }
  .acts .btn { flex: 1; }
</style>
