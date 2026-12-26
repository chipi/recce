<script lang="ts">
  // The fields that link a server, by an invitation, a pairing code or the server's token: the
  // dialog's, and the setup's.
  import { api, type LinkedServer } from './api.ts';
  import { parseInvitation } from './servers.ts';
  import Segmented from './ui/Segmented.svelte';
  import Icon from './Icon.svelte';
  import Info from 'phosphor-svelte/lib/InfoIcon';
  import { untrack } from 'svelte';

  let {
    onlinked,
    oncancel,
    only,
    at: given = ''
  }: { onlinked: (s: LinkedServer) => void; oncancel?: () => void; only?: 'invitation' | 'code'; at?: string } = $props();

  const ways = [
    { id: 'invitation', label: 'Invitation' },
    { id: 'code', label: 'Pairing code' },
    { id: 'token', label: 'Token' }
  ];
  let way = $state<string>(untrack(() => only ?? 'invitation'));
  let line = $state('');
  let address = $state(untrack(() => given));
  let code = $state('');
  let token = $state('');
  let pin = $state('');
  let busy = $state(false);
  let failed = $state('');

  const overTls = $derived(address.trim().toLowerCase().startsWith('https://'));
  const invited = $derived(line.trim() ? parseInvitation(line) : null);
  const ready = $derived(
    way === 'invitation'
      ? typeof invited === 'object' && !!invited
      : !!address.trim() && (way === 'code' ? !!code.trim() && (!overTls || !!pin.trim()) : !!token.trim())
  );

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    failed = '';
    const at = address.trim();
    const given = overTls ? pin.trim() : '';
    try {
      const linked =
        way === 'invitation' ? await api.joinServer(line.trim()) : way === 'code' ? await api.pairServer(at, code.trim(), given) : await api.linkServer(at, token.trim(), given);
      onlinked(linked);
    } catch (err) {
      failed = (err as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<div class="link">
  {#if !only}<Segmented label="How to link" options={ways} value={way} onchange={(id) => ((way = id), (failed = ''))} />{/if}
  <form onsubmit={submit}>
    {#if way === 'invitation'}
      <label class="field">Invitation<textarea class="input mono" rows="4" placeholder="recce-invite:v1:…" bind:value={line} required></textarea></label>
      {#if typeof invited === 'string'}<p class="note err">{invited}</p>
      {:else if invited}<p class="note">Joins <span class="mono wrap">{invited.address}</span></p>{/if}
      <p class="note">A server you join is sent each project's id, not its name.</p>
    {:else}
      <label class="field">Address<input class="input mono" placeholder="https://host:port" bind:value={address} required /></label>
      {#if way === 'code'}
        <label class="field">Pairing code<input class="input mono" inputmode="numeric" autocomplete="off" title="recon server pair-code --studio, on the server's machine" bind:value={code} required /></label>
      {:else}
        <label class="field">Token<input class="input mono" type="password" autocomplete="off" bind:value={token} required /></label>
      {/if}
      {#if overTls}<label class="field">Certificate pin<input class="input mono" placeholder="sha256/…, as the server prints it" bind:value={pin} required={way === 'code'} /></label>{/if}
      {#if address.trim().toLowerCase().startsWith('http://')}<p class="note">This connection is not encrypted by Recce.</p>{/if}
    {/if}
    <p class="note trust"><Icon of={Info} />Whoever runs the server or a node can read what is processed on their machines.</p>
    {#if failed}<p class="note err" role="alert">{failed}</p>{/if}
    <div class="acts">
      {#if oncancel}<button class="btn" type="button" onclick={oncancel}>Cancel</button>{/if}
      <button class="btn primary" type="submit" disabled={busy || !ready}>{way === 'invitation' ? 'Join' : 'Link'}</button>
    </div>
  </form>
</div>

<style>
  .link { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); min-width: 0; }
  .acts { display: flex; justify-content: flex-end; gap: var(--sp-2); }
  form { display: grid; gap: var(--sp-3); min-width: 0; }
  textarea.input { height: auto !important; padding: var(--sp-2) var(--sp-3); resize: vertical; overflow-wrap: anywhere; }
  .wrap { overflow-wrap: anywhere; }
  .trust { display: flex; align-items: flex-start; gap: var(--sp-2); }
</style>
