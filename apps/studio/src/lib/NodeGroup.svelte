<script lang="ts">
  // One server's group on the Render nodes page: which node runs each stage, every node's health
  // and work, the queue and, for the server's owner, its members and pairing a new node. A node is
  // never reached directly: what is asked goes to its server.
  import { api, type RenderNode, type ServerNodes } from './api.ts';
  import { offers, stateWords } from './workflows.ts';
  import { actionsFor, roleWords, tasksWords } from './servers.ts';
  import InviteStudio from './InviteStudio.svelte';
  import Members from './Members.svelte';
  import MyUse from './MyUse.svelte';
  import QueueSettings from './QueueSettings.svelte';
  import type { StandingTask, WarnedNode } from './usage.ts';
  import Icon from './Icon.svelte';
  import Warning from 'phosphor-svelte/lib/WarningIcon';
  import Info from 'phosphor-svelte/lib/InfoIcon';
  import Users from 'phosphor-svelte/lib/UsersIcon';
  import UserPlus from 'phosphor-svelte/lib/UserPlusIcon';
  import Queue from 'phosphor-svelte/lib/QueueIcon';
  import Panel from './ui/Panel.svelte';
  import Banner from './ui/Banner.svelte';

  let { group, studioBuild, onchanged }: { group: ServerNodes; studioBuild: string | null; onchanged: () => Promise<void> } = $props();

  const can = $derived(actionsFor(group.role));
  let opened = $state<'invite' | 'members' | 'queue' | null>(null);
  let refused = $state('');
  let pairing = $state<Awaited<ReturnType<typeof api.nodePairCode>> | null>(null);
  let copied = $state('');
  let pairError = $state('');
  async function copy(line: string) {
    await navigator.clipboard.writeText(line);
    copied = line;
    setTimeout(() => (copied = ''), 2000);
  }
  // The full pass in order: what each stage makes, and which products need it.
  const pipeline = [
    { stage: 'mesh/tsdf', what: 'Fuse the depth into a surface', product: 'Textured mesh' },
    { stage: 'mesh/textured', what: 'Paint it from the photographs', product: 'Textured mesh' },
    { stage: 'sfm/colmap', what: 'Camera model from the photographs', product: 'Dense mesh, splat' },
    { stage: 'mesh/openmvs', what: 'Dense mesh (OpenMVS)', product: 'Dense mesh' },
    { stage: 'splat/brush', what: 'Gaussian splat (Brush, GPU)', product: 'Splat' },
    { stage: 'datasheet/full', what: 'The datasheet', product: 'Every pass' }
  ];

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
  function runners(stage: string) {
    return group.nodes.filter((n) => offers(n, stage) && (n.state === 'idle' || n.state === 'busy'));
  }
  function nobody(stage: string) {
    const older = group.nodes.some((n) => (n.state === 'idle' || n.state === 'busy') && n.behind?.includes(stage));
    return older ? 'only nodes older than the server' : 'no node online';
  }
  function ago(s: number) {
    return s < 60 ? `${Math.round(s)} s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
  }
</script>

<section class="group" aria-label={group.label}>
  <header class="serverline">
    <span class={['dot', group.reachable ? 'ok' : 'bad']}></span>
    <h2>{group.label}</h2>
    <span class="chip">{roleWords[group.role]}</span>
    <span class={group.reachable ? 'faint' : 'err'}>{group.reachable ? 'answering' : `not answering${group.error ? `: ${group.error}` : ''}`}</span>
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
    <Panel title="Pipeline" meta="who runs each stage now">
      <ol class="pipe">
        <li class="fixed"><b>Capture</b><span>The phone</span></li>
        <li class="fixed"><b>Preview</b><span>This Studio, live</span></li>
        {#each pipeline as p (p.stage)}
          <li class={[runners(p.stage).length === 0 && 'none']}>
            <b>{p.what}</b>
            <span class="mono faint">{p.stage}</span>
            <span class="who">{runners(p.stage).map((n) => n.name).join(', ') || nobody(p.stage)}</span>
            <span class="faint small">{p.product}</span>
          </li>
        {/each}
      </ol>
    </Panel>

    <div class="cards">
      {#each group.nodes as WarnedNode[] as n (n.id)}
        <article class={['card', n.state]}>
          <header>
            <span class={['dot', n.state]}></span>
            <h3>{n.name}</h3>
            <span class="state">{stateWords[n.state]}</span>
          </header>
          {#if n.task}
            <p class="task">Running <b class="mono">{n.task.stage}</b> for <span class="mono">{n.task.job_id}</span>{n.task.attempts > 1 ? ` (attempt ${n.task.attempts})` : ''}</p>
          {/if}
          {#if n.marked_down}<p class="advice warn"><Icon of={Warning} /><span>{n.marked_down.words}</span></p>{/if}
          <dl class="kv">
            <dt>Machine</dt><dd>{n.machine.os ?? '?'} {n.machine.arch ?? ''}, {n.machine.cores ?? '?'} cores</dd>
            <dt>Memory</dt><dd>{n.memory_gb ?? '?'} GB allowed{n.machine.memory_total_gb ? ` of ${n.machine.memory_total_gb}` : ''}</dd>
            <dt>Can run</dt><dd>{n.backends.join(', ')}{n.machine.tools?.length ? ` · ${n.machine.tools.join(', ')}` : ''}</dd>
            <dt>Last seen</dt><dd>{ago(n.last_seen_s)}</dd>
            <dt>Build</dt><dd class="mono">{n.machine.build ?? 'from a checkout'}{#if studioBuild && n.machine.build && n.machine.build !== studioBuild}<span class="err"> · this Studio ships {studioBuild}: run the install line again</span>{/if}</dd>
            {#if tasksWords(n)}<dt>Tasks</dt><dd>{tasksWords(n)}</dd>{/if}
            {#if n.speed}<dt>Speed</dt><dd>{n.speed.rating ?? 'no other node to compare with'}{#each n.speed.stages as s (s.stage)}<span class="rate">{s.words}</span>{/each}</dd>{/if}
          </dl>
          <div class="chips">
            {#each n.stages as st (st)}
              {#if n.behind?.includes(st)}<span class="chip mono behind" title="Older than the server{n.versions?.[st] ? `: version ${n.versions[st]}` : ''}"><Icon of={Warning} size={12} />{st}</span>
              {:else}<span class="chip mono">{st}</span>{/if}
            {/each}
          </div>
          {#if n.behind?.length}<p class="advice warn"><Icon of={Warning} /><span>Older than the server for: {n.behind.join(', ')}. {can.pair ? 'Run the install line again.' : 'Its owner updates it.'}</span></p>{/if}
          {#if n.warning}<p class="advice warn"><Icon of={Warning} /><span>{n.warning}</span></p>{/if}
          {#if n.role === null && can.pair}<p class="advice"><Icon of={Info} /><span>Paired before roles: run the install line again to renew its pairing</span></p>{/if}
          {#if can.steer}
          <div class="acts">
            {#if n.state === 'paused'}
              <button class="btn small" onclick={() => act(n, 'resume')}>Resume</button>
            {:else}
              <button class="btn small" onclick={() => act(n, 'pause')} disabled={n.state === 'offline'}>Pause</button>
            {/if}
            <button class="btn small danger" onclick={() => unpair(n)}>Unpair</button>
          </div>
          {/if}
        </article>
      {:else}
        <p class="note">No node has paired with this server yet.</p>
      {/each}
    </div>

    <Panel title="Queue" meta={group.queue.length ? `${group.queue.length} waiting` : 'empty'}>
      {#if group.queue.length}
        <table class="queue">
          <thead><tr><th>Stage</th><th>Job</th><th>Waiting</th><th>Needs</th><th>Can run it now</th></tr></thead>
          <tbody>
            {#each group.queue as StandingTask[] as q (q.job_id + q.stage)}
              {const why = $derived(q.reason ?? q.standing)}
              <tr class={[why && 'explained']}>
                <td class="mono">{q.stage}</td><td class="mono">{q.job_id}</td><td data-label="waiting">{ago(q.waiting_s).replace(' ago', '')}</td>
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

    {#if can.pair}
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
            <div class="line">
              <pre class="mono cmd">{i.line}</pre>
              <button class="btn small" onclick={() => copy(i.line)}>{copied === i.line ? 'Copied' : 'Copy'}</button>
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
  .group { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-4); min-width: 0; }
  .group + :global(.group) { border-top: 1px solid var(--border-strong); padding-top: var(--sp-6); }
  .chip { font-size: var(--fs-sm); }
  .dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; background: var(--text-faint); flex: none; }
  .dot.ok, .dot.idle { background: var(--truth); }
  .dot.busy { background: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .dot.paused { background: var(--warn); }
  .dot.bad, .dot.offline { background: var(--error); }
  .pipe { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: var(--sp-2); }
  .pipe li { border: 1px solid var(--border); border-radius: var(--r-2); padding: var(--sp-2) var(--sp-3); display: grid; gap: 2px; min-width: 0; background: var(--bg-raised); }
  .pipe li.fixed { background: transparent; border-style: dashed; }
  .pipe li.none { border-color: var(--error); }
  .pipe .who { color: var(--accent-ink); font-size: 13px; overflow-wrap: anywhere; }
  .pipe li.none .who { color: var(--error-ink); }
  .small { font-size: 12px; }
  .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 300px), 1fr)); gap: var(--sp-3); }
  .card { border: 1px solid var(--border); border-radius: var(--r-3); padding: var(--sp-4); background: var(--bg-panel); display: grid; gap: var(--sp-3); min-width: 0; }
  .card.busy { border-color: var(--accent); }
  .card.offline { opacity: .7; }
  .card header { display: flex; align-items: center; gap: var(--sp-2); }
  .card h3 { font-size: var(--fs-md); margin: 0; }
  .card .state { margin-left: auto; color: var(--text-dim); font-size: 12px; }
  .task { margin: 0; font-size: 13px; overflow-wrap: anywhere; }
  .chips { display: flex; flex-wrap: wrap; gap: 4px; }
  .rate { display: block; color: var(--text-dim); }
  .chips .chip { font-size: 11px; padding: 1px 6px; border: 1px solid var(--border); border-radius: 999px; color: var(--text-dim); }
  .acts { display: flex; gap: var(--sp-2); flex-wrap: wrap; }
  .chip.behind { display: inline-flex; align-items: center; gap: var(--sp-1); color: var(--warn-ink); border-color: var(--warn-ink); }
  .advice { display: flex; align-items: flex-start; gap: var(--sp-2); color: var(--text-dim); font-size: var(--fs-sm); line-height: 1.45; overflow-wrap: anywhere; }
  .advice.warn { color: var(--warn-ink); }
  .queue tr.explained td { border-bottom: 0; }
  .queue td.why { color: var(--text-dim); overflow-wrap: anywhere; }
  .btn.danger { color: var(--error-ink); }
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
