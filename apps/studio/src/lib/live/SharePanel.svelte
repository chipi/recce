<script lang="ts">
  import CopyButton from '../CopyButton.svelte';
  // A quick anonymous share from the live view; choosing and revoking is on the Shares page.
  import { api } from '../api.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import Panel from '../ui/Panel.svelte';
  import Icon from '../Icon.svelte';
  import ProductIcon from '../ProductIcon.svelte';
  import ShareNetwork from 'phosphor-svelte/lib/ShareNetworkIcon';

  let { store }: { store: ProjectStore } = $props();
  let url = $state('');
  let error = $state('');
  let busy = $state(false);

  let who = $state('');
  const meshless = $derived(store.datasheet?.kind === 'full' && !store.fullMeshPath);
  export async function make() {
    error = '';
    busy = true;
    try {
      const made = await api.share(store.id);
      url = made.url;
      who = made.reach_words ?? '';
    } catch (err) {
      error = `No share link: ${(err as Error).message}`;
    } finally {
      busy = false;
    }
  }
</script>

<Panel title="Share">
  {#if url}
    <div class="share" data-copyscope>
      <a class="mono url" data-copy href={url} target="_blank" rel="noreferrer">{url}</a>
      <CopyButton text={url} label="Copy the link" />
    </div>
    <p class="note">{who || 'Anyone with the link sees the model and its About card.'}</p>
  {:else if meshless}
    <p class="note first">This full pass has no mesh to share: add a dense mesh to it first.</p>
  {:else}
    <p class="note first"><span class="of"><ProductIcon name="mesh" size={14} /></span>A share needs a finished full pass: it publishes that mesh and its About card on the Recce server.</p>
    <div class="acts"><button class="btn" onclick={make} disabled={busy || !store.fullMeshPath}><Icon of={ShareNetwork} />Make a share link</button></div>
  {/if}
  {#if error}<p class="note err">{error}</p>{/if}
  <p class="note"><a href={`/projects/${store.id}/shares`}>Every share of this project</a></p>
</Panel>

<style>
  .share { display: flex; gap: var(--sp-2); align-items: center; margin-bottom: var(--sp-2); }
  .url { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .note.first { margin-bottom: var(--sp-3); }
  .of { display: inline-flex; margin-right: var(--sp-1); vertical-align: -2px; }
  .note { margin-top: var(--sp-2); }
  .acts { display: flex; }
  .acts .btn { flex: 1; }
</style>
