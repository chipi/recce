<script lang="ts">
  import CopyButton from './CopyButton.svelte';
  // One server's group on the Render nodes page: the pipeline, what needs attention, the nodes and
  // one's detail, the queue and, for the server's owner, its members and pairing a new node. A node
  // is never reached directly: what is asked goes to its server.
  import { tick } from 'svelte';
  import { api, type RenderNode, type ServerNodes } from './api.ts';
  import { actionsFor, roleWords } from './servers.ts';
  import { agoWords, attention, pipelineCells } from './nodeTable.ts';
  import PipelinePicture from './PipelinePicture.svelte';
  import NodeTable from './NodeTable.svelte';
  import NodeDetail from './NodeDetail.svelte';
  import InviteStudio from './InviteStudio.svelte';
  import Members from './Members.svelte';
  import MyUse from './MyUse.svelte';
  import QueueSettings from './QueueSettings.svelte';
  import type { StandingTask, WarnedNode } from './usage.ts';
  import Icon from './Icon.svelte';
  import Warning from 'phosphor-svelte/lib/WarningIcon';
  import Users from 'phosphor-svelte/lib/UsersIcon';
  import UserPlus from 'phosphor-svelte/lib/UserPlusIcon';
  import Queue from 'phosphor-svelte/lib/QueueIcon';
  import ProductIcon from './ProductIcon.svelte';
  import Panel from './ui/Panel.svelte';
  import Banner from './ui/Banner.svelte';

  /** `rented`: the Studio's "Rented render nodes" setting. `pick`: a node the page's attention list asks to see; `n` tells one press from the next. */
  let { group, studioBuild, rented, pick = null, onchanged, thisComputer = false }: { group: ServerNodes; studioBuild: string | null; rented: boolean; pick?: { server: string; id: string; n: number } | null; onchanged: () => Promise<void>; thisComputer?: boolean } = $props();

  const can = $derived(actionsFor(group.role));
  let opened = $state<'invite' | 'members' | 'queue' | null>(null);
  let refused = $state('');
  let pairing = $state<Awaited<ReturnType<typeof api.nodePairCode>> | null>(null);
  let pairError = $state('');
  const nodes = $derived(group.nodes as WarnedNode[]);
  const cells = $derived(pipelineCells(nodes, group.queue));
  const needs = $derived(attention(nodes, studioBuild, can.pair));
  const needing = $derived(new Set(needs.map((a) => a.id)));
  let selected = $state<string | null>(null);
  let byKey = $state(false);
  const detail = $derived(nodes.find((n) => n.id === selected) ?? null);
  let root = $state<HTMLElement>();

  async function select(id: string | null, keyed: boolean) {
    const was = selected;
    byKey = keyed;
    selected = id;
    if (id !== null || !was) return;
    await tick();
    root?.querySelector<HTMLElement>(`tr[data-node="${CSS.escape(was)}"]`)?.focus();
  }

  $effect(() => {
    if (pick?.server !== group.id) return;
    void pick.n;
    selected = pick.id;
    byKey = false;
    root?.scrollIntoView({ block: 'start', behavior: 'smooth' });
  });

  async function guarded(run: () => Promise<unknown>) {
    refused = '';
    try {
      await run();
    } catch (e) {
      refused = (e as Error).message;
    }
    await onchanged();
  }
  const act = (n: RenderNode, action: 'pause' | 'resume') => guarded(() => api.nodeAction(group.id, n.id, action));
  async function unpair(n: RenderNode) {
    if (!confirm(`Unpair ${n.name}? It stops taking work; pairing it again needs a new code.`)) return;
    await guarded(() => api.unpairNode(group.id, n.id));
  }
  async function newCode() {
    pairError = '';
    try {
      pairing = await api.nodePairCode(group.id);
    } catch (e) {
      pairError = (e as Error).message;
    }
  }
</script>

<section class="group" aria-label={group.label} bind:this={root}>
  <header class="serverline">
    <span class={['dot', group.reachable ? 'ok' : 'bad']}></span>
    <h2>{group.label}</h2>
    <span class="chip">{roleWords[group.role]}</span>
    <span class={group.reachable ? 'faint' : 'err'}>{group.reachable ? 'answering' : `not answering${group.error ? `: ${group.error}` : ''}`}</span>
    <a class="faint" href="/settings#server">What it holds</a>
    {#if group.reachable && (can.invite || can.members)}
      <span class="tools">
        <button class="btn" aria-expanded={opened === 'invite'} onclick={() => (opened = opened === 'invite' ? null : 'invite')}><Icon of={UserPlus} />Invite a Studio</button>
        <button class="btn" aria-expanded={opened === 'members'} onclick={() => (opened = opened === 'members' ? null : 'members')}><Icon of={Users} />Members</button>
        <button class="btn" aria-expanded={opened === 'queue'} onclick={() => (opened = opened === 'queue' ? null : 'queue')}><Icon of={Queue} />Queue</button>
      </span>
    {/if}
  </header>
  {#if opened === 'invite'}<InviteStudio server={group.id} />
  {:else if opened === 'members'}<Members server={group.id} />
  {:else if opened === 'queue'}<QueueSettings server={group.id} />{/if}
  {#if group.reachable && group.role === 'member'}<MyUse server={group.id} queue={group.queue} />{/if}
  {#if refused}
    <!-- The button that was refused may be far below. -->
    <div {@attach (el) => el.scrollIntoView({ block: 'nearest' })}><Banner ondismiss={() => (refused = '')}>{refused}</Banner></div>
  {/if}

  {#if group.reachable}
    <!-- The detail is a column of its own from the top of the group, not a box beside the table. -->
    <div class={['body', detail && 'open']}>
    <div class="main">
    {#if rented && can.pair}
      <Panel title="Pools" meta="where nodes come from">
        <div class="pool">
          <b>Yours</b>
          <span>{nodes.length} paired {nodes.length === 1 ? 'node' : 'nodes'} · no cost</span>
        </div>
        <p class="note">Cloud accounts and GPU rental services are not built yet; RFC-0027 describes them.</p>
      </Panel>
    {/if}

    <Panel title="Pipeline" meta="who can run each stage now">
      <PipelinePicture {cells} own={group.role === 'member'} />
    </Panel>

    {#if nodes.length}
      <Panel title="Nodes" meta="choose a row for its detail">
        <div class="list"><NodeTable {nodes} {needing} {studioBuild} {selected} onselect={select} /></div>
      </Panel>
    {:else}
      <p class="note">No node has paired with this server yet.</p>
    {/if}
    </div>
    {#if detail}
      <div class="side">
        {#key detail.id}
          <NodeDetail server={group.id} node={detail} {studioBuild} {can} takeFocus={byKey} {onchanged} onact={act} onunpair={unpair} onclose={() => select(null, true)} />
        {/key}
      </div>
    {/if}
    </div>

    <Panel title="Queue" meta={group.queue.length ? `${group.queue.length} waiting` : 'empty'}>
      {#if group.queue.length}
        <table class="queue">
          <thead><tr><th>Stage</th><th>Job</th><th>Waiting</th><th>Needs</th><th>Can run it now</th></tr></thead>
          <tbody>
            {#each group.queue as StandingTask[] as q (q.job_id + q.stage)}
              {const why = $derived(q.reason ?? q.standing)}
              <tr class={[why && 'explained']}>
                <td class="mono"><span class={['of', !q.can_run.length && 'unable']}><ProductIcon name={q.stage} size={14} /></span>{q.stage}</td><td class="mono">{q.job_id}</td><td data-label="waiting">{agoWords(q.waiting_s).replace(' ago', '')}</td>
                <td data-label="needs">{q.need_gb} GB</td><td class={[!q.can_run.length && 'err']} data-label="can run:">{q.can_run.join(', ') || (q.reason ? 'it waits' : 'no node: it waits')}</td>
              </tr>
              {#if why}<tr><td colspan="5" class="why">{why}</td></tr>{/if}
            {/each}
          </tbody>
        </table>
      {:else}
        <p class="note">Nothing is waiting. A free node takes the oldest task it can run; where several members wait, the one who used the least time goes first.</p>
      {/if}
    </Panel>

    <!-- This computer's own server takes no other computer. -->
    {#if can.pair && !thisComputer}
    <Panel title="Add a node">
      <p class="note">One line on the machine to add (Linux or macOS): it installs this Studio's own build of Recce, checked by hash, pairs it with a one-time code, and starts the service that keeps it running. The node only connects out.</p>
      <div class="acts"><button class="btn primary" onclick={newCode}>Get a pairing code</button></div>
      {#if pairError}<p class="note err">{pairError}</p>{/if}
      {#if pairing}
        <p>Code <b class="mono code">{pairing.code}</b> <span class="faint">valid {Math.round(pairing.expires_in_s / 60)} min, once</span></p>
        {#if pairing.install.length}
          {#each pairing.install as i, k (i.studio)}
            {#if i.via === 'server'}<p class="note">Or, for a node that reaches only the Recce server{pairing.server.startsWith('http://') ? ' (not encrypted by Recce: for a private network)' : ''}:</p>
            {:else if k === 1}<p class="note">Or, if the node reaches this Studio at another address:</p>{/if}
            <div class="line" data-copyscope>
              <pre class="mono cmd" data-copy>{i.line}</pre>
              <CopyButton text={i.line} />
            </div>
          {/each}
          {#if pairing.install.every((i) => /\/\/(127\.|localhost|\[::1\])/.test(i.studio))}
            <p class="note err">This Studio answers only on this machine, so the line works only here. To add another machine, start the Studio with <span class="mono">--host</span> set to an address that machine can reach.</p>
          {/if}
          <p class="note">Build <span class="mono">{pairing.build}</span>. Options go at the end: <span class="mono">--name</span>, <span class="mono">--max-memory-gb 8</span>, <span class="mono">--threads 4</span>, <span class="mono">--stages</span> to narrow what it offers; on a Mac mini <span class="mono">--docker-context dev</span>. Run the line again to move a node to this Studio's current build.</p>
        {:else}
          <p class="note err">This Studio has no agent build to hand out: run <span class="mono">make dist</span> in its folder, then get a new code.</p>
        {/if}
      {/if}
    </Panel>
    {/if}
  {/if}
</section>

<style>
  .serverline { display: flex; align-items: center; gap: var(--sp-2); flex-wrap: wrap; min-width: 0; }
  .serverline h2 { font-size: var(--fs-xl); margin: 0; overflow-wrap: anywhere; }
  .tools { display: flex; flex-wrap: wrap; gap: var(--sp-2); margin-left: auto; }
  .tools .btn { height: 36px; }
  .group { scroll-margin-top: var(--sp-8); display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-4); min-width: 0; }
  .group + :global(.group) { border-top: 1px solid var(--border-strong); padding-top: var(--sp-6); }
  .chip { font-size: var(--fs-sm); }
  .dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; background: var(--text-faint); flex: none; }
  .dot.ok { background: var(--truth); }
  .dot.bad { background: var(--error); }
  .pool { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--sp-1) var(--sp-3); padding: var(--sp-3); border: 1px solid var(--border); border-radius: var(--r-2); background: var(--bg-raised); margin-bottom: var(--sp-2); }
  .pool span { color: var(--text-dim); }
  .body { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-4); align-items: start; min-width: 0; }
  .main { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-4); min-width: 0; }
  .side { min-width: 0; }
  .list { min-width: 0; }
  @media (min-width: 1100px) { .body.open { grid-template-columns: minmax(0, 1fr) 360px; } }
  .acts { display: flex; gap: var(--sp-2); flex-wrap: wrap; }
  .queue tr.explained td { border-bottom: 0; }
  .queue td.why { color: var(--text-dim); overflow-wrap: anywhere; }
  .of { display: inline-flex; margin-right: var(--sp-1); vertical-align: -2px; }
  .of.unable { color: var(--warn-ink); }
  .queue { width: 100%; border-collapse: collapse; font-size: 13px; }
  .queue th, .queue td { text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--border); }
  .cmd { background: var(--bg-field); padding: var(--sp-3); border-radius: var(--r-2); overflow-x: auto; font-size: 12px; white-space: pre; }
  .line { display: flex; gap: var(--sp-2); align-items: start; min-width: 0; }
  .line .cmd { flex: 1; min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; margin: 0; }
  .code { font-size: var(--fs-xl); letter-spacing: .08em; }
  .err { color: var(--error-ink); }
  /* Five columns do not fit a phone: each task becomes lines of its own, no name cut. */
  @media (max-width: 600px) {
    .queue, .queue tbody, .queue tr, .queue td { display: block; }
    .queue thead { display: none; }
    .queue tr { display: flex; flex-wrap: wrap; column-gap: var(--sp-3); border-bottom: 1px solid var(--border); }
    .queue tr.explained { border-bottom: 0; }
    .queue td { border: 0; padding: 2px 0; overflow-wrap: anywhere; }
    .queue td[data-label]::before { content: attr(data-label) ' '; color: var(--text-dim); }
    .queue td.why { flex-basis: 100%; }
    .queue tr:has(td.why) { border-bottom: 1px solid var(--border); }
  }
</style>
