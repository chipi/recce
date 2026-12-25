<script lang="ts">
  // The server's owner sees its members and removes one, by typing their name, and the Studios
  // that hold the owner's own login.
  import { onMount } from 'svelte';
  import { api, type Deleted, type Member } from './api.ts';
  import { when } from './stats.ts';
  import { deletedWords } from './servers.ts';
  import Dialog from './ui/Dialog.svelte';
  import Logins from './Logins.svelte';
  import Icon from './Icon.svelte';
  import Trash from 'phosphor-svelte/lib/TrashIcon';

  let { server }: { server: string } = $props();

  let members = $state<Member[] | null>(null);
  let failed = $state('');
  let asking = $state<Member | null>(null);
  let typed = $state('');
  let busy = $state(false);
  let removed = $state<{ name: string; deleted: Deleted } | null>(null);

  async function load() {
    try {
      members = (await api.members(server)).filter((m) => m.role === 'member' && !m.removed_at);
    } catch (e) {
      failed = (e as Error).message;
    }
  }
  onMount(() => void load());

  async function remove(e: SubmitEvent) {
    e.preventDefault();
    const m = asking;
    if (!m) return;
    busy = true;
    failed = '';
    try {
      removed = { name: m.name, deleted: await api.removeMember(server, m.member_id, typed) };
      asking = null;
      await load();
    } catch (err) {
      failed = (err as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<section aria-label="Members">
  {#if failed && !asking}<p class="err" role="alert">{failed}</p>{/if}
  {#if removed}<p role="status">Removed {removed.name}: {deletedWords(removed.deleted)} deleted.</p>{/if}
  {#if members && !members.length}
    <p class="note">No Studio has joined by invitation.</p>
  {:else if members}
    <ul>
      {#each members as m (m.member_id)}
        <li>
          <b>{m.name}</b>
          <span class="note">joined {m.created_at ? when(m.created_at) : 'unknown'} · {m.last_used ? `last used ${when(m.last_used)}` : 'not used yet'}</span>
          <span class="note" title="Set by the member">results open to you: {m.allows_owner_access ? 'ON' : 'OFF'}</span>
          <button class="btn small danger" onclick={() => ((asking = m), (typed = ''), (failed = ''))}><Icon of={Trash} />Remove…</button>
        </li>
      {/each}
    </ul>
  {/if}
  <Logins {server} />
</section>

{#if asking}
  <Dialog title={`Remove ${asking.name}?`} onclose={() => (asking = null)}>
    <p class="note">Their jobs, shares and results on this server are deleted, and their Studio is shut out.</p>
    <form onsubmit={remove}>
      <label class="field"><span>Type <b>{asking.name}</b> to confirm</span><input class="input" bind:value={typed} autocomplete="off" /></label>
      {#if failed}<p class="note err" role="alert">{failed}</p>{/if}
      <div class="acts">
        <button class="btn" type="button" onclick={() => (asking = null)}>Cancel</button>
        <button class="btn danger" type="submit" disabled={busy || typed !== asking.name}>Remove and delete</button>
      </div>
    </form>
  </Dialog>
{/if}

<style>
  section { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); padding: var(--sp-4); background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); min-width: 0; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); }
  li { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-1) var(--sp-3); overflow-wrap: anywhere; }
  li .btn { margin-left: auto; }
  form { display: grid; gap: var(--sp-3); }
  .danger { color: var(--error-ink); }
  .note { color: var(--text-dim); font-size: var(--fs-sm); }
  .err { color: var(--error-ink); }
</style>
