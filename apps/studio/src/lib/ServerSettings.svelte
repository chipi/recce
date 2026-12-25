<script lang="ts">
  // The Recce server this Studio sends its full passes and shares to: which one, whether it answers,
  // and the render nodes it has. The Studio keeps the link; the token is never shown again.
  import { onMount } from 'svelte';
  import CloudCheck from 'phosphor-svelte/lib/CloudCheckIcon';
  import CloudSlash from 'phosphor-svelte/lib/CloudSlashIcon';
  import HardDrives from 'phosphor-svelte/lib/HardDrivesIcon';
  import { api, type NodesView, type ServerLink } from './api.ts';
  import Icon from './Icon.svelte';

  let link = $state<ServerLink | null>(null);
  let nodes = $state<NodesView | null>(null);
  let failed = $state('');
  let refused = $state('');
  let editing = $state(false);
  let address = $state('');
  let token = $state('');
  let pin = $state('');
  const overTls = $derived(address.trim().startsWith('https://'));
  let busy = $state(false);

  const linked = $derived(!!link?.server);
  const counts = $derived.by(() => {
    const all = nodes?.nodes ?? [];
    const of = (s: string) => all.filter((n) => n.state === s).length;
    return { total: all.length, idle: of('idle'), busy: of('busy'), paused: of('paused'), offline: of('offline') };
  });

  async function load() {
    try {
      link = await api.serverLink();
      nodes = link.server && link.reachable ? await api.nodes().catch(() => null) : null;
      failed = '';
    } catch (e) {
      failed = (e as Error).message;
    }
  }

  async function save(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    try {
      link = await api.saveServer(address.trim(), token.trim(), overTls ? pin.trim() : '');
      token = '';
      pin = '';
      editing = false;
      await load();
    } catch (err) {
      failed = (err as Error).message;
    } finally {
      busy = false;
    }
  }

  async function forget() {
    refused = '';
    try {
      await api.forgetServer();
    } catch (e) {
      refused = (e as Error).message;
    }
    await load();
  }

  onMount(() => void load());
</script>

<section id="server" aria-labelledby="server-title">
  <h2 id="server-title">Recce server</h2>
  <div class="box">
    {#if link && linked}
      <div class="location">
        <span class={['glyph', !link.reachable && 'bad']}><Icon of={link.reachable ? CloudCheck : CloudSlash} size={20} /></span>
        <div class="body">
          <p class="head">
            <b>{link.name ?? 'Recce server'}</b>
            <span class={['state', link.reachable ? 'ok' : 'bad']}>{link.reachable ? 'answering' : 'not answering'}</span>
          </p>
          <p class="mono path">{link.server}</p>
          {#if link.server?.startsWith('http://')}<p class="note">The connection to this server is not encrypted by Recce.</p>{/if}
          {#if !link.reachable && link.error}<p class="err">{link.error}</p>{/if}
          {#if nodes}
            <p class="facts">
              <span><Icon of={HardDrives} size={16} /><b>{counts.total}</b> render {counts.total === 1 ? 'node' : 'nodes'}</span>
              {#if counts.idle}<span><i class="dot idle"></i><b>{counts.idle}</b> idle</span>{/if}
              {#if counts.busy}<span><i class="dot busy"></i><b>{counts.busy}</b> busy</span>{/if}
              {#if counts.paused}<span><i class="dot paused"></i><b>{counts.paused}</b> paused</span>{/if}
              {#if counts.offline}<span><i class="dot offline"></i><b>{counts.offline}</b> offline</span>{/if}
              <a href="/nodes">Render nodes</a>
            </p>
          {/if}
        </div>
      </div>
    {:else if link}
      <p class="note">This Studio is not linked to a Recce server. Full passes and shares need one.</p>
    {:else if failed}
      <p class="err">{failed}</p>
    {:else}
      <p class="note">Checking…</p>
    {/if}

    {#if editing || (link && !linked)}
      <form class="row" onsubmit={save}>
        <label class="field grow">Address<input class="input mono" placeholder="https://host:port" bind:value={address} required /></label>
        <label class="field grow">Token<input class="input mono" type="password" placeholder="the server's token" bind:value={token} required /></label>
        {#if overTls}<label class="field grow">Certificate pin<input class="input mono" placeholder="sha256/…, as the server prints it" bind:value={pin} /></label>{/if}
        <button class="btn primary" type="submit" disabled={busy || !address.trim() || !token.trim()}>Link</button>
        {#if editing}<button class="btn" type="button" onclick={() => (editing = false)}>Cancel</button>{/if}
      </form>
      {#if failed && link}<p class="err">{failed}</p>{/if}
    {:else if linked}
      <div class="row">
        <button class="btn" onclick={() => { address = link?.server ?? ''; editing = true; }}>Link another server</button>
        <button class="btn" onclick={forget}>Forget this server</button>
      </div>
      {#if refused}<p class="err" role="alert">{refused}</p>{/if}
    {/if}
    <p class="note">The Studio keeps the address, the token and the certificate pin; every browser of this Studio uses the same server.</p>
  </div>
</section>

<style>
  section { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); scroll-margin-top: var(--sp-4); }
  h2 { font-size: var(--fs-xl); }
  .btn, .input { height: 36px; }
  .box { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-4); padding: var(--sp-4); background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); min-width: 0; }
  .location { display: flex; gap: var(--sp-3); }
  .glyph { display: inline-flex; flex: none; color: var(--truth-ink); }
  .glyph.bad { color: var(--error-ink); }
  .body { display: grid; gap: var(--sp-2); min-width: 0; }
  .head { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); }
  .state { font-size: var(--fs-sm); }
  .state.ok { color: var(--truth-ink); }
  .state.bad, .err { color: var(--error-ink); }
  .path { color: var(--text-dim); overflow-wrap: anywhere; }
  .facts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-5); }
  .facts > span { display: inline-flex; align-items: center; gap: var(--sp-2); }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--text-faint); }
  .dot.idle { background: var(--truth-ink); }
  .dot.busy { background: var(--accent-ink); }
  .dot.paused { background: var(--warn-ink); }
  .row { display: flex; flex-wrap: wrap; gap: var(--sp-2); align-items: end; }
  .grow { flex: 1; min-width: 12rem; }
  .note { color: var(--text-dim); font-size: var(--fs-sm); }
</style>
