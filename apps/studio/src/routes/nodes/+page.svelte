<script lang="ts">
  // Render nodes: the Recce server this Studio uses, the pipeline and which node runs each stage,
  // every node's health and work, the queue, and pairing a new node (RFC-0020). A node is never
  // reached directly: pause, resume and unpair go to the server, and the node learns of them the
  // next time it asks for work, within a few seconds.
  import { onMount } from 'svelte';
  import { api, type NodesView, type RenderNode, type ServerLink } from '#lib/api.ts';
  import { offers, stateWords } from '#lib/workflows.ts';
  import Icon from '#lib/Icon.svelte';
  import Warning from 'phosphor-svelte/lib/WarningIcon';
  import Info from 'phosphor-svelte/lib/InfoIcon';
  import Page from '#lib/ui/Page.svelte';
  import Panel from '#lib/ui/Panel.svelte';
  import Banner from '#lib/ui/Banner.svelte';

  let link = $state<ServerLink | null>(null);
  let view = $state<NodesView | null>(null);
  let error = $state('');
  // Kept apart from `error`, which every poll clears.
  let refused = $state('');
  let server = $state('');
  let token = $state('');
  let pin = $state('');
  const overTls = $derived(server.trim().startsWith('https://'));
  let pairing = $state<Awaited<ReturnType<typeof api.nodePairCode>> | null>(null);
  let copied = $state('');
  async function copy(line: string) {
    await navigator.clipboard.writeText(line);
    copied = line;
    setTimeout(() => (copied = ''), 2000);
  }
  let pairError = $state('');

  // The full pass in order: what each stage makes, and which products need it.
  const pipeline = [
    { stage: 'mesh/tsdf', what: 'Fuse the depth into a surface', product: 'Textured mesh' },
    { stage: 'mesh/textured', what: 'Paint it from the photographs', product: 'Textured mesh' },
    { stage: 'sfm/colmap', what: 'Camera model from the photographs', product: 'Dense mesh, splat' },
    { stage: 'mesh/openmvs', what: 'Dense mesh (OpenMVS)', product: 'Dense mesh' },
    { stage: 'splat/brush', what: 'Gaussian splat (Brush, GPU)', product: 'Splat' },
    { stage: 'datasheet/full', what: 'The datasheet', product: 'Every pass' }
  ];

  async function refresh() {
    try {
      link = await api.serverLink();
      view = link.server && link.reachable ? await api.nodes() : null;
      error = '';
    } catch (e) {
      error = (e as Error).message;
    }
  }
  onMount(() => {
    void refresh();
    const t = setInterval(refresh, 3000);
    return () => clearInterval(t);
  });

  async function connect(e: Event) {
    e.preventDefault();
    try {
      link = await api.saveServer(server.trim(), token.trim(), overTls ? pin.trim() : '');
      token = '';
      await refresh();
    } catch (err) {
      error = (err as Error).message;
    }
  }
  async function guarded(run: () => Promise<unknown>) {
    refused = '';
    try {
      await run();
    } catch (e) {
      refused = (e as Error).message;
    }
    await refresh();
  }
  const act = (n: RenderNode, action: 'pause' | 'resume') => guarded(() => api.nodeAction(n.id, action));
  async function unpair(n: RenderNode) {
    if (!confirm(`Unpair ${n.name}? It stops taking work; pairing it again needs a new code.`)) return;
    await guarded(() => api.unpairNode(n.id));
  }
  async function newCode() {
    pairError = '';
    try {
      pairing = await api.nodePairCode();
    } catch (e) {
      pairError = (e as Error).message;
    }
  }
  function runners(stage: string) {
    return (view?.nodes ?? []).filter((n) => offers(n, stage) && (n.state === 'idle' || n.state === 'busy'));
  }
  function nobody(stage: string) {
    const older = view?.nodes.some((n) => (n.state === 'idle' || n.state === 'busy') && n.behind?.includes(stage));
    return older ? 'only nodes older than the server' : 'no node online';
  }
  function ago(s: number) {
    return s < 60 ? `${Math.round(s)} s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
  }
</script>

<Page title="Render nodes" lede="The machines that make the full pass's products: what each can run, what it is doing, and what is waiting." wide>
  {#if error}<p class="note err">{error}</p>{/if}
  {#if refused}
    <!-- The button that was refused may be far below. -->
    <div {@attach (el) => el.scrollIntoView({ block: 'nearest' })}><Banner ondismiss={() => (refused = '')}>{refused}</Banner></div>
  {/if}

  {#if link && !link.server}
    <Panel title="Recce server">
      <form class="form" onsubmit={connect}>
        <p class="note">The Studio sends full passes to one Recce server, which hands each stage to a node that can run it.</p>
        <label class="field">Server address<input class="input mono" required placeholder="https://host:8711" bind:value={server} /></label>
        <label class="field">Server token<input class="input mono" type="password" required bind:value={token} /></label>
        {#if overTls}<label class="field">Certificate pin<input class="input mono" placeholder="sha256/…, as the server prints it" bind:value={pin} /></label>{/if}
        <div class="acts"><button class="btn primary" type="submit">Connect</button></div>
      </form>
    </Panel>
  {:else if link}
    <div class="serverline">
      <span class={['dot', link.reachable ? 'ok' : 'bad']}></span>
      <b>{link.name ?? 'Recce server'}</b>
      <span class="mono faint">{link.server}</span>
      {#if !link.reachable}<span class="err">not answering{link.error ? `: ${link.error}` : ''}</span>{/if}
      <button class="btn small" onclick={() => guarded(api.forgetServer)}>Change</button>
    </div>
    {#if link.server?.startsWith('http://')}<p class="note">The connection to this server is not encrypted by Recce.</p>{/if}
  {/if}

  {#if view}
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
      {#each view.nodes as n (n.id)}
        <article class={['card', n.state]}>
          <header>
            <span class={['dot', n.state]}></span>
            <h3>{n.name}</h3>
            <span class="state">{stateWords[n.state]}</span>
          </header>
          {#if n.task}
            <p class="task">Running <b class="mono">{n.task.stage}</b> for <span class="mono">{n.task.job_id}</span>{n.task.attempts > 1 ? ` (attempt ${n.task.attempts})` : ''}</p>
          {/if}
          <dl class="kv">
            <dt>Machine</dt><dd>{n.machine.os ?? '?'} {n.machine.arch ?? ''}, {n.machine.cores ?? '?'} cores</dd>
            <dt>Memory</dt><dd>{n.memory_gb ?? '?'} GB allowed{n.machine.memory_total_gb ? ` of ${n.machine.memory_total_gb}` : ''}</dd>
            <dt>Can run</dt><dd>{n.backends.join(', ')}{n.machine.tools?.length ? ` · ${n.machine.tools.join(', ')}` : ''}</dd>
            <dt>Last seen</dt><dd>{ago(n.last_seen_s)}</dd>
            <dt>Build</dt><dd class="mono">{n.machine.build ?? 'from a checkout'}{#if view.studio_build && n.machine.build && n.machine.build !== view.studio_build}<span class="err"> · this Studio ships {view.studio_build}: run the install line again</span>{/if}</dd>
            <dt>Tasks</dt><dd>{n.done} done{n.failed ? `, ${n.failed} failed` : ''}</dd>
          </dl>
          <div class="chips">
            {#each n.stages as st (st)}
              {#if n.behind?.includes(st)}<span class="chip mono behind" title="Older than the server{n.versions?.[st] ? `: version ${n.versions[st]}` : ''}"><Icon of={Warning} size={12} />{st}</span>
              {:else}<span class="chip mono">{st}</span>{/if}
            {/each}
          </div>
          {#if n.behind?.length}<p class="advice warn"><Icon of={Warning} /><span>Older than the server for: {n.behind.join(', ')}. Run the install line again.</span></p>{/if}
          {#if n.role === null}<p class="advice"><Icon of={Info} /><span>Paired before roles: run the install line again to renew its pairing</span></p>{/if}
          <div class="acts">
            {#if n.state === 'paused'}
              <button class="btn small" onclick={() => act(n, 'resume')}>Resume</button>
            {:else}
              <button class="btn small" onclick={() => act(n, 'pause')} disabled={n.state === 'offline'}>Pause</button>
            {/if}
            <button class="btn small danger" onclick={() => unpair(n)}>Unpair</button>
          </div>
        </article>
      {:else}
        <p class="note">No node has paired with this server yet.</p>
      {/each}
    </div>

    <Panel title="Queue" meta={view.queue.length ? `${view.queue.length} waiting` : 'empty'}>
      {#if view.queue.length}
        <table class="queue">
          <thead><tr><th>Stage</th><th>Job</th><th>Waiting</th><th>Needs</th><th>Can run it now</th></tr></thead>
          <tbody>
            {#each view.queue as q (q.job_id + q.stage)}
              <tr class={[q.reason && 'explained']}>
                <td class="mono">{q.stage}</td><td class="mono">{q.job_id}</td><td data-label="waiting">{ago(q.waiting_s).replace(' ago', '')}</td>
                <td data-label="needs">{q.need_gb} GB</td><td class={[!q.can_run.length && 'err']} data-label="can run:">{q.can_run.join(', ') || 'no node: it waits'}</td>
              </tr>
              {#if q.reason}<tr><td colspan="5" class="why">{q.reason}</td></tr>{/if}
            {/each}
          </tbody>
        </table>
      {:else}
        <p class="note">Nothing is waiting. Tasks are taken oldest first, each by the first live node that offers its stage and has the memory for it.</p>
      {/if}
    </Panel>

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
</Page>

<style>
  .serverline { display: flex; align-items: center; gap: var(--sp-2); flex-wrap: wrap; min-width: 0; }
  .serverline .btn { margin-left: auto; }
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
  .chip { font-size: 11px; padding: 1px 6px; border: 1px solid var(--border); border-radius: 999px; color: var(--text-dim); }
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
  .form { display: grid; gap: var(--sp-3); }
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
