<script lang="ts">
  // The server's owner invites a Studio: a name, the address the friend will use, then the line.
  // With `member`, the line is a new login for that member, whose data stays.
  import { onMount } from 'svelte';
  import { api, type Invitation } from './api.ts';
  import { usageApi } from './usageApi.ts';
  import Icon from './Icon.svelte';
  import Copy from 'phosphor-svelte/lib/CopyIcon';
  import X from 'phosphor-svelte/lib/XIcon';

  let { server, member }: { server: string; member?: { member_id: string; name: string } } = $props();

  const OTHER = '';
  let addresses = $state<string[]>([]);
  let chosen = $state(OTHER);
  let typed = $state('');
  let name = $state('');
  let made = $state<{ line: string; expires_at: string } | null>(null);
  let open = $state<Invitation[]>([]);
  let failed = $state('');
  let busy = $state(false);
  let copied = $state(false);

  const address = $derived(chosen === OTHER ? typed.trim() : chosen);
  const until = (iso: string) => new Date(iso).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

  async function guarded(run: () => Promise<unknown>) {
    failed = '';
    busy = true;
    try {
      await run();
    } catch (e) {
      failed = (e as Error).message;
    } finally {
      busy = false;
    }
  }
  const loadOpen = async () => (open = (await api.invitations(server)).filter((i) => !i.used_at && !i.expired));
  onMount(() => {
    void guarded(async () => {
      addresses = (await api.serverAddresses(server)).addresses;
      chosen = addresses[0] ?? OTHER;
      await loadOpen();
    });
  });
  function invite(e: SubmitEvent) {
    e.preventDefault();
    void guarded(async () => {
      made = member ? await usageApi.reinvite(server, member.member_id, address) : await api.invite(server, name.trim(), address);
      name = '';
      copied = false;
      await loadOpen();
    });
  }
  async function copy() {
    await navigator.clipboard.writeText(made!.line);
    copied = true;
  }
</script>

<section aria-label="Invite a Studio">
  <form onsubmit={invite}>
    {#if !member}<label class="field">Name<input class="input" required maxlength="128" placeholder="who it is for" bind:value={name} /></label>{/if}
    {#if addresses.length}
      <label class="field">Address they will use
        <select class="input" bind:value={chosen}>
          {#each addresses as a (a)}<option value={a}>{a}</option>{/each}
          <option value={OTHER}>Another address</option>
        </select>
      </label>
    {/if}
    {#if chosen === OTHER}<label class="field">{addresses.length ? 'Other address' : 'Address they will use'}<input class="input mono" required placeholder="https://host:port" bind:value={typed} /></label>{/if}
    <button class="btn primary" type="submit" disabled={busy || (!member && !name.trim()) || !address}>Make the invitation</button>
  </form>
  {#if failed}<p class="err" role="alert">{failed}</p>{/if}
  {#if made}
    <div class="line">
      <pre class="mono">{made.line}</pre>
      <button class="btn small" onclick={copy}><Icon of={Copy} />{copied ? 'Copied' : 'Copy'}</button>
    </div>
    <p class="note">Works once, until {until(made.expires_at)}.{member ? ` Joining with it ends ${member.name}'s present login; their jobs and files stay.` : ''}</p>
  {/if}
  {#if open.length && !member}
    <h4>Open invitations</h4>
    <ul>
      {#each open as i (i.id)}
        <li>
          <b>{i.name}</b>
          <span class="note">until {until(i.expires_at)}</span>
          <button class="btn small" disabled={busy} onclick={() => guarded(async () => (await api.withdrawInvitation(server, i.id), (made = null), await loadOpen()))}><Icon of={X} />Revoke</button>
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  section { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); padding: var(--sp-4); background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); min-width: 0; }
  form { display: flex; flex-wrap: wrap; align-items: end; gap: var(--sp-2); }
  form .field { flex: 1 1 14rem; min-width: 0; }
  .input, form .btn { height: 36px; }
  .input { width: 100%; min-width: 0; }
  .line { display: flex; flex-wrap: wrap; gap: var(--sp-2); align-items: start; }
  pre { flex: 1 1 16rem; min-width: 0; margin: 0; padding: var(--sp-3); background: var(--bg-field); border-radius: var(--r-2); white-space: pre-wrap; overflow-wrap: anywhere; }
  h4 { margin: 0; font-size: var(--fs-sm); color: var(--text-dim); }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); }
  li { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); overflow-wrap: anywhere; }
  li .btn { margin-left: auto; }
  .note { color: var(--text-dim); font-size: var(--fs-sm); }
  .err { color: var(--error-ink); }
</style>
