<script lang="ts">
  // The photographs as a virtual grid: a spacer as tall as all of them, and only the cells in view
  // and a margin around it. The focus cell stays rendered, so the keyboard never loses its place.
  import { middle } from '../names.ts';
  import { tick, untrack } from 'svelte';
  import { cellAt, describe, gridHeight, heldOnly, isSelected, keyOf, layout, move, pagesFor, saidHeight, visible } from '../library.ts';
  import type { Library } from './store.svelte.ts';
  import type { ThumbLoader } from './thumbs.ts';
  import Icon from '../Icon.svelte';
  import Prohibit from 'phosphor-svelte/lib/ProhibitIcon';
  import Depth from 'phosphor-svelte/lib/StackIcon';
  import PauseCircle from 'phosphor-svelte/lib/PauseCircleIcon';
  import WarningOctagon from 'phosphor-svelte/lib/WarningOctagonIcon';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';
  import MapPinLine from 'phosphor-svelte/lib/MapPinSimpleAreaIcon';

  let {
    lib,
    thumbs,
    size,
    names,
    onpick,
    onopen
  }: {
    lib: Library;
    thumbs: ThumbLoader;
    size: number;
    names: boolean;
    onpick: (index: number, mods: { shift: boolean; toggle: boolean }) => void;
    onopen: (index: number) => void;
  } = $props();

  const GAP = 6, PAD = 12;
  let scroller = $state<HTMLElement>();
  let width = $state(0);
  let height = $state(0);
  let top = $state(0);

  const inner = $derived(Math.max(1, width - 2 * PAD));
  // The "Not placed" list says why under each photograph, in room of its own.
  const why = $derived(lib.filter.unplaced ? saidHeight(layout(inner, size, GAP).cell) : 0);
  const grid = $derived(layout(inner, size, GAP, (names ? 20 : 0) + why));
  const span = $derived(visible(top, height, lib.total, grid));
  const shown = $derived.by(() => {
    const out: number[] = [];
    for (let i = span[0]; i < span[1]; i += 1) out.push(i);
    if (lib.total && (lib.focus < span[0] || lib.focus >= span[1])) out.push(lib.focus);
    return out;
  });
  // Before the first answer the total is unknown: the first page is what to ask for.
  $effect(() => {
    const pages = lib.total ? pagesFor(span[0], span[1], lib.total) : [0];
    untrack(() => lib.need(pages));
  });

  // Coming back, or another size or width: the same first photograph stays at the top.
  let placed = false;
  let last = '';
  $effect(() => {
    const now = `${grid.cols}:${grid.row}`;
    const ready = lib.loaded && lib.total > 0 && width > 0;
    if (!ready || !scroller) {
      // Another filter: its own place, once it has loaded.
      if (!lib.loaded) placed = false;
      return;
    }
    if (placed && now === last) return;
    last = now;
    placed = true;
    const at = untrack(() => lib.first);
    void tick().then(() => {
      if (scroller) scroller.scrollTop = top = Math.floor(at / grid.cols) * grid.row;
    });
  });

  function scrolled() {
    if (!scroller) return;
    top = scroller.scrollTop;
    if (placed) lib.first = Math.ceil(Math.max(0, top - grid.row / 2) / grid.row) * grid.cols;
  }

  export function columns() {
    return grid.cols;
  }

  /** Brings a cell into view and gives it the focus. */
  export async function reveal(index: number) {
    if (!scroller) return;
    const { y } = cellAt(index, grid);
    if (y < scroller.scrollTop) scroller.scrollTop = y;
    else if (y + grid.row > scroller.scrollTop + height - PAD) scroller.scrollTop = y + grid.row - height + PAD;
    top = scroller.scrollTop;
    await tick();
    scroller.querySelector<HTMLElement>(`[data-i="${index}"]`)?.focus({ preventScroll: true });
  }

  export function step(key: string): number | null {
    return move(key, lib.focus, lib.total, grid.cols, Math.max(1, Math.floor(height / grid.row)));
  }
</script>

<div class="scroller scroll" bind:this={scroller} bind:clientWidth={width} bind:clientHeight={height} onscroll={scrolled}>
  <div class="space" role="listbox" aria-label="Photographs" aria-multiselectable="true" style:height="{gridHeight(lib.total, grid)}px">
    {#each shown as i (i)}
      {const p = $derived(lib.row(i))}
      {const at = $derived(cellAt(i, grid))}
      {const src = $derived(p && (grid.cell > 192 ? p.thumb_large : p.thumb))}
      {const on = $derived(!!p && isSelected(lib.selection, keyOf(p)))}
      <!-- svelte-ignore a11y_click_events_have_key_events -->
      <div
        class={['cell', on && 'on', p?.flag === 'rejected' && 'rejected', p?.missing_from && 'gone']}
        role="option"
        data-i={i}
        tabindex={i === lib.focus ? 0 : -1}
        aria-selected={on}
        aria-setsize={lib.total}
        aria-posinset={i + 1}
        aria-label={p ? describe(p) : 'Loading'}
        title={p?.name}
        style:width="{grid.cell}px"
        style:height="{grid.row - GAP}px"
        style:transform="translate({at.x}px, {at.y}px)"
        onmousedown={(e) => e.shiftKey && e.preventDefault()}
        onclick={(e) => onpick(i, { shift: e.shiftKey, toggle: e.metaKey || e.ctrlKey })}
        ondblclick={() => onopen(i)}
        onfocus={() => (lib.focus = i)}
      >
        <div class="frame" style:height="{grid.cell}px">
          {#if p}
            {#key src}<span class="pic" style:transform={p.turn ? `rotate(${p.turn}deg)` : null} {@attach thumbs.show(src!)}></span>{/key}
            {#if on}<span class="badge tl sel"><Icon of={CheckCircle} size={18} on /></span>{/if}
            {#if p.flag === 'rejected'}<span class="badge tr err" title="Rejected"><Icon of={Prohibit} size={16} /></span>{/if}
            <span class="row">
              {#if p.raw}<span class="badge word" title="RAW">RAW</span>{/if}
              {#if p.placed === false}<span class="badge warn" title="Not placed by the full pass"><Icon of={MapPinLine} size={14} on /></span>{/if}
              {#if p.has_depth}<span class="badge" title="Has depth"><Icon of={Depth} size={14} /></span>{/if}
              {#if p.attention}<span class={['badge', heldOnly(p) ? 'warn' : 'err']} title={p.attention}><Icon of={heldOnly(p) ? PauseCircle : WarningOctagon} size={14} on /></span>{/if}
            </span>
            {#if p.attention}<span class={['why', !heldOnly(p) && 'err']}>{p.attention}</span>{/if}
          {/if}
        </div>
        <!-- The end of a file's name holds the camera's number: the middle gives way, and the whole
             name shows on hover and while the cell has the keyboard. -->
        {#if names}<span class="name"><span class="short">{middle(p?.name ?? '', Math.floor(grid.cell / 7))}</span><span class="whole">{p?.name ?? ''}</span></span>{/if}
        {#if why}<span class="said" style:height="{why}px">{p?.said ?? ''}</span>{/if}
      </div>
    {/each}
  </div>
</div>

<style>
  .scroller { overflow-y: auto; overflow-x: hidden; padding: 12px; min-height: 0; flex: 1; overflow-anchor: none; }
  .space { position: relative; }
  .cell { position: absolute; left: 0; top: 0; cursor: pointer; user-select: none; outline: none; }
  .frame { position: relative; border-radius: var(--r-2); overflow: hidden; background: var(--bg-field); border: 1px solid var(--border); }
  .pic { position: absolute; inset: 0; background-size: contain; background-position: center; background-repeat: no-repeat; }
  .cell.rejected .pic { opacity: .3; filter: grayscale(1); }
  .cell.on .frame { border: 3px solid var(--accent); background: var(--accent-soft); }
  .cell:focus-visible .frame { outline: 2px solid var(--text); outline-offset: 1px; }
  .badge { display: inline-flex; align-items: center; justify-content: center; min-width: 20px; height: 20px; padding: 0 3px; border-radius: var(--r-1); background: var(--bg-label); color: var(--text); }
  .badge.word { font-size: 10px; font-weight: 600; padding: 0 5px; }
  .badge.err { color: var(--error-ink); }
  .badge.warn { color: var(--warn-ink); }
  .tl { position: absolute; top: 4px; left: 4px; color: var(--accent-ink); }
  .tr { position: absolute; top: 4px; right: 4px; }
  .row { position: absolute; left: 4px; bottom: 4px; right: 4px; display: flex; gap: 3px; flex-wrap: wrap; }
  .why { position: absolute; left: 0; right: 0; top: 50%; transform: translateY(-50%); padding: 2px 6px; background: var(--bg-label); color: var(--warn-ink); font-size: var(--fs-xs); text-align: center; overflow-wrap: anywhere; display: none; }
  .why.err { color: var(--error-ink); }
  .cell:hover .why, .cell:focus-visible .why, .cell.gone .why { display: block; }
  .cell.gone .pic { opacity: .25; filter: grayscale(1); }
  .said { display: block; line-height: 14px; font-size: var(--fs-xs); color: var(--warn-ink); text-align: center; overflow-wrap: anywhere; }
  .name { display: block; height: 20px; line-height: 20px; font-size: var(--fs-xs); color: var(--text-dim); white-space: nowrap; overflow: hidden; text-align: center; }
  .whole { display: none; }
  .cell:focus-visible { z-index: 1; }
  .cell:focus-visible .short { display: none; }
  .cell:focus-visible .whole { display: block; white-space: normal; overflow-wrap: anywhere; line-height: 14px; background: var(--bg-label); }
  .cell:focus-visible .name { overflow: visible; }
</style>
