<script lang="ts">
  // The Studios that hold the owner's login on a server, and ending one that should not.
  import { onMount } from 'svelte';
  import { api, ApiError, type Login } from './api.ts';
  import { when } from './stats.ts';
  import { ownerStudios, unusedWords } from './servers.ts';
  import Dialog from './ui/Dialog.svelte';
  import Icon from './Icon.svelte';
  import Trash from 'phosphor-svelte/lib/TrashIcon';

  let { server }: { server: string } = $props();

  let logins = $state<Login[] | null>(null);
  let failed = $state('');
  let asking = $state<Login | null>(null);
  let busy = $state(false);

  async function load() {
    try {
      logins = ownerStudios(await api.logins(server));
    } catch (e) {
      // A server from before logins were listed has no such route.
      failed = e instanceof ApiError && e.status === 404 ? 'Update the server to see its logins.' : (e as Error).message;
    }
  }
  onMount(() => void load());

  const made = (l: Login) => (l.created_at ? when(l.created_at) : 'unknown');
  const used = (l: Login) => (l.last_used ? `last used ${when(l.last_used)}` : 'no use recorded');

  async function remove() {
    if (!asking) return;
    busy = true;
    failed = '';
    try {
      await api.removeLogin(server, asking.login_id);
      asking = null;
      await load();
    } catch (e) {
      failed = (e as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<h3>Studios with the owner's login</h3>
{#if failed && !asking}<p class="note err" role="alert">{failed}</p>{/if}
{#if logins}
  <ul>
    {#each logins as l (l.login_id)}
      <li>
        <b>{l.client_name}</b>
        <span class="note">created {made(l)} · {used(l)}</span>
        {#if unusedWords(l)}<span class="note">{unusedWords(l)}</span>{/if}
        {#if l.current}<span class="here">this Studio</span>
        {:else}<button class="btn small danger" aria-label={`Remove ${l.client_name}`} onclick={() => ((asking = l), (failed = ''))}><Icon of={Trash} />Remove…</button>{/if}
      </li>
    {/each}
  </ul>
{/if}

{#if asking}
  <Dialog title={`Remove ${asking.client_name}?`} onclose={() => (asking = null)}>
    <p class="note">Created {made(asking)}, {used(asking)}. It is shut out at once; linking it again needs a new pairing code.</p>
    {#if failed}<p class="note err" role="alert">{failed}</p>{/if}
    <div class="acts">
      <button class="btn" type="button" onclick={() => (asking = null)}>Cancel</button>
      <button class="btn danger" type="button" disabled={busy} onclick={remove}>Remove</button>
    </div>
  </Dialog>
{/if}

<style>
  h3 { font-size: var(--fs-md); margin: 0; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); }
  li { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-1) var(--sp-3); overflow-wrap: anywhere; }
  li .btn, .here { margin-left: auto; }
  .here { color: var(--text-dim); font-size: var(--fs-sm); }
  .danger { color: var(--error-ink); }
  .note { color: var(--text-dim); font-size: var(--fs-sm); }
  .err { color: var(--error-ink); }
</style>
