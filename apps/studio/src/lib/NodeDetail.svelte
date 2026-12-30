<script lang="ts">
  // Everything known of one node, and the owner's commands to it, beside or below the table.
  import { onMount } from 'svelte';
  import type { RenderNode } from './api.ts';
  import { nodeDot, nodeWords } from './workflows.ts';
  import { tasksWords, type Actions } from './servers.ts';
  import { holdsRows } from './care.ts';
  import { agoWords, stageName } from './nodeTable.ts';
  import type { WarnedNode } from './usage.ts';
  import NodeCare from './NodeCare.svelte';
  import NodeScores from './NodeScores.svelte';
  import Icon from './Icon.svelte';
  import ProductIcon from './ProductIcon.svelte';
  import Warning from 'phosphor-svelte/lib/WarningIcon';
  import Info from 'phosphor-svelte/lib/InfoIcon';
  import X from 'phosphor-svelte/lib/XIcon';

  let {
    server,
    node: n,
    studioBuild,
    can,
    takeFocus,
    onchanged,
    onact,
    onunpair,
    onclose
  }: {
    server: string;
    node: WarnedNode;
    studioBuild: string | null;
    can: Actions;
    takeFocus: boolean;
    onchanged: () => Promise<void>;
    onact: (n: RenderNode, action: 'pause' | 'resume') => Promise<void>;
    onunpair: (n: RenderNode) => Promise<void>;
    onclose: () => void;
  } = $props();

  let root = $state<HTMLElement>();
  let heading = $state<HTMLElement>();
  onMount(() => {
    if (takeFocus) heading?.focus({ preventScroll: true });
    root?.scrollIntoView({ block: 'nearest' });
  });

  function keys(e: KeyboardEvent) {
    // A dialog's Escape closes the dialog only.
    if (e.key === 'Escape' && !(e.target as Element).closest('dialog')) onclose();
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<aside bind:this={root} aria-label="Node {n.name}" onkeydown={keys}>
  <header>
    <span class={['dot', nodeDot(n)]} aria-hidden="true"></span>
    <div class="titles">
      <h3 bind:this={heading} tabindex="-1">{n.name}</h3>
      <span class="dim">{nodeWords(n)}</span>
    </div>
    <button class="iconbtn" type="button" aria-label="Close the node's detail" title="Close" onclick={onclose}><Icon of={X} /></button>
  </header>

  <section>
    <h4>Machine</h4>
    <dl>
      <dt>Machine</dt><dd>{n.machine.os ?? '?'} {n.machine.arch ?? ''}, {n.machine.cores ?? '?'} cores</dd>
      <dt>Memory</dt><dd>{n.memory_gb ?? '?'} GB allowed{n.machine.memory_total_gb ? ` of ${n.machine.memory_total_gb}` : ''}{n.machine.defaults?.includes('memory') ? ' (the default for this machine)' : ''}</dd>
      <dt>Can run</dt><dd>{n.backends.join(', ')}{n.machine.tools?.length ? ` · ${n.machine.tools.join(', ')}` : ''}</dd>
      <dt>Last seen</dt><dd>{agoWords(n.last_seen_s)}</dd>
      <dt>Build</dt><dd>{n.machine.build ?? 'from a checkout'}{#if studioBuild && n.machine.build && n.machine.build !== studioBuild}<span class="err"> · this Studio ships {studioBuild}: run the install line again</span>{/if}</dd>
      {#if can.steer && n.holds}
        {#each holdsRows(n.holds) as [name, value] (name)}<dt>{name}</dt><dd>{value}</dd>{/each}
      {/if}
    </dl>
  </section>

  <section>
    <h4>Work</h4>
    <dl>
      <dt>Doing</dt>
      <dd>{#if n.task}<span class="now"><ProductIcon name={n.task.stage} size={14} /></span>{stageName(n.task.stage)} (<span class="mono">{n.task.stage}</span>) for <span class="mono">{n.task.job_id}</span>{n.task.attempts > 1 ? ` (attempt ${n.task.attempts})` : ''}{:else}no task{/if}</dd>
      <dt>Offers</dt>
      <dd class="chips">
        {#each n.stages as st (st)}
          {#if n.behind?.includes(st)}<span class="chip small mono behind" title="Older than the server{n.versions?.[st] ? `: version ${n.versions[st]}` : ''}"><Icon of={Warning} size={12} /><ProductIcon name={st} size={12} />{st}</span>
          {:else}<span class="chip small mono"><ProductIcon name={st} size={12} />{st}</span>{/if}
        {/each}
      </dd>
      {#if tasksWords(n)}<dt>Tasks</dt><dd>{tasksWords(n)}</dd>{/if}
      {#if n.speed}<dt>Speed</dt><dd>{n.speed.rating ?? 'no other node to compare with'}{#each n.speed.stages as s (s.stage)}<span class="rate"><ProductIcon name={s.stage} size={14} /><span>{s.words}</span></span>{/each}</dd>{/if}
    </dl>
    {#if n.marked_down}<p class="advice warn"><Icon of={Warning} /><span>{n.marked_down.words}</span></p>{/if}
    {#if n.behind?.length}<p class="advice warn"><Icon of={Warning} /><span>Older than the server for: {n.behind.join(', ')}. {can.pair ? 'Run the install line again.' : 'Its owner updates it.'}</span></p>{/if}
    {#if n.warning}<p class="advice warn"><Icon of={Warning} /><span>{n.warning}</span></p>{/if}
    {#if n.role === null && can.pair}<p class="advice"><Icon of={Info} /><span>Paired before roles: run the install line again to renew its pairing</span></p>{/if}
    {#if can.steer}<NodeScores {server} scope="A setting of the server, for all its nodes." />{/if}
  </section>

  {#if can.steer}
    <section>
      <h4>Care</h4>
      <NodeCare {server} node={n} {onchanged} />
      <div class="acts">
        {#if n.state === 'paused'}
          <button class="btn small" onclick={() => onact(n, 'resume')}>Resume</button>
        {:else}
          <button class="btn small" onclick={() => onact(n, 'pause')} disabled={n.state === 'offline'}>Pause</button>
        {/if}
        <button class="btn small danger" onclick={() => onunpair(n)}>Unpair</button>
      </div>
    </section>
  {/if}
</aside>

<style>
  aside { border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-panel); min-width: 0; align-self: start; }
  header { display: flex; align-items: center; gap: var(--sp-2); padding: var(--sp-3) var(--sp-4); }
  .titles { flex: 1; min-width: 0; display: grid; }
  h3 { font-size: var(--fs-xl); overflow-wrap: anywhere; }
  section { border-top: 1px solid var(--border); padding: var(--sp-4); display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); }
  h4 { margin: 0; font-size: var(--fs-xs); font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--text-faint); }
  dl { display: grid; grid-template-columns: 112px minmax(0, 1fr); gap: var(--sp-2) var(--sp-3); align-items: baseline; margin: 0; }
  dt { color: var(--text-dim); }
  dd { margin: 0; min-width: 0; overflow-wrap: anywhere; }
  .chips { display: flex; flex-wrap: wrap; gap: var(--sp-1); }
  .chips .chip { gap: var(--sp-1); }
  .chip.behind { color: var(--warn-ink); border-color: var(--warn-ink); }
  .rate { display: flex; align-items: flex-start; gap: var(--sp-1); color: var(--text-dim); }
  .now { display: inline-flex; margin-right: var(--sp-1); vertical-align: -2px; color: var(--accent-ink); }
  .dot { width: 9px; height: 9px; border-radius: 50%; flex: none; background: var(--text-faint); }
  .dot.idle { background: var(--truth); }
  .dot.busy { background: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .dot.paused { background: var(--warn); }
  .dot.offline { background: var(--error); }
  .advice { display: flex; align-items: flex-start; gap: var(--sp-2); color: var(--text-dim); font-size: var(--fs-sm); line-height: 1.45; overflow-wrap: anywhere; }
  .advice.warn { color: var(--warn-ink); }
  .acts { display: flex; gap: var(--sp-2); flex-wrap: wrap; }
  .btn.danger { color: var(--error-ink); }
  .err { color: var(--error-ink); }
</style>
