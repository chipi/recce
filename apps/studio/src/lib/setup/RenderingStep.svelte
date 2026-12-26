<script lang="ts">
  // Which server renders: a friend's, by invitation; one's own, on this computer or another; or
  // none for now. Linking is the server routes' own (LinkForm).
  import { onMount } from 'svelte';
  import { api } from '../api.ts';
  import { onlyHere } from '../setup.ts';
  import LinkForm from '../LinkForm.svelte';
  import Segmented from '../ui/Segmented.svelte';
  import Icon from '../Icon.svelte';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';
  import CopyLine from './CopyLine.svelte';
  import PhoneNote from '../PhoneNote.svelte';

  let { linked: said, onlinked, done, without }: { linked: string; onlinked: () => void; done: () => void; without: () => void } = $props();

  const choices = [
    { id: 'join', label: "Join someone's server" },
    { id: 'own', label: 'Run your own' },
    { id: 'none', label: 'Not now' }
  ];
  const places = [
    { id: 'here', label: 'On this computer' },
    { id: 'there', label: 'On another machine' }
  ];
  let choice = $state('join');
  let place = $state('here');
  let host = $state('');
  let commands = $state<string[]>([]);
  let lines = $state<string[]>([]);
  let built = $state(true);
  let error = $state('');
  let asked = 0;

  const address = $derived(host.trim());

  async function ask(at: string) {
    const mine = ++asked;
    try {
      const got = await api.serverLine(at);
      if (mine !== asked) return;
      commands = got.local;
      lines = got.lines;
      built = got.built;
      error = '';
    } catch (e) {
      if (mine !== asked) return;
      lines = [];
      error = (e as Error).message.replace(/^\d{3} /, '');
    }
  }
  onMount(() => void ask(''));
  $effect(() => {
    const at = address;
    const t = setTimeout(() => void ask(at), 300);
    return () => clearTimeout(t);
  });
</script>

<p class="note">A server takes the full pass and hands it to render nodes.</p>
<PhoneNote link={false} />
{#if said}
  <p class="linked"><Icon of={CheckCircle} on />Linked: {said}</p>
  <p class="note">Servers are linked and forgotten in <a href="/settings#server">Settings</a>.</p>
  <div class="acts"><button type="button" class="btn primary" onclick={done}>Continue</button></div>
{:else}
  <Segmented label="Rendering" options={choices} value={choice} onchange={(id) => (choice = id)} />
  {#if choice === 'join'}
    <p class="note">Someone who runs a server sends you an invitation line. Paste it here.</p>
    <LinkForm only="invitation" onlinked={onlinked} />
  {:else if choice === 'own'}
    <p class="note">The server is yours, and you decide who joins it.</p>
    <Segmented label="Where the server runs" options={places} value={place} onchange={(id) => (place = id)} />
    {#if place === 'here'}
      <p class="note">Run these two in a terminal on this computer. The first installs the server as a service; the second prints a pairing code and the certificate pin.</p>
      {#each commands as c (c)}<CopyLine line={c} />{/each}
      <p class="note">Then type the code and the pin here.</p>
      <LinkForm only="code" at="https://127.0.0.1:8711" onlinked={onlinked} />
    {:else}
      <label class="field">That machine's address<input class="input mono" placeholder="name or IP address" autocapitalize="off" spellcheck="false" bind:value={host} /></label>
      {#if error}<p class="note err" role="alert">{error}</p>{/if}
      {#if !built}
        <p class="note err">This Studio has no server build to hand out: run <span class="mono">make dist</span> in its folder.</p>
      {:else if lines.length}
        <p class="note">Run this one line there. It prints the server's address, its certificate pin and a pairing code.</p>
        {#each lines as l (l)}<CopyLine line={l} />{/each}
        {#if lines.every(onlyHere)}<p class="note err">This Studio answers only on this computer, so the other machine cannot fetch from it. Start the Studio with <span class="mono">--host</span> set to an address that machine can reach.</p>{/if}
        <p class="note">Then type the code and the pin here.</p>
        {#key address}<LinkForm only="code" at="https://{address.includes(':') ? `[${address}]` : address}:8711" onlinked={onlinked} />{/key}
      {/if}
    {/if}
  {:else}
    <p class="note">Without a server: capture, the preview with the phone, import and develop work. The full pass (textured mesh, dense points, splat) does not.</p>
    <div class="acts"><button type="button" class="btn primary" onclick={without}>Continue without one</button></div>
  {/if}
{/if}

<style>
  .linked { display: flex; align-items: center; gap: var(--sp-2); overflow-wrap: anywhere; }
</style>
