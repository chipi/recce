<script lang="ts">
  // The address a server's share links start with; its owner sets it.
  import { onMount } from 'svelte';
  import { api } from './api.ts';
  import { NO_PUBLIC_URL } from './servers.ts';

  let { server }: { server: string } = $props();
  let url = $state<string | null | undefined>(undefined);
  let draft = $state('');
  let failed = $state('');
  let busy = $state(false);

  onMount(async () => {
    try {
      url = (await api.publicUrl(server)).url;
      draft = url ?? '';
    } catch (e) {
      // A server from before the setting has no such route.
      if ((e as { status?: number }).status !== 404) failed = `The public address did not load: ${(e as Error).message}`;
    }
  });

  async function save(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    failed = '';
    try {
      url = (await api.setPublicUrl(server, draft.trim() || null)).url;
      draft = url ?? '';
    } catch (err) {
      failed = `The address was not saved: ${(err as Error).message}`;
    } finally {
      busy = false;
    }
  }
</script>

{#if url !== undefined}
  <form onsubmit={save}>
    <label class="field">Public address for share links
      <input class="input mono" placeholder="https://recce.example.org" bind:value={draft} />
    </label>
    <button class="btn" type="submit" disabled={busy || draft.trim() === (url ?? '')}>Save</button>
  </form>
  {#if url === null}<p class="note">{NO_PUBLIC_URL}</p>{/if}
{/if}
{#if failed}<p class="err" role="alert">{failed}</p>{/if}

<style>
  form { display: flex; flex-wrap: wrap; align-items: end; gap: var(--sp-2); }
  label { flex: 1 1 16rem; min-width: 0; }
  .btn { height: 36px; }
  .note { color: var(--warn-ink); font-size: var(--fs-sm); margin: 0; }
  .err { color: var(--error-ink); margin: 0; }
</style>
