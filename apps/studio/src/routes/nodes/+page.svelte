<script lang="ts">
  // Render nodes, grouped by the Recce server they work for (RFC-0020, RFC-0021).
  import { onMount } from 'svelte';
  import { api, type NodesView } from '#lib/api.ts';
  import { groups } from '#lib/servers.ts';
  import NodeGroup from '#lib/NodeGroup.svelte';
  import LinkServer from '#lib/LinkServer.svelte';
  import PhoneNote from '#lib/PhoneNote.svelte';
  import Icon from '#lib/Icon.svelte';
  import Plus from 'phosphor-svelte/lib/PlusIcon';
  import Page from '#lib/ui/Page.svelte';
  import Panel from '#lib/ui/Panel.svelte';

  let view = $state<NodesView | null>(null);
  let error = $state('');
  let linking = $state(false);
  let asking = false;

  async function refresh() {
    // A server that does not answer takes a few seconds: one question at a time.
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
    void refresh();
    const t = setInterval(refresh, 3000);
    return () => clearInterval(t);
  });
</script>

<Page title="Render nodes" lede="The machines that make the full pass's products: what each can run, what it is doing, and what is waiting." wide>
  <PhoneNote />
  {#if error}<p class="note err">{error}</p>{/if}
  {#if view && !view.servers.length}
    <Panel title="Recce server">
      <p class="note">Full passes go to a Recce server, which hands each stage to a node that can run it.</p>
      <div class="acts"><button class="btn primary" onclick={() => (linking = true)}><Icon of={Plus} />Link a server</button></div>
    </Panel>
  {:else if view}
    {#each groups(view) as g (g.id)}
      <NodeGroup group={g} studioBuild={view.studio_build ?? null} onchanged={refresh} />
    {/each}
    <p class="note">Link, forget and leave servers in <a href="/settings#server">Settings</a>.</p>
  {:else if !error}
    <p class="note">Checking…</p>
  {/if}
</Page>

{#if linking}
  <LinkServer onclose={() => (linking = false)} onlinked={() => ((linking = false), void refresh())} />
{/if}

<style>
  .err { color: var(--error-ink); }
  .acts { display: flex; margin-top: var(--sp-3); }
  .btn { height: 36px; }
</style>
