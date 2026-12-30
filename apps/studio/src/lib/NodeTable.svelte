<script lang="ts">
  // One server's nodes, a row each, sorted and filtered here; a row opens the node's detail.
  import { agoWords, COLUMNS, doingWords, filterNodes, isBehind, NO_NODE_FILTER, nextSort, PIPELINE, sortNodes, squares, squaresWords, type NodeFilter, type Sort } from './nodeTable.ts';
  import { formatBytes } from './catalogs.ts';
  import { nodeDot, nodeWords, stateWords } from './workflows.ts';
  import type { WarnedNode } from './usage.ts';
  import ProductIcon from './ProductIcon.svelte';

  let {
    nodes,
    needing,
    studioBuild,
    selected,
    onselect
  }: {
    nodes: WarnedNode[];
    needing: ReadonlySet<string>;
    studioBuild: string | null;
    selected: string | null;
    onselect: (id: string | null, byKey: boolean) => void;
  } = $props();

  let filter = $state<NodeFilter>({ ...NO_NODE_FILTER });
  let sort = $state<Sort>({ key: 'state', dir: 'asc' });
  const rows = $derived(sortNodes(filterNodes(nodes, filter, needing), sort));

  function keys(e: KeyboardEvent, id: string) {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      onselect(id, true);
    } else if (e.key === 'Escape' && selected) onselect(null, true);
  }
</script>

<div class="filters">
  <input class="input search" type="search" placeholder="Search name or job" aria-label="Search by node name or job" bind:value={filter.text} />
  <select class="input" aria-label="State" bind:value={filter.state}>
    <option value="">Any state</option>
    {#each Object.entries(stateWords) as [id, words] (id)}<option value={id}>{words}</option>{/each}
  </select>
  {#if filter.stage}<ProductIcon name={filter.stage} on />{/if}
  <select class="input" aria-label="Offers stage" bind:value={filter.stage}>
    <option value="">Offers any stage</option>
    {#each PIPELINE as p (p.stage)}<option value={p.stage}>Offers: {p.name}</option>{/each}
  </select>
  <label class="check"><input type="checkbox" bind:checked={filter.attention} />Needs attention</label>
  <span class="count" role="status">{rows.length} of {nodes.length} {nodes.length === 1 ? 'node' : 'nodes'}</span>
</div>

<div class="scroll">
  <table aria-label="Render nodes">
    <thead>
      <tr>
        {#each COLUMNS as c (c.key)}
          <th scope="col" class={[c.right && 'r']} aria-sort={sort.key === c.key ? (sort.dir === 'asc' ? 'ascending' : 'descending') : undefined}>
            <button type="button" onclick={() => (sort = nextSort(sort, c.key))}>
              {c.label}<span class="arrow" aria-hidden="true">{sort.key === c.key ? (sort.dir === 'asc' ? '↑' : '↓') : ''}</span>
            </button>
          </th>
        {/each}
      </tr>
    </thead>
    <tbody>
      {#each rows as n (n.id)}
        <tr data-node={n.id} tabindex="0" class={[selected === n.id && 'sel']} aria-current={selected === n.id ? 'true' : undefined} onclick={() => onselect(n.id, false)} onkeydown={(e) => keys(e, n.id)}>
          <th scope="row"><span class={['dot', nodeDot(n)]} aria-hidden="true"></span>{n.name}</th>
          <td>{nodeWords(n)}</td>
          <td class={['doing', !n.task && 'faint']}>{#if n.task}<span class="now"><ProductIcon name={n.task.stage} size={14} /></span>{/if}{doingWords(n) || '—'}</td>
          <td>
            <span class="squares" role="img" aria-label={squaresWords(n)}>
              {#each squares(n) as s (s.stage)}<i class={s.kind} title={s.title}><ProductIcon name={s.stage} size={16} on={s.kind === 'running'} /></i>{/each}
            </span>
          </td>
          <td class="r" title={`${n.machine.memory_total_gb ? `allowed of ${n.machine.memory_total_gb} GB` : 'allowed'}${n.machine.defaults?.includes('memory') ? ', the default for this machine' : ''}`}>{n.memory_gb ?? '?'} GB</td>
          <td class="r">{#if n.holds}{formatBytes(n.holds.disk_free_bytes)}{:else}<span class="faint" title="Not told">—</span>{/if}</td>
          <td><span class="mono">{n.machine.build ?? 'checkout'}</span>{#if isBehind(n, studioBuild)} <span class="tag">behind</span>{/if}</td>
          <td class="r">{agoWords(n.last_seen_s)}</td>
        </tr>
      {:else}
        <tr class="none"><td colspan={COLUMNS.length}>No node matches these filters.</td></tr>
      {/each}
    </tbody>
  </table>
</div>
<p class="legend">
  <span>Stages, left to right:</span>
  {#each PIPELINE as p (p.stage)}<span class="key"><ProductIcon name={p.stage} size={14} />{p.name}</span>{/each}
  <span><i class="offers"></i>offers</span><span><i class="running"></i>running now</span><span><i class="behind"></i>older than the server</span><span><i class="none"></i>not offered</span>
</p>

<style>
  .filters { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); margin-bottom: var(--sp-3); }
  .filters .input { height: 36px; max-width: 100%; }
  .search { width: 13rem; }
  .check { display: inline-flex; align-items: center; gap: var(--sp-2); }
  .count { margin-left: auto; color: var(--text-dim); font-size: var(--fs-sm); }
  .scroll { overflow-x: auto; border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-panel); }
  table { width: 100%; border-collapse: collapse; font-size: var(--fs-md); }
  th, td { text-align: left; padding: var(--sp-2) var(--sp-3); border-bottom: 1px solid var(--border); white-space: nowrap; }
  tbody tr:last-child > * { border-bottom: 0; }
  .r { text-align: right; }
  thead th { font-size: var(--fs-xs); letter-spacing: .08em; text-transform: uppercase; color: var(--text-faint); font-weight: 600; }
  thead button { border: 0; background: transparent; padding: 0; cursor: pointer; text-transform: inherit; letter-spacing: inherit; font-weight: inherit; }
  thead button:hover, th[aria-sort] button { color: var(--text); }
  .arrow { display: inline-block; width: 1.2em; text-align: center; }
  tbody th { font-weight: 500; }
  tbody tr:not(.none) { cursor: pointer; }
  tbody tr:not(.none):hover { background: var(--bg-hover); }
  tbody tr.sel { background: var(--accent-soft); }
  tbody tr:focus-visible { outline-offset: -2px; }
  .doing { white-space: normal; min-width: 11rem; overflow-wrap: anywhere; }
  .none td { color: var(--text-dim); text-align: center; white-space: normal; }
  .dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; margin-right: var(--sp-2); background: var(--text-faint); }
  .dot.idle { background: var(--truth); }
  .dot.busy { background: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .dot.paused { background: var(--warn); }
  .dot.offline { background: var(--error); }
  .squares { display: inline-flex; gap: var(--sp-1); }
  .squares i { display: inline-flex; padding: 2px; border-radius: var(--r-1); color: var(--text); }
  .squares i.none { color: var(--border-strong); opacity: .55; }
  .squares i.running { color: var(--accent-ink); background: var(--accent-soft); }
  .squares i.behind { color: var(--warn-ink); }
  .legend i { display: inline-block; width: 12px; height: 12px; border-radius: var(--r-1); background: var(--border-strong); }
  .legend i.offers { background: var(--text); }
  .legend i.running { background: var(--accent-ink); }
  .legend i.behind { background: var(--warn-ink); }
  .key { display: inline-flex; align-items: center; gap: var(--sp-1); }
  .now { display: inline-flex; margin-right: var(--sp-1); vertical-align: -2px; color: var(--accent-ink); }
  .tag { font-family: var(--mono); font-size: var(--fs-xs); color: var(--warn-ink); border: 1px solid var(--warn-ink); border-radius: var(--r-1); padding: 0 var(--sp-1); }
  .legend { display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-4); margin: var(--sp-2) 0 0; font-size: var(--fs-sm); color: var(--text-dim); }
  .legend i { margin-right: var(--sp-1); vertical-align: -1px; }
</style>
