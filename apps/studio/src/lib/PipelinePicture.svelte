<script lang="ts">
  // One server's full pass as cells in order: how many nodes can take each stage now.
  import type { PipelineCell } from './nodeTable.ts';
  import ProductIcon from './ProductIcon.svelte';

  /** `own`: the queue holds only this member's tasks. */
  let { cells, own }: { cells: PipelineCell[]; own: boolean } = $props();

  const width = (part: number, c: PipelineCell) => `${(100 * part) / Math.max(1, c.busy + c.free + c.out)}%`;
</script>

<ol class="pipe">
  <li class="fixed"><b>Capture</b><span class="line">The phone</span></li>
  <li class="fixed"><b>Preview</b><span class="line">This Studio, live</span></li>
  {#each cells as c (c.stage)}
    <li class={[c.kind]} title="{c.what}. For: {c.product}.{c.runners.length ? ` Now: ${c.runners.join(', ')}.` : ''}">
      <b class="stage"><ProductIcon name={c.stage} />{c.name}</b>
      <span class="mono faint id">{c.stage}</span>
      <span class="bar" aria-hidden="true">
        <i class="busy" style:width={width(c.busy, c)}></i>
        <i class="free" style:width={width(c.free, c)}></i>
        <i class="out" style:width={width(c.out, c)}></i>
      </span>
      <span class="line">{c.line}</span>
      {#if c.waiting}<span class="waiting">{c.waiting}{own ? ' of yours' : c.waiting === 1 ? ' task' : ' tasks'} waiting</span>{/if}
    </li>
  {/each}
</ol>
<p class="legend">
  <span><i class="busy"></i>busy</span><span><i class="free"></i>free</span><span><i class="out"></i>out: offline, paused, resting or older than the server</span>
</p>

<style>
  .pipe { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(132px, 1fr)); gap: var(--sp-2); }
  .pipe li { border: 1px solid var(--border); border-radius: var(--r-2); padding: var(--sp-2) var(--sp-3); display: flex; flex-direction: column; gap: var(--sp-1); min-width: 0; background: var(--bg-raised); overflow-wrap: anywhere; }
  .pipe li.fixed { background: transparent; border-style: dashed; }
  .pipe li.gap { border-color: var(--error); }
  .pipe li.full { border-color: var(--warn); }
  .stage { display: flex; align-items: center; gap: var(--sp-2); min-width: 0; }
  li.gap .stage :global(.ic) { color: var(--error-ink); }
  li.full .stage :global(.ic) { color: var(--warn-ink); }
  li.busy .stage :global(.ic) { color: var(--accent-ink); }
  .id { font-size: var(--fs-xs); }
  .bar { display: flex; height: 6px; margin-top: auto; border-radius: var(--r-pill); overflow: hidden; background: var(--bg-field); }
  .bar i { display: block; }
  .busy { background: var(--accent); }
  .free { background: var(--truth); }
  .out { background: var(--border-strong); }
  .line { font-size: var(--fs-sm); color: var(--text-dim); }
  li.gap .line { color: var(--error-ink); }
  li.full .line, .waiting { color: var(--warn-ink); }
  .waiting { font-size: var(--fs-sm); }
  .legend { display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-4); margin: var(--sp-2) 0 0; font-size: var(--fs-sm); color: var(--text-dim); }
  .legend i { display: inline-block; width: 10px; height: 10px; border-radius: var(--r-1); margin-right: var(--sp-1); }
</style>
