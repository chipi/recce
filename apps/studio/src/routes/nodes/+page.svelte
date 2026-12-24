<script lang="ts">
  // Render nodes: the Recce server this Studio uses, the pipeline and which node runs each stage,
  // every node's health and work, the queue, and pairing a new node (RFC-0020). A node is never
  // reached directly: pause, resume and unpair go to the server, and the node learns of them the
  // next time it asks for work, within a few seconds.
  import { onMount } from 'svelte';
  import { api, type NodesView, type RenderNode, type ServerLink } from '#lib/api.ts';
  import Page from '#lib/ui/Page.svelte';
  import Panel from '#lib/ui/Panel.svelte';

  let link = $state<ServerLink | null>(null);
  let view = $state<NodesView | null>(null);
  let error = $state('');
  let server = $state('');
  let token = $state('');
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
  const stateWords: Record<string, string> = { idle: 'Idle', busy: 'Working', paused: 'Paused', offline: 'Offline' };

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
      link = await api.saveServer(server.trim(), token.trim());
      token = '';
      await refresh();
    } catch (err) {
      error = (err as Error).message;
    }
  }
  async function act(n: RenderNode, action: 'pause' | 'resume') {
    await api.nodeAction(n.id, action);
    await refresh();
  }
  async function unpair(n: RenderNode) {
    if (!confirm(`Unpair ${n.name}? It stops taking work; pairing it again needs a new code.`)) return;
    await api.unpairNode(n.id);
    await refresh();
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
    return (view?.nodes ?? []).filter((n) => n.stages.includes(stage) && (n.state === 'idle' || n.state === 'busy'));
  }
  function ago(s: number) {
    return s < 60 ? `${Math.round(s)} s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
  }
</script>

<Page title="Render nodes" lede="The machines that make the full pass's products: what each can run, what it is doing, and what is waiting." wide>
  {#if error}<p class="note err">{error}</p>{/if}

  {#if link && !link.server}
    <Panel title="Recce server">
      <form class="form" onsubmit={connect}>
        <p class="note">The Studio sends full passes to one Recce server, which hands each stage to a node that can run it.</p>
        <label class="field">Server address<input class="input mono" required placeholder="http://host:8711" bind:value={server} /></label>
        <label class="field">Server token<input class="input mono" type="password" required bind:value={token} /></label>
        <div class="acts"><button class="btn primary" type="submit">Connect</button></div>
      </form>
    </Panel>
  {:else if link}
    <div class="serverline">
      <span class={['dot', link.reachable ? 'ok' : 'bad']}></span>
      <b>{link.name ?? 'Recce server'}</b>
      <span class="mono faint">{link.server}</span>
      {#if !link.reachable}<span class="err">not answering{link.error ? `: ${link.error}` : ''}</span>{/if}
      <button class="btn small" onclick={async () => { await api.forgetServer(); await refresh(); }}>Change</button>
    </div>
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
            <span class="who">{runners(p.stage).map((n) => n.name).join(', ') || 'no node online'}</span>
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
          <div class="chips">{#each n.stages as st (st)}<span class="chip mono">{st}</span>{/each}</div>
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
              <tr>
                <td class="mono">{q.stage}</td><td class="mono">{q.job_id}</td><td>{ago(q.waiting_s).replace(' ago', '')}</td>
                <td>{q.need_gb} GB</td><td class={[!q.can_run.length && 'err']}>{q.can_run.join(', ') || 'no node: it waits'}</td>
              </tr>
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
            {#if i.via === 'server'}<p class="note">Or, for a node that reaches only the Recce server (a private network; no certificate pin):</p>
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
  .btn.danger { color: var(--error-ink); }
  .queue { width: 100%; border-collapse: collapse; font-size: 13px; }
  .queue th, .queue td { text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--border); }
  .cmd { background: var(--bg-field); padding: var(--sp-3); border-radius: var(--r-2); overflow-x: auto; font-size: 12px; white-space: pre; }
  .line { display: flex; gap: var(--sp-2); align-items: start; min-width: 0; }
  .line .cmd { flex: 1; min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; margin: 0; }
  .code { font-size: var(--fs-xl); letter-spacing: .08em; }
  .err { color: var(--error-ink); }
  .form { display: grid; gap: var(--sp-3); }
</style>
