<script lang="ts">
  // The machines that render: those the server has, live, and the install line for one more.
  import { onMount } from 'svelte';
  import { api, type NodesView, type ServerRole } from '../api.ts';
  import { onlyHere } from '../setup.ts';
  import { nodeWords } from '../workflows.ts';
  import Segmented from '../ui/Segmented.svelte';
  import Icon from '../Icon.svelte';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';
  import MinusCircle from 'phosphor-svelte/lib/MinusCircleIcon';
  import CopyLine from './CopyLine.svelte';

  let { role, done, later }: { role: ServerRole | null; done: () => void; later: () => void } = $props();

  const choices = [
    { id: 'here', label: 'This computer' },
    { id: 'there', label: 'Another machine' },
    { id: 'later', label: 'Later' }
  ];
  let view = $state<NodesView | null>(null);
  let error = $state('');
  let choice = $state('here');
  let pairing = $state<Awaited<ReturnType<typeof api.nodePairCode>> | null>(null);
  let pairError = $state('');
  let asking = false;

  const server = $derived(view?.servers.find((s) => s.role === 'owner' && s.default) ?? view?.servers.find((s) => s.role === 'owner'));
  const nodes = $derived(server?.nodes ?? []);
  // One line for this computer; for another machine, those it could reach.
  const lines = $derived.by(() => {
    const all = pairing?.install ?? [];
    if (choice === 'here') return all.slice(0, 1);
    const far = all.filter((i) => !onlyHere(i.studio));
    return far.length ? far : all;
  });

  async function refresh() {
    if (asking) return;
    asking = true;
    try {
      view = await api.nodes();
      error = '';
    } catch (e) {
      error = (e as Error).message;
    } finally {
      asking = false;
    }
  }
  onMount(() => {
    if (role !== 'owner') return;
    void refresh();
    const t = setInterval(refresh, 3000);
    return () => clearInterval(t);
  });

  async function newCode() {
    if (!server) return;
    pairError = '';
    try {
      pairing = await api.nodePairCode(server.id);
    } catch (e) {
      pairError = (e as Error).message.replace(/^\d{3} /, '');
    }
  }
</script>

<p class="note">A render node is a machine that runs the full pass for a server.</p>
{#if role !== 'owner'}
  <p>The nodes belong to the server's owner. There is nothing to set up here.</p>
  <div class="acts"><button type="button" class="btn primary" onclick={later}>Continue</button></div>
{:else}
  {#if error}<p class="note err">{error}</p>{/if}
  {#if server}
    <div class="have" aria-live="polite">
      <h3>Nodes of {server.label}</h3>
      {#if !server.reachable}
        <p class="note err">The server is not answering{server.error ? `: ${server.error}` : ''}</p>
      {:else if nodes.length}
        <ul>
          {#each nodes as n (n.id)}
            <li><Icon of={n.state === 'offline' || n.state === 'paused' || n.resting ? MinusCircle : CheckCircle} /><span>{n.name}</span><b>{nodeWords(n)}</b></li>
          {/each}
        </ul>
      {:else}
        <p class="note">None yet.</p>
      {/if}
    </div>
  {:else if view === null && !error}
    <p class="note">Checking…</p>
  {/if}
  <Segmented label="Which machine to add" options={choices} value={choice} onchange={(id) => (choice = id)} />
  {#if choice !== 'later'}
    <p class="note">{choice === 'here' ? 'One line, run in a terminal on this computer: it installs the node and pairs it.' : 'One line, run on the machine to add (Linux or macOS): it installs the node and pairs it.'}</p>
    {#if !pairing}<div><button type="button" class="btn" disabled={!server} onclick={newCode}>Get the line</button></div>{/if}
    {#if pairError}<p class="note err" role="alert">{pairError}</p>{/if}
    {#if pairing}
      {#each lines as i (i.studio)}<CopyLine line={i.line} />{:else}<p class="note err">This Studio has no agent build to hand out: run <span class="mono">make dist</span> in its folder.</p>{/each}
      <p class="note">The code in it works once, for {Math.round(pairing.expires_in_s / 60)} minutes. <button type="button" class="btn small" onclick={newCode}>New line</button></p>
      {#if choice === 'there' && onlyHere(pairing.server)}<p class="note err">The server is linked by an address only this computer reaches, so this line works only here.</p>
      {:else if choice === 'there' && lines.length && lines.every((i) => onlyHere(i.studio))}<p class="note err">This Studio answers only on this computer, so the line works only here. Start it with <span class="mono">--host</span> to add another machine.</p>{/if}
    {/if}
  {/if}
  <div class="acts">
    <button type="button" class="btn primary" onclick={nodes.length ? done : later}>Continue</button>
  </div>
{/if}

<style>
  .have { display: grid; gap: var(--sp-2); }
  h3 { font-size: var(--fs-lg); overflow-wrap: anywhere; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-1); }
  li { display: flex; align-items: center; gap: var(--sp-2); min-width: 0; }
  li span:nth-child(2) { min-width: 0; overflow-wrap: anywhere; }
  li b { margin-left: auto; font-weight: 500; }
</style>
