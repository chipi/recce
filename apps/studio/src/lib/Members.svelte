<script lang="ts">
  // The server's owner sees its members, what each used this month and its place in the queue,
  // removes one by typing their name, and sees the Studios that hold the owner's own login.
  import { onMount } from 'svelte';
  import { api, type Deleted, type Member } from './api.ts';
  import { when } from './stats.ts';
  import { deletedWords } from './servers.ts';
  import { memberName, sumsWords, takenWords, type CountedMember, type MemberChanges } from './usage.ts';
  import { usageApi } from './usageApi.ts';
  import Usage from './Usage.svelte';
  import Dialog from './ui/Dialog.svelte';
  import Logins from './Logins.svelte';
  import InviteStudio from './InviteStudio.svelte';
  import Icon from './Icon.svelte';
  import Trash from 'phosphor-svelte/lib/TrashIcon';
  import ChartBar from 'phosphor-svelte/lib/ChartBarIcon';

  let { server }: { server: string } = $props();

  let members = $state<CountedMember[] | null>(null);
  let table = $state(false);
  let failed = $state('');
  let asking = $state<Member | null>(null);
  let again = $state<Member | null>(null);
  let typed = $state('');
  let busy = $state(false);
  let removed = $state<{ name: string; deleted: Deleted } | null>(null);

  async function load() {
    try {
      members = (await api.members(server)).filter((m) => !m.removed_at);
    } catch (e) {
      failed = (e as Error).message;
    }
  }
  onMount(() => void load());

  async function limit(m: CountedMember, changes: MemberChanges) {
    failed = '';
    try {
      await usageApi.limits(server, m.member_id, changes);
    } catch (e) {
      failed = (e as Error).message;
    }
    await load();
  }
  // The owner's own weight and cap matter only where someone shares the nodes.
  const invited = $derived((members ?? []).filter((m) => m.role === 'member').length);
  const listed = $derived(invited ? (members ?? []) : []);
  const counted = $derived(!!members?.some((m) => m.usage_month));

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
  {#if members && !invited}
    <p class="note">No Studio has joined by invitation.</p>
  {/if}
  {#if listed.length}
    <ul>
      {#each listed as m (m.member_id)}
        <li>
          <div class="who">
            <b>{memberName(m)}</b>
            {#if m.role === 'member'}
              <span class="note">joined {m.created_at ? when(m.created_at) : 'unknown'} · {m.last_used ? `last used ${when(m.last_used)}` : 'not used yet'}</span>
              <span class="note" title="Set by the member">results open to you: {m.allows_owner_access ? 'ON' : 'OFF'}</span>
              {#if m.limits}<button class="btn small again" onclick={() => (again = m)}>New invitation for this member…</button>{/if}
              <button class="btn small danger" onclick={() => ((asking = m), (typed = ''), (failed = ''))}><Icon of={Trash} />Remove…</button>
            {/if}
          </div>
          {#if m.usage_month}
            <div class="limits">
              <span class="used" title="Since the first of the month (UTC)">This month: {sumsWords(m.usage_month)}</span>
              <label title="Time used counts divided by the weight: 2 gets twice the share">Weight
                <input class="input" type="number" min="0.1" max="100" step="0.1" value={m.weight} onchange={(e) => e.currentTarget.value && limit(m, { weight: Number(e.currentTarget.value) })} />
              </label>
              <label>Jobs at once
                <input class="input" type="number" min="1" max="1000" step="1" placeholder="any" value={m.max_running_jobs ?? ''} onchange={(e) => limit(m, { max_running_jobs: e.currentTarget.value ? Number(e.currentTarget.value) : null })} />
              </label>
              {#if m.limits}
                <span class="used">{takenWords({ stored_bytes: m.stored_bytes ?? 0, open_jobs: m.open_jobs ?? 0 })}</span>
                <label title="Photographs, results and shares the server keeps for them. Empty: the server's default">Store at most, GB
                  <input class="input" type="number" min="0" step="1" placeholder={String(m.limits.max_stored_gb ?? 'any')} value={m.max_stored_gb ?? ''} onchange={(e) => limit(m, { max_stored_gb: e.currentTarget.value ? Number(e.currentTarget.value) : null })} />
                </label>
                <label title="Jobs waiting or running. Empty: the server's default">Unfinished jobs at most
                  <input class="input" type="number" min="0" step="1" placeholder={String(m.limits.max_open_jobs ?? 'any')} value={m.max_open_jobs ?? ''} onchange={(e) => limit(m, { max_open_jobs: e.currentTarget.value ? Number(e.currentTarget.value) : null })} />
                </label>
              {/if}
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
  {#if counted}
    <button class="link" aria-expanded={table} onclick={() => (table = !table)}><Icon of={ChartBar} />Usage…</button>
    {#if table}<Usage {server} />{/if}
  {/if}
  <Logins {server} />
</section>

{#if again}
  <Dialog title={`New invitation for ${again.name}`} onclose={() => (again = null)}>
    <p class="note">For a lost or new machine: the line below gives {again.name} a new login in place of the old one.</p>
    <InviteStudio {server} member={again} />
  </Dialog>
{/if}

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
  li { display: grid; gap: var(--sp-2); overflow-wrap: anywhere; }
  li + li { border-top: 1px solid var(--border); padding-top: var(--sp-2); }
  .who, .limits { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-1) var(--sp-3); min-width: 0; }
  .who .again { margin-left: auto; }
  .who .again + .danger { margin-left: 0; }
  .who .danger:first-of-type { margin-left: auto; }
  .used { font-size: var(--fs-sm); font-variant-numeric: tabular-nums; flex: 1 1 16rem; }
  label { display: inline-flex; align-items: center; gap: var(--sp-2); color: var(--text-dim); font-size: var(--fs-sm); }
  label .input { width: 5rem; height: 32px; }
  .link { display: inline-flex; align-items: center; gap: var(--sp-1); justify-self: start; min-height: 32px; padding: 0; border: 0; background: none; color: var(--accent-ink); font: inherit; cursor: pointer; }
  form { display: grid; gap: var(--sp-3); }
  .danger { color: var(--error-ink); }
  .note { color: var(--text-dim); font-size: var(--fs-sm); }
  .err { color: var(--error-ink); }
</style>
