<script lang="ts">
  // Render nodes, grouped by the Recce server they work for (RFC-0020, RFC-0021).
  import { onMount } from 'svelte';
  import { api, type NodesView } from '#lib/api.ts';
  import { actionsFor, groups } from '#lib/servers.ts';
  import { computesHere } from '#lib/programs.ts';
  import { attention, BEHIND } from '#lib/nodeTable.ts';
  import ProductIcon from '#lib/ProductIcon.svelte';
  import type { WarnedNode } from '#lib/usage.ts';
  import NodeGroup from '#lib/NodeGroup.svelte';
  import LinkServer from '#lib/LinkServer.svelte';
  import PhoneNote from '#lib/PhoneNote.svelte';
  import ThisComputer from '#lib/ThisComputer.svelte';
  import Icon from '#lib/Icon.svelte';
  import Plus from 'phosphor-svelte/lib/PlusIcon';
  import Page from '#lib/ui/Page.svelte';
  import Panel from '#lib/ui/Panel.svelte';

  let view = $state<NodesView | null>(null);
  let error = $state('');
  let rented = $state(false);
  let settingError = $state('');
  let linking = $state(false);
  let asking = false;
  let pick = $state<{ server: string; id: string; n: number } | null>(null);
  // What needs a person, of every server, beside the page's heading: one short list for the page.
  const served = $derived(view ? groups(view).filter((g) => g.reachable) : []);
  const needs = $derived(
    served.flatMap((g) =>
      attention(g.nodes as WarnedNode[], view?.studio_build ?? null, actionsFor(g.role).pair).map((a) => ({ ...a, server: g.id, label: g.label }))
    )
  );
  const paired = $derived(served.reduce((n, g) => n + g.nodes.length, 0));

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
    api
      .studioSettings()
      .then((s) => (rented = s.rented_nodes))
      .catch((e) => {
        // A Studio from before the setting has no such route: rented nodes are off there.
        if ((e as { status?: number }).status !== 404) settingError = `The rented-nodes setting did not load: ${(e as Error).message}`;
      });
    const t = setInterval(refresh, 3000);
    return () => clearInterval(t);
  });
</script>

<Page title="Render nodes" lede="The machines that make the full pass's products: what each can run, what it is doing, and what is waiting." full>
  {#if paired}
    <section class="attn" aria-label="Needs attention">
      <h2>Needs attention <span>{needs.length ? `${needs.length} of ${paired}` : 'nothing'}</span></h2>
      {#if needs.length}
        <ul>
          {#each needs as a (a.server + a.id)}
            <li>
              <button type="button" class={[a.tone]} onclick={() => (pick = { server: a.server, id: a.id, n: (pick?.n ?? 0) + 1 })}>
                <b>{a.name}{served.length > 1 ? ` · ${a.label}` : ''}</b><span title={a.reasons.join('; ')}>{#each a.reasons as r, i (i)}{i ? '; ' : ''}{#if r.startsWith(BEHIND)}{#each a.behind as st (st)}<i class="behind"><ProductIcon name={st} size={14} /></i>{/each}{/if}{r}{/each}</span>
              </button>
            </li>
          {/each}
        </ul>
      {/if}
    </section>
  {/if}
  <PhoneNote />
  <ThisComputer offer />
  {#if error}<p class="note err">{error}</p>{/if}
  {#if settingError}<p class="note err">{settingError}</p>{/if}
  {#if view && !view.servers.length}
    <Panel title="Recce server">
      <p class="note">Full passes go to a Recce server, which hands each stage to a node that can run it.</p>
      <div class="acts"><button class="btn primary" onclick={() => (linking = true)}><Icon of={Plus} />Link a server</button></div>
    </Panel>
  {:else if view}
    {#each groups(view) as g (g.id)}
      <NodeGroup group={g} studioBuild={view.studio_build ?? null} {rented} {pick} onchanged={refresh} thisComputer={computesHere(view.this_computer ?? null) && g.id === view.this_computer?.server_id} />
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
  /* Under the heading, at the left, no wider than its words need: a full-width row for one line reads as an alarm. */
  .attn { width: min(100%, 560px); display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-2); }
  .attn h2 { display: flex; justify-content: space-between; gap: var(--sp-3); font-size: var(--fs-xs); font-weight: 600; letter-spacing: 0.1em; text-transform: uppercase; color: var(--text-dim); }
  .attn h2 span { font-weight: 400; letter-spacing: 0; text-transform: none; font-family: var(--mono); }
  .attn ul { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-1); }
  .attn button { display: flex; align-items: baseline; gap: var(--sp-3); width: 100%; padding: var(--sp-1) var(--sp-3); text-align: left; cursor: pointer; color: inherit; font: inherit; border: 1px solid var(--border); border-left: 3px solid var(--warn); border-radius: var(--r-2); background: var(--bg-raised); }
  .attn button:hover { background: var(--bg-hover); }
  .attn button.bad { border-left-color: var(--error); }
  .attn b { font-weight: 500; white-space: nowrap; }
  .attn .behind { display: inline-flex; margin-right: var(--sp-1); vertical-align: -2px; color: var(--warn-ink); }
  /* One line each: the node's detail, a press away, says it in full. */
  .attn span { flex: 1; min-width: 0; color: var(--text-dim); font-size: var(--fs-sm); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
