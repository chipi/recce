<script lang="ts">
  // The project's passes as a timeline, newest first: each opens read-only, each says what it
  // changed against the one before it, and two can be compared by their figures.
  import { pairOf } from '../compare.ts';
  import { changedSince, differences, outcomeWords, passDate, passWhen, pictureCache, productChips, tick, withPass, workflowWords, type Difference, type PassRow } from '../passes.ts';
  import { api } from '../api.ts';
  import { formatBytes } from '../library.ts';
  import type { ProjectInfo } from '../projectContext.svelte.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import Panel from '../ui/Panel.svelte';
  import Dialog from '../ui/Dialog.svelte';
  import ProductIcon from '../ProductIcon.svelte';

  let { info, store, oncompare3d }: { info: ProjectInfo; store: ProjectStore; oncompare3d: (pair: PassRow[], back: HTMLElement | undefined) => void } = $props();
  const rows = $derived(info.passes ?? []);
  let picking = $state(false);
  let ticked = $state<string[]>([]);
  let comparing = $state(false);
  // The older of the two stands first.
  const pair = $derived(pairOf(rows, ticked));
  // Where the focus returns when the 3D comparison closes.
  let compareButton = $state<HTMLButtonElement>();
  const differs = $derived(pair.length === 2 ? differences(pair[0], pair[1]) : []);
  const base = $derived(`/projects/${info.id}`);
  const open = (r: PassRow) => (info.pass ? info.pass === r.id : r.shown);
  // One workflow for every pass is said once, under the list.
  const oneWorkflow = $derived(new Set(rows.map((r) => workflowWords(r.workflow))).size === 1);
  const stop = () => { picking = false; ticked = []; };

  const pictures = pictureCache((pass) => api.passPictureUrl(info.id, pass));
  $effect(() => () => pictures.dispose());
  // Fetched when its row comes into view; the bearer header rules out a plain src.
  const shot = (id: string, taken: string) => (node: HTMLImageElement) => {
    const io = new IntersectionObserver(
      (entries) => {
        if (!entries.some((e) => e.isIntersecting)) return;
        io.disconnect();
        void pictures.get(id, taken).then((url) => {
          if (url) node.src = url;
        });
      },
      { rootMargin: '200px' }
    );
    io.observe(node);
    return () => io.disconnect();
  };

  // Again when a pass is stored: the datasheet changes, or a job ends.
  const done = $derived(store.s.job?.state === 'done');
  $effect(() => {
    void store.datasheet;
    void done;
    const ctrl = new AbortController();
    void info.reloadPasses(ctrl.signal);
    return () => ctrl.abort();
  });
</script>

{#snippet body(r: PassRow, i: number)}
  {@render inner(r, passWhen(r.made_at), rows[i + 1] ? changedSince(rows[i + 1], r) : [])}
{/snippet}

{#snippet inner(r: PassRow, when: { day: string; time: string }, changed: Difference[])}
  <span class="rail" aria-hidden="true"><span class={['mark', r.shown && 'newest', picking && ticked.includes(r.id) && 'ticked']}></span></span>
  <span class={['what', r.picture && 'pictured']}>
    {#if r.picture}<img class="shot" alt="The model of the pass of {passDate(r.made_at)}" width="72" height="54" {@attach shot(r.id, r.picture)} />{/if}
    <span class="top">
      <span class="when">{when.day}<span class="time">{when.time}</span></span>
      {#if r.placed !== null && r.total !== null}<span class="num placed" title="Photographs placed">{r.placed} / {r.total}</span>{/if}
    </span>
    {#if r.shown || r.outcome?.poor || r.outcome?.state === 'partial'}
      <span class="chips">
        {#if r.shown}<span class="chip small ok">Newest</span>{/if}
        {#if r.outcome?.poor || r.outcome?.state === 'partial'}<span class="chip small warn">{outcomeWords(r.outcome)}</span>{/if}
      </span>
    {/if}
    <span class="products">
      {#each productChips(r.products) as c (c.step)}
        <span class={['product', c.tone]} title={c.title}><ProductIcon name={c.step} size={18} on={c.tone === 'ok'} /><span>{c.label}</span>{#if c.tone === 'err'}<em>failed</em>{:else if c.tone === 'dim'}<em>not made here</em>{/if}</span>
      {:else}
        <span class="product dim"><span>No product</span></span>
      {/each}
    </span>
    {#each changed as c (c.label)}<span class="changed"><span class="lbl">{c.label}</span>{c.a}<span class="to" aria-label="became">→</span><b>{c.b}</b></span>{/each}
    <span class="foot">{[oneWorkflow ? '' : workflowWords(r.workflow), formatBytes(r.bytes)].filter(Boolean).join(' · ')}</span>
  </span>
{/snippet}

{#if info.passesError}
  <Panel title="Passes"><p class="note">The passes did not load: {info.passesError}</p></Panel>
{:else if rows.length}
  <Panel title="Passes" meta={String(rows.length)}>
    <ol class={[picking && 'picking']}>
      {#each rows as r, i (r.id)}
        <li>
          {#if picking}
            <button type="button" class="pass" aria-pressed={ticked.includes(r.id)} onclick={() => (ticked = tick(ticked, r.id))} aria-label="Compare the pass of {passDate(r.made_at)}">{@render body(r, i)}</button>
          {:else}
            <a class="pass" href={withPass(base, r.shown ? null : r.id)} aria-current={open(r) ? 'page' : undefined} title="Open the pass of {passDate(r.made_at)}">{@render body(r, i)}</a>
          {/if}
        </li>
      {/each}
    </ol>
    {#if oneWorkflow && rows[0]}<p class="note one">Every pass: {workflowWords(rows[0].workflow)}.</p>{/if}
    {#if rows.length > 1}
      <div class="acts">
        {#if picking}
          <span class="note pick">{pair.length === 2 ? 'Two picked.' : pair.length === 1 ? 'Pick one more.' : 'Pick two passes.'}</span>
          <button class="btn small" onclick={stop}>Cancel</button>
          <button bind:this={compareButton} class="btn small primary" disabled={pair.length !== 2} onclick={() => (comparing = true)}>Compare</button>
        {:else}
          <button class="btn small" onclick={() => (picking = true)}>Compare two passes</button>
        {/if}
      </div>
    {/if}
  </Panel>
{/if}

{#if comparing && pair.length === 2}
  <Dialog title="What differs" onclose={() => (comparing = false)}>
    {#if pair.every((r) => r.picture)}
      <div class="shots">
        <span></span>
        {#each pair as r (r.id)}<img class="shot" alt="The model of the pass of {passDate(r.made_at)}" {@attach shot(r.id, r.picture!)} />{/each}
      </div>
    {/if}
    {#if differs.length}
      <table>
        <thead><tr><td></td>{#each pair as r (r.id)}<th scope="col">{passDate(r.made_at)}</th>{/each}</tr></thead>
        <tbody>
          {#each differs as d (d.label)}<tr><th scope="row">{d.label}</th><td>{d.a}</td><td class="now">{d.b}</td></tr>{/each}
        </tbody>
      </table>
    {:else}
      <p>Nothing the list records differs.</p>
    {/if}
    <p class="note">Only recorded figures are compared, not the models.</p>
    <div class="acts end">
      <button class="btn" onclick={() => (comparing = false)}>Close</button>
      <button class="btn primary" onclick={() => ((comparing = false), oncompare3d(pair, compareButton))}>Compare in 3D</button>
    </div>
  </Dialog>
{/if}

<style>
  ol { list-style: none; margin: 0 calc(-1 * var(--sp-2)) var(--sp-2); padding: 0; display: grid; }
  .pass {
    display: flex; gap: var(--sp-3); width: 100%; min-width: 0; padding: var(--sp-2); border: 0; border-radius: var(--r-2);
    background: transparent; color: inherit; text-align: left; text-decoration: none; cursor: pointer; font: inherit;
    transition: background var(--dur-fast);
  }
  .pass:hover { background: var(--bg-hover); }
  .pass:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  .pass[aria-current='page'], .pass[aria-pressed='true'] { background: var(--accent-soft); }

  /* The rail: one mark a pass, joined down the list. */
  .rail { position: relative; flex: none; width: 10px; display: flex; justify-content: center; }
  .rail::before { content: ''; position: absolute; left: 50%; top: 0; bottom: calc(-2 * var(--sp-2)); width: 1px; margin-left: -.5px; background: var(--border-strong); }
  li:first-child .rail::before { top: 9px; }
  li:last-child .rail::before { bottom: auto; height: 9px; }
  li:only-child .rail::before { display: none; }
  .mark {
    position: relative; margin-top: 5px; width: 9px; height: 9px; border-radius: 50%; flex: none;
    background: var(--bg-panel); border: 1.5px solid var(--text-faint);
  }
  .mark.newest { border-color: var(--truth); background: var(--truth); }
  .pass[aria-current='page'] .mark { border-color: var(--accent); background: var(--accent); }
  .mark.ticked { border-color: var(--accent); background: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .picking .mark:not(.ticked) { border-radius: var(--r-1); background: var(--bg-field); border-color: var(--border-strong); }

  .what { display: grid; gap: var(--sp-1); min-width: 0; flex: 1; }
  /* The picture floats at the right: the text keeps its left edge, and what has no room beside
     the picture takes the whole width under it. */
  .what.pictured { display: flow-root; }
  .shot { display: block; object-fit: cover; border-radius: var(--r-2); background: var(--bg-field); color: transparent; overflow: hidden; }
  .pictured > .shot { float: right; margin: 0 0 var(--sp-1) var(--sp-2); }
  /* No broken-image mark while the picture is on its way. */
  .shot:not([src]) { visibility: hidden; }
  .pictured > span { margin-bottom: var(--sp-1); }
  .pictured > .top { flex-wrap: wrap; }
  .pictured > .changed, .pictured > .foot { display: block; }
  .pictured > .products { display: block; margin-bottom: 0; }
  .pictured .product { margin: 0 var(--sp-1) var(--sp-1) 0; vertical-align: top; }
  .shots { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--sp-3); margin-bottom: var(--sp-2); }
  .shots img { width: 100%; height: auto; aspect-ratio: 4 / 3; }
  .top { display: flex; align-items: baseline; justify-content: space-between; gap: var(--sp-2); min-width: 0; }
  .when { font-size: var(--fs-md); color: var(--text); white-space: nowrap; }
  .time { margin-left: var(--sp-2); font-family: var(--mono); font-size: var(--fs-sm); color: var(--text-dim); }
  .placed { font-family: var(--mono); font-size: var(--fs-sm); color: var(--text-dim); white-space: nowrap; }
  .chips { display: flex; flex-wrap: wrap; gap: var(--sp-1); min-width: 0; }
  /* A product is a small tile: its picture, filled and green where this pass made it. */
  .products { display: flex; flex-wrap: wrap; gap: var(--sp-1); min-width: 0; }
  .product {
    display: inline-flex; align-items: center; gap: var(--sp-2); height: 28px; padding: 0 var(--sp-3) 0 var(--sp-2);
    border-radius: var(--r-2); border: 1px solid var(--border); background: var(--bg-field); font-size: var(--fs-sm); color: var(--text);
  }
  .product :global(.ic) { color: var(--truth-ink); }
  .product.err { border-color: var(--error); color: var(--text); }
  .product.err :global(.ic) { color: var(--error-ink); }
  .product.dim { border-style: dashed; color: var(--text-faint); background: transparent; }
  .product.dim :global(.ic) { color: var(--text-faint); }
  .product em { font-style: normal; font-size: var(--fs-xs); color: var(--text-faint); }
  .product.err em { color: var(--error-ink); }
  .changed { font-size: var(--fs-sm); color: var(--text-dim); overflow-wrap: anywhere; }
  .changed .lbl { margin-right: var(--sp-2); color: var(--text-faint); }
  .changed .to { margin: 0 var(--sp-1); color: var(--text-faint); }
  .changed b { font-weight: 500; color: var(--text); }
  .foot { font-family: var(--mono); font-size: var(--fs-xs); color: var(--text-faint); }

  .one { margin: 0 0 var(--sp-3); }
  .acts { display: flex; align-items: center; gap: var(--sp-2); flex-wrap: wrap; }
  .acts.end { justify-content: flex-end; }
  .pick { margin: 0 auto 0 0; }
  table { width: 100%; table-layout: fixed; border-collapse: collapse; font-size: var(--fs-sm); }
  th, td { text-align: left; vertical-align: top; padding: var(--sp-2) var(--sp-3) var(--sp-2) 0; border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
  th { font-weight: 500; color: var(--text-dim); }
  td.now { color: var(--text); }
  td { color: var(--text-dim); }
</style>
