<script lang="ts">
  // One linked server in Settings.
  import { api, type LinkedServer } from './api.ts';
  import { actionsFor, connectionWords, roleWords } from './servers.ts';
  import Dialog from './ui/Dialog.svelte';
  import PublicAddress from './PublicAddress.svelte';
  import NodeScores from './NodeScores.svelte';
  import LateResults from './LateResults.svelte';
  import OnServer from './OnServer.svelte';
  import Icon from './Icon.svelte';
  import CloudCheck from 'phosphor-svelte/lib/CloudCheckIcon';
  import CloudSlash from 'phosphor-svelte/lib/CloudSlashIcon';
  import Star from 'phosphor-svelte/lib/StarIcon';
  import LinkBreak from 'phosphor-svelte/lib/LinkBreakIcon';
  import SignOut from 'phosphor-svelte/lib/SignOutIcon';

  let { server: s, onchanged }: { server: LinkedServer; onchanged: () => Promise<void> } = $props();

  const can = $derived(actionsFor(s.role));
  let asking = $state<'forget' | 'leave' | null>(null);
  let holds = $state(false);
  let typed = $state('');
  let failed = $state('');
  let busy = $state(false);

  async function run(act: () => Promise<unknown>) {
    busy = true;
    failed = '';
    try {
      await act();
      asking = null;
      await onchanged();
    } catch (e) {
      failed = (e as Error).message;
    } finally {
      busy = false;
    }
  }
  function ask(kind: 'forget' | 'leave') {
    typed = '';
    failed = '';
    asking = kind;
  }
</script>

<li>
  <span class={['glyph', !s.reachable && 'bad']}><Icon of={s.reachable ? CloudCheck : CloudSlash} size={20} /></span>
  <div class="body">
    <p class="head">
      <b>{s.label}</b>
      <span class="chip">{roleWords[s.role]}</span>
      {#if s.default}<span class="chip ok"><Icon of={Star} size={12} />Default</span>{/if}
      <span class={['state', s.reachable ? 'ok' : 'bad']}>{s.reachable ? 'answering' : 'not answering'}</span>
    </p>
    <p class="mono path">{s.server}</p>
    <p class="mono path">{connectionWords(s)}</p>
    {#if s.error}<p class="err">{s.error}</p>{/if}
    {#if s.warning}<p class="warn">{s.warning}</p>{/if}
    {#if s.role === 'member'}<p class="note">Whoever runs the server or a node can read what is processed on their machines.</p>{/if}
    {#if can.allowOwner && s.reachable && s.allows_owner_access !== undefined}
      <div class="allow">
        <span>Let the owner open my results</span>
        <button class="btn" role="switch" aria-checked={s.allows_owner_access} aria-label="Let the owner open my results" disabled={busy} onclick={() => run(() => api.allowOwner(s.id, !s.allows_owner_access))}>{s.allows_owner_access ? 'ON' : 'OFF'}</button>
        <p class="note">On, the server's owner can open your results from their Studio; off, their Studio has no way to them.</p>
      </div>
    {/if}
    {#if s.role === 'owner' && s.reachable}
      <NodeScores server={s.id} />
      <LateResults server={s.id} />
      <PublicAddress server={s.id} />
    {/if}
    {#if s.reachable}
      <div class="row"><button class="btn" aria-expanded={holds} onclick={() => (holds = !holds)}>On this server</button></div>
      {#if holds}<OnServer server={s.id} label={s.label} />{/if}
    {/if}
    <div class="row">
      {#if !s.default}<button class="btn" disabled={busy} onclick={() => run(() => api.defaultServer(s.id))}><Icon of={Star} />Make default</button>{/if}
      <button class="btn" onclick={() => ask('forget')}><Icon of={LinkBreak} />Forget</button>
      {#if can.leave}<button class="btn danger" onclick={() => ask('leave')}><Icon of={SignOut} />Leave…</button>{/if}
    </div>
    {#if failed && !asking}<p class="err" role="alert">{failed}</p>{/if}
  </div>
</li>

{#if asking === 'forget'}
  <Dialog title={`Forget ${s.label}?`} onclose={() => (asking = null)}>
    <p class="note">
      {s.role === 'member'
        ? 'Your jobs, shares and results stay on that server, and this Studio can no longer reach them. Leave instead to delete them.'
        : 'The server and its nodes go on as they are. Linking it again needs a token or a pairing code.'}
    </p>
    {#if failed}<p class="note err" role="alert">{failed}</p>{/if}
    <div class="acts">
      <button class="btn" onclick={() => (asking = null)}>Cancel</button>
      <button class="btn danger" disabled={busy} onclick={() => run(() => api.forgetServer(s.id))}>Forget</button>
    </div>
  </Dialog>
{:else if asking === 'leave'}
  <Dialog title={`Leave ${s.label}?`} onclose={() => (asking = null)}>
    <p class="note">Your data on that server is deleted: your jobs, your shares and your results.</p>
    <form onsubmit={(e) => (e.preventDefault(), void run(() => api.leaveServer(s.id, typed.trim())))}>
      <label class="field"><span>Type <b>{s.label}</b> to confirm</span><input class="input" bind:value={typed} autocomplete="off" /></label>
      {#if failed}<p class="note err" role="alert">{failed}</p>{/if}
      <div class="acts">
        <button class="btn" type="button" onclick={() => (asking = null)}>Cancel</button>
        <button class="btn danger" type="submit" disabled={busy || typed.trim() !== s.label}>Leave and delete</button>
      </div>
    </form>
  </Dialog>
{/if}

<style>
  li { display: flex; gap: var(--sp-3); padding: var(--sp-4); background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); min-width: 0; }
  .glyph { display: inline-flex; flex: none; color: var(--truth-ink); }
  .glyph.bad { color: var(--error-ink); }
  .body { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-2); min-width: 0; flex: 1; }
  .head { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); overflow-wrap: anywhere; }
  .state { font-size: var(--fs-sm); }
  .state.ok { color: var(--truth-ink); }
  .state.bad, .err { color: var(--error-ink); }
  .warn { color: var(--warn-ink); }
  .path { color: var(--text-dim); overflow-wrap: anywhere; }
  .row { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
  .btn { height: 36px; }
  .danger { color: var(--error-ink); }
  .allow { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: var(--sp-1) var(--sp-3); }
  .allow .btn { min-width: 64px; }
  .allow .btn[aria-checked='true'] { border-color: var(--accent); background: var(--accent-soft); }
  .allow .note { grid-column: 1 / -1; }
  .note { color: var(--text-dim); font-size: var(--fs-sm); }
  form { display: grid; gap: var(--sp-3); }
</style>
