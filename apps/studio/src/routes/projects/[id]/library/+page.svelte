<script lang="ts">
  // Library: every photograph of the project, to look through, cull, and act on.
  import { onMount, untrack } from 'svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import MapPinLine from 'phosphor-svelte/lib/MapPinSimpleAreaIcon';
  import { api } from '#lib/api.ts';
  import { projectInfo } from '#lib/projectContext.svelte.ts';
  import { clearFrame, frame } from '#lib/frame.svelte.ts';
  import {
    NONE, NO_FILTER, count, filtered, keyOf, range, selectOnly, selectedCount, toggle, withKeys,
    type LibraryRun, type PhotoKey, type PhotoRow, type Sort, type FlagFilter
  } from '#lib/library.ts';
  import { libraryOf, verifies, verifyOriginals, type Change } from '#lib/library/store.svelte.ts';
  import { thumbLoader } from '#lib/library/thumbs.ts';
  import { verifySummary, type Where } from '#lib/inventory.ts';
  import { plain } from '#lib/errors.ts';
  import Grid from '#lib/library/Grid.svelte';
  import Detail from '#lib/library/Detail.svelte';
  import StrayNote from '#lib/StrayNote.svelte';
  import Dialog from '#lib/library/Dialog.svelte';
  import Menu from '#lib/library/Menu.svelte';
  import RunsList from '#lib/library/RunsList.svelte';
  import TrashPanel from '#lib/library/TrashPanel.svelte';
  import { PROTECTED_HINT } from '#lib/projects.ts';
  import Segmented from '#lib/ui/Segmented.svelte';
  import Banner from '#lib/ui/Banner.svelte';
  import EmptyState from '#lib/ui/EmptyState.svelte';
  import Icon from '#lib/Icon.svelte';
  import Images from 'phosphor-svelte/lib/ImagesIcon';
  import ImageSquare from 'phosphor-svelte/lib/ImageSquareIcon';
  import Search from 'phosphor-svelte/lib/MagnifyingGlassIcon';
  import Funnel from 'phosphor-svelte/lib/FunnelSimpleIcon';
  import SortIcon from 'phosphor-svelte/lib/SortAscendingIcon';
  import Warning from 'phosphor-svelte/lib/WarningIcon';
  import TextAa from 'phosphor-svelte/lib/TextAaIcon';
  import Dots from 'phosphor-svelte/lib/DotsThreeIcon';
  import Trash from 'phosphor-svelte/lib/TrashIcon';
  import Shield from 'phosphor-svelte/lib/ShieldCheckIcon';
  import SelectAll from 'phosphor-svelte/lib/SelectionAllIcon';
  import Prohibit from 'phosphor-svelte/lib/ProhibitIcon';
  import Undo from 'phosphor-svelte/lib/ArrowUUpLeftIcon';
  import Sliders from 'phosphor-svelte/lib/SlidersHorizontalIcon';
  import Info from 'phosphor-svelte/lib/InfoIcon';
  import X from 'phosphor-svelte/lib/XIcon';
  import CaretDown from 'phosphor-svelte/lib/CaretDownIcon';

  const info = projectInfo();
  const lib = libraryOf(info.id);
  const locked = $derived(!!info.detail?.protected);
  const thumbs = thumbLoader();

  const PREFS = 'recce.studio.library';
  const stored = (() => {
    try {
      return JSON.parse(localStorage.getItem(PREFS) ?? '{}') as { size?: number; names?: boolean; hint?: boolean };
    } catch {
      return {};
    }
  })();
  let size = $state(stored.size ?? 160);
  let names = $state(stored.names ?? false);
  let hint = $state(stored.hint ?? true);
  $effect(() => localStorage.setItem(PREFS, JSON.stringify({ size, names, hint })));

  let width = $state(1200);
  const compact = $derived(width < 960);
  const narrow = $derived(width < 900);

  let grid = $state<ReturnType<typeof Grid>>();
  let detailOpen = $state(false);
  let sheet = $state(false);
  let trashOpen = $state(false);
  let confirmRejected = $state(false);
  let confirmRun = $state<LibraryRun | null>(null);
  let dialogError = $state('');
  let working = $state(false);
  let notice = $state<{ text: string; undo?: Change } | null>(null);
  let noticeTimer: ReturnType<typeof setTimeout> | undefined;
  // A selection of one made by a click goes where the arrows take the focus, as in a photo application.
  let follow = false;

  onMount(() => {
    // The Report and the datasheet panel link here for the photographs a full pass did not place.
    if (page.url.searchParams.get('show') === 'unplaced') lib.setFilter({ ...NO_FILTER, sort: lib.filter.sort, unplaced: true });
    else void lib.reload(lib.loaded);
    return () => {
      thumbs.dispose();
      clearTimeout(noticeTimer);
      clearFrame();
    };
  });
  $effect(() => {
    frame.crumbs = [{ label: 'Projects', href: '/' }, { label: info.name || info.id, href: `/projects/${info.id}` }, { label: 'Library' }];
  });

  const picks = $derived(selectedCount(lib.selection, lib.total));
  const rejectedTotal = $derived(
    lib.runs.filter((r) => !lib.filter.run || r.run_id === lib.filter.run).reduce((n, r) => n + r.rejected, 0)
  );
  const photographs = $derived(lib.runs.reduce((n, r) => n + r.photos, 0));
  const runLabel = $derived(lib.runs.find((r) => r.run_id === lib.filter.run)?.label ?? 'All runs');
  const attention = $derived(lib.filtered.attention);
  const numbers = $derived(lib.loaded ? lib.filtered : undefined);
  const numbered = (word: string, n: number | undefined) => (n === undefined ? word : `${word} ${count(n)}`);
  const flagOptions = $derived([
    { id: 'all', label: numbered('All', numbers?.all) },
    { id: 'picks', label: numbered('Picks', numbers?.picks), title: 'Not rejected' },
    { id: 'rejected', label: numbered('Rejected', numbers?.rejected) }
  ]);
  const verify = $derived(verifies[info.id]);

  // The photograph the single-photograph actions mean: the focus cell if selected, else one that is.
  const target = $derived.by((): PhotoRow | undefined => {
    const focused = lib.row(lib.focus);
    const s = lib.selection;
    if (s.all || !s.keys.size || (focused && s.keys.has(keyOf(focused)))) return focused;
    for (let i = 0; i < lib.total; i += 1) {
      const r = lib.row(i);
      if (r && s.keys.has(keyOf(r))) return r;
    }
    return focused;
  });
  let shownRow = $state.raw<PhotoRow>();
  $effect(() => {
    const r = lib.row(lib.focus);
    if (r) shownRow = r;
    else if (!lib.total) shownRow = undefined;
  });

  let query = $state(untrack(() => lib.filter.q));
  let queryTimer: ReturnType<typeof setTimeout> | undefined;
  function search(value: string) {
    query = value;
    clearTimeout(queryTimer);
    queryTimer = setTimeout(() => lib.setFilter({ q: value }), 250);
  }
  function clearFilters() {
    query = '';
    lib.setFilter({ ...NO_FILTER, sort: lib.filter.sort });
  }

  function say(text: string, undo?: Change) {
    clearTimeout(noticeTimer);
    notice = { text, undo };
    noticeTimer = setTimeout(() => (notice = null), 6000);
  }

  async function mark(rejected: boolean, only?: PhotoKey[]) {
    let keys = only;
    if (!keys && !picks) {
      const r = lib.row(lib.focus);
      if (!r) return;
      keys = [r];
    }
    const flag = rejected ? 'rejected' : null;
    const leaves = lib.filter.flag !== 'all';
    const done = lib.flag(flag, keys);
    if (leaves && !keys) lib.selection = NONE;
    const change = await done;
    if (change?.keys.length) say(`${count(change.keys.length)} ${rejected ? 'rejected' : 'restored'}`, change);
  }
  async function changed() {
    await Promise.all([info.reload(), lib.reload(true)]);
  }
  async function include(row: PhotoKey) {
    await api.includePhotos(info.id, [{ run_id: row.run_id, photo_id: row.photo_id }]).catch((e) => (lib.error = plain(e)));
    await changed();
  }
  function undo() {
    const c = notice?.undo;
    notice = null;
    if (c) void lib.flag(c.flag === 'rejected' ? null : 'rejected', c.keys);
  }

  async function pickCell(i: number, mods: { shift: boolean; toggle: boolean }) {
    const row = lib.row(i);
    lib.focus = i;
    if (mods.shift) {
      follow = false;
      const [a, b] = range(lib.anchor, i);
      const keys = await lib.keysBetween(a, b);
      lib.selection = mods.toggle ? withKeys(lib.selection, keys) : withKeys(NONE, keys);
      return;
    }
    lib.anchor = i;
    if (!row) return;
    if (mods.toggle) await flip(keyOf(row));
    else {
      follow = true;
      lib.selection = selectOnly(keyOf(row));
    }
  }
  async function flip(key: string) {
    follow = false;
    // "Everything" less one has to be listed.
    const base = lib.selection.all ? withKeys(NONE, await lib.keysBetween(0, lib.total - 1)) : lib.selection;
    lib.selection = toggle(base, key);
  }
  function selectAll() {
    follow = false;
    if (lib.total) lib.selection = { all: true, keys: new Set() };
  }
  async function selectRun() {
    const run = target?.run_id;
    if (!run) return;
    if (lib.filter.run !== run) lib.setFilter({ run });
    follow = false;
    lib.selection = { all: true, keys: new Set() };
  }
  function open(i: number) {
    lib.focus = i;
    detailOpen = true;
  }
  async function stepDetail(by: number) {
    const to = Math.min(lib.total - 1, Math.max(0, lib.focus + by));
    lib.focus = to;
    if (follow) {
      const r = lib.row(to);
      if (r) lib.selection = selectOnly(keyOf(r));
    }
    if (!narrow) await grid?.reveal(to);
  }
  function develop(row = target) {
    if (row) void goto(`/projects/${info.id}/develop?group=${encodeURIComponent(row.run_id)}&photo=${encodeURIComponent(row.photo_id)}`);
  }
  async function setPicture() {
    const row = target;
    if (!row) return;
    try {
      const jpeg = await api
        .developPreview(info.id, row.run_id, { photo_id: row.photo_id, recipe: null, long_side: 640 })
        .catch(() => api.thumbAt(row.thumb_large));
      const res = await api.setThumbnail(info.id, jpeg, true);
      if (!res.ok) throw new Error(((await res.json().catch(() => ({}))) as { detail?: string }).detail ?? `${res.status} ${res.statusText}`);
      say('Project picture set');
    } catch (e) {
      lib.error = `The picture was not set: ${plain(e)}`;
    }
  }

  async function removeRejected() {
    working = true;
    dialogError = '';
    try {
      const got = await api.deleteRejected(info.id, lib.filter.run);
      confirmRejected = false;
      lib.selection = NONE;
      say(`${count(got.deleted)} moved to the trash`);
      await lib.reload(true);
    } catch (e) {
      dialogError = plain(e);
    }
    working = false;
  }
  async function removeRun() {
    const run = confirmRun;
    if (!run) return;
    working = true;
    dialogError = '';
    try {
      await api.deleteRun(info.id, run.run_id);
      confirmRun = null;
      lib.selection = NONE;
      say(`${run.label} moved to the trash`);
      if (lib.filter.run === run.run_id) lib.setFilter({ run: null });
      else await lib.reload(true);
    } catch (e) {
      dialogError = plain(e);
    }
    working = false;
  }
  const ask = (what: () => void) => ((dialogError = ''), what());

  async function showFile(w: Where) {
    try {
      const p = await api.photo(info.id, w.run, w.id);
      query = p.name;
      lib.setFilter({ run: w.run, q: p.name, flag: 'all', attention: false, unplaced: false });
      detailOpen = true;
    } catch (e) {
      lib.error = plain(e);
    }
  }

  const MOVES = new Set(['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End']);
  async function onKey(e: KeyboardEvent) {
    const at = e.target as HTMLElement;
    if (e.defaultPrevented || e.altKey || at.closest?.('input, select, textarea, dialog, [data-keys="own"], .palette')) return;
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'a') {
      e.preventDefault();
      selectAll();
      return;
    }
    if (e.metaKey || e.ctrlKey) return;
    if (e.key === 'Escape') {
      if (picks) lib.selection = NONE;
      else detailOpen = false;
      return;
    }
    if ((e.key === 'Enter' || e.key === ' ') && at.closest?.('button, a')) return;
    if (!lib.total) return;
    if (MOVES.has(e.key)) {
      e.preventDefault();
      const to = grid?.step(e.key);
      if (to === null || to === undefined) return;
      lib.focus = to;
      await grid?.reveal(to);
      if (e.shiftKey) await pickCell(to, { shift: true, toggle: false });
      else {
        lib.anchor = to;
        const r = lib.row(to);
        if (follow && picks === 1 && r) lib.selection = selectOnly(keyOf(r));
      }
    } else if (e.key === ' ') {
      e.preventDefault();
      const r = lib.row(lib.focus);
      if (r) await flip(keyOf(r));
      lib.anchor = lib.focus;
    } else if (e.key === 'Enter') {
      e.preventDefault();
      open(lib.focus);
    } else if (e.key.toLowerCase() === 'x') void mark(true);
    else if (e.key.toLowerCase() === 'u') void mark(false);
    else if (e.key.toLowerCase() === 'd') develop(picks ? target : lib.row(lib.focus));
  }
</script>

<svelte:window onkeydown={onKey} />

{#snippet searchField()}
  <label class="search">
    <Icon of={Search} />
    <input class="input" type="search" placeholder="Name" aria-label="Find by name" value={query} oninput={(e) => search(e.currentTarget.value)} />
  </label>
{/snippet}
{#snippet flags()}
  <Segmented label="Show" options={flagOptions} value={lib.filter.flag} onchange={(id) => lib.setFilter({ flag: id as FlagFilter })} />
{/snippet}
{#snippet unplacedToggle()}
  <!-- There while the latest full pass left some out. -->
  {#if lib.unplaced || lib.filter.unplaced}
    <button type="button" class={['btn', 'tog', lib.filter.unplaced && 'on']} aria-pressed={lib.filter.unplaced} title="Not placed by the full pass" aria-label="Not placed, {lib.unplaced ?? 0}" onclick={() => lib.setFilter({ unplaced: !lib.filter.unplaced, attention: false })}>
      <Icon of={MapPinLine} on={lib.filter.unplaced} />{#if compact}<span>Not placed</span>{/if}<span class="mono warnink">{count(lib.unplaced ?? 0)}</span>
    </button>
  {/if}
{/snippet}

{#snippet attentionToggle()}
  <button type="button" class={['btn', 'tog', lib.filter.attention && 'on']} aria-pressed={lib.filter.attention} title="Needs attention: held by the preview, or a damaged file" aria-label="Needs attention, {attention}" onclick={() => lib.setFilter({ attention: !lib.filter.attention, unplaced: false })}>
    <Icon of={Warning} on={lib.filter.attention} />{#if compact}<span>Needs attention</span>{/if}<span class={['mono', attention && 'warnink']}>{count(attention)}</span>
  </button>
{/snippet}
{#snippet sorter()}
  <label class="sort" title="Sort">
    <Icon of={SortIcon} />
    <select class="input" aria-label="Sort" value={lib.filter.sort} onchange={(e) => lib.setFilter({ sort: e.currentTarget.value as Sort })}>
      <option value="taken">Time taken</option>
      <option value="name">Name</option>
      <option value="run">Run</option>
      {#if lib.filter.unplaced}<option value="why">Reason</option>{/if}
    </select>
  </label>
{/snippet}
{#snippet view()}
  <label class="size" title="Thumbnail size">
    <Icon of={ImageSquare} size={12} />
    <input type="range" min="96" max="256" step="16" aria-label="Thumbnail size" bind:value={size} />
    <Icon of={ImageSquare} size={20} />
  </label>
  <button type="button" class={['btn', 'tog', names && 'on']} aria-pressed={names} aria-label="Show names" title="Show names" onclick={() => (names = !names)}><Icon of={TextAa} />{#if compact}<span>Names</span>{/if}</button>
{/snippet}
{#snippet runsList(done: () => void)}
  <RunsList
    runs={lib.runs}
    value={lib.filter.run}
    inventories={lib.inventories}
    onpick={(run) => (lib.setFilter({ run }), done())}
    ondelete={(run) => (done(), ask(() => (confirmRun = run)))}
    {locked}
  />
{/snippet}

<div class="lib" bind:clientWidth={width}>
  <StrayNote project={info.id} strays={info.detail?.strays} onchange={changed} />
  <div class="bar" role="toolbar" aria-label="Filter">
    {#if compact}
      <button type="button" class={['btn', 'tog', filtered(lib.filter) && 'on']} aria-label="Filters and view" title="Filters and view" onclick={() => ((sheet = true), void lib.loadInventories())}><Icon of={Funnel} on={filtered(lib.filter)} /></button>
      {@render searchField()}
    {:else}
      <Menu label="Runs" onopen={() => void lib.loadInventories()}>
        {#snippet button()}<span class="runname">{runLabel}</span><Icon of={CaretDown} size={12} />{/snippet}
        {#snippet children(close)}{@render runsList(close)}{/snippet}
      </Menu>
      <div class="seg">{@render flags()}</div>
      {@render attentionToggle()}
      {@render unplacedToggle()}
      {@render searchField()}
      {@render sorter()}
      {@render view()}
    {/if}
    <Menu label="More" align="right" cls="btn tog">
      {#snippet button()}<Icon of={Dots} />{/snippet}
      {#snippet children(close)}
        <button type="button" class="item" disabled={!lib.total} onclick={() => (close(), selectAll())}><Icon of={SelectAll} />Select all</button>
        <button type="button" class="item danger" disabled={!rejectedTotal || locked} title={locked ? PROTECTED_HINT : undefined} onclick={() => (close(), ask(() => (confirmRejected = true)))}><Icon of={Trash} />Delete rejected…</button>
        {#if locked}<p class="note">{PROTECTED_HINT}</p>{/if}
        <button type="button" class="item" onclick={() => (close(), (trashOpen = true))}><Icon of={Undo} />Trash</button>
        <button type="button" class="item" disabled={verify?.running} onclick={() => (close(), void verifyOriginals(info.id))}><Icon of={Shield} />Verify the originals</button>
      {/snippet}
    </Menu>
  </div>

  {#if lib.error}
    <div class="over">
      <Banner ondismiss={() => (lib.error = '')}>
        {lib.error}
        {#snippet action()}<button type="button" class="btn small" onclick={() => lib.reload(true)}>Try again</button>{/snippet}
      </Banner>
    </div>
  {/if}

  {#if verify}
    <div class="verify" role="status">
      {#if verify.running}
        <Icon of={Shield} />
        <span>Checking the originals{verify.total ? `: ${count(verify.checked)} of ${count(verify.total)}` : '…'}</span>
        <span class="progress" aria-hidden="true"><i style:width="{verify.total ? (verify.checked / verify.total) * 100 : 0}%"></i></span>
      {:else}
        {const result = $derived(verify.result)}
        {const good = $derived(result ? verifySummary(result) : null)}
        {#if verify.error}
          <span class="err">{verify.error}</span>
        {:else if good}
          <span class="okink"><Icon of={Shield} on /></span><span>{good}</span>
        {:else if result}
          <span class="err"><Icon of={Warning} on /></span>
          <span>{count(result.mismatch.length)} no longer match, {count(result.missing.length)} missing, of {count(result.checked)} checked</span>
          <ul>
            {#each [...result.mismatch.map((w) => ({ ...w, what: 'no longer matches' })), ...result.missing.map((w) => ({ ...w, what: 'missing' }))] as w (w.run + w.id + w.role)}
              <li><button type="button" class="link" onclick={() => showFile(w)}><span class="mono">{w.id}</span></button><span class="note">{w.role} · {w.what}</span></li>
            {/each}
          </ul>
        {/if}
        <button type="button" class="iconbtn close" aria-label="Dismiss" onclick={() => delete verifies[info.id]}><Icon of={X} /></button>
      {/if}
    </div>
  {/if}

  <div class="body">
    <div class="main">
      {#if lib.loaded && !lib.total && !lib.error}
        <div class="blank">
        {#if !photographs && !filtered(lib.filter)}
          <EmptyState icon={Images} title="No photographs yet">
            {#snippet actions()}<a class="btn primary" href="/projects/{info.id}/import">Add photographs</a>{/snippet}
          </EmptyState>
        {:else}
          <EmptyState icon={Funnel} title="Nothing matches the filter">
            {#snippet actions()}<button type="button" class="btn" onclick={clearFilters}>Clear filters</button>{/snippet}
          </EmptyState>
        {/if}
        </div>
      {:else}
        {#if !lib.loaded}<p class="note loading" role="status">Loading the photographs…</p>{/if}
        <Grid bind:this={grid} {lib} {thumbs} {size} {names} onpick={pickCell} onopen={open} />
      {/if}

      <div class="toastline">
        {#if notice}
          <div class="toast" role="status">
            <span>{notice.text}</span>
            {#if notice.undo}<span aria-hidden="true">·</span><button type="button" class="link" onclick={undo}>Undo</button>{/if}
          </div>
        {/if}
      </div>

      {#if picks}
        <div class="actions" role="toolbar" aria-label="Selection">
          <b>{count(picks)} selected</b>
          <button type="button" class="btn" title="Reject (X)" aria-label="Reject" onclick={() => mark(true)}><Icon of={Prohibit} /><span class="word">Reject</span></button>
          <button type="button" class="btn" title="Restore (U)" aria-label="Restore" onclick={() => mark(false)}><Icon of={Undo} /><span class="word">Restore</span></button>
          <button type="button" class="btn" title="Open in Develop (D)" aria-label="Open in Develop" onclick={() => develop()}><Icon of={Sliders} /><span class="word">Develop</span></button>
          {#if picks === 1}
            <button type="button" class="btn" title="Set as the project's picture" aria-label="Set as the project's picture" onclick={setPicture}><Icon of={ImageSquare} /><span class="word">Set as picture</span></button>
            <button type="button" class="btn" title="Details (Enter)" aria-label="Details" aria-pressed={detailOpen} onclick={() => (detailOpen = !detailOpen)}><Icon of={Info} on={detailOpen} /><span class="word">Details</span></button>
          {/if}
          <Menu label="More for the selection" align="right" up cls="btn">
            {#snippet button()}<Icon of={Dots} />{/snippet}
            {#snippet children(close)}
              <button type="button" class="item" disabled={!target} onclick={() => (close(), selectRun())}><Icon of={SelectAll} />Select the whole run</button>
            {/snippet}
          </Menu>
          <button type="button" class="iconbtn" aria-label="Clear the selection" title="Clear (Esc)" onclick={() => (lib.selection = NONE)}><Icon of={X} /></button>
        </div>
      {/if}

      {#if hint && lib.total}
        <div class="hint">
          <span><kbd>←↑↓→</kbd> move</span><span><kbd>Space</kbd> select</span><span><kbd>X</kbd> reject</span><span><kbd>U</kbd> restore</span><span><kbd>Enter</kbd> details</span><span><kbd>D</kbd> develop</span><span><kbd>Esc</kbd> clear</span>
          <button type="button" class="iconbtn" aria-label="Hide the keys" title="Hide" onclick={() => (hint = false)}><Icon of={X} size={12} /></button>
        </div>
      {/if}
    </div>

    {#if detailOpen && shownRow && !narrow}
      <aside class="side scroll" aria-label="The photograph" data-keys="detail">
        <div class="sidehead"><button type="button" class="iconbtn" aria-label="Close the details" title="Close" onclick={() => (detailOpen = false)}><Icon of={X} /></button></div>
        <Detail project={info.id} row={shownRow} runs={lib.runs} position={lib.focus} total={lib.total} onstep={stepDetail} onflag={(r) => mark(r, [shownRow!])} oninclude={() => include(shownRow!)} />
      </aside>
    {/if}
  </div>
</div>

{#if detailOpen && shownRow && narrow}
  <Dialog title="Photograph" sheet onclose={() => (detailOpen = false)}>
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div onkeydown={(e) => (e.key === 'ArrowLeft' || e.key === 'ArrowRight') && (e.preventDefault(), void stepDetail(e.key === 'ArrowLeft' ? -1 : 1))}>
      <Detail project={info.id} row={shownRow} runs={lib.runs} position={lib.focus} total={lib.total} onstep={stepDetail} onflag={(r) => mark(r, [shownRow!])} oninclude={() => include(shownRow!)} />
    </div>
  </Dialog>
{/if}

{#if sheet && compact}
  <Dialog title="Filters and view" sheet onclose={() => (sheet = false)}>
    {@render flags()}
    <div class="sheetrow">{@render attentionToggle()}{@render unplacedToggle()}{@render sorter()}</div>
    <div class="sheetrow">{@render view()}</div>
    {@render runsList(() => (sheet = false))}
  </Dialog>
{/if}

{#if confirmRejected}
  <Dialog title="Delete rejected" onclose={() => (confirmRejected = false)}>
    <p>Move <b>{count(rejectedTotal)}</b> rejected {rejectedTotal === 1 ? 'photograph' : 'photographs'}{lib.filter.run ? ` of ${runLabel}` : ''} to the project's trash? They can be put back from there.</p>
    {#if dialogError}<p class="note err" role="alert">{dialogError}</p>{/if}
    <div class="acts">
      <button type="button" class="btn" onclick={() => (confirmRejected = false)}>Cancel</button>
      <button type="button" class="btn danger" disabled={working} onclick={removeRejected}><Icon of={Trash} />Move {count(rejectedTotal)} to the trash</button>
    </div>
  </Dialog>
{/if}

{#if confirmRun}
  <Dialog title="Delete this run" onclose={() => (confirmRun = null)}>
    <p>Move <b>{confirmRun.label}</b> and its <b>{count(confirmRun.photos)}</b> {confirmRun.photos === 1 ? 'photograph' : 'photographs'} to the project's trash? It can be put back from there.</p>
    {#if dialogError}<p class="note err" role="alert">{dialogError}</p>{/if}
    <div class="acts">
      <button type="button" class="btn" onclick={() => (confirmRun = null)}>Cancel</button>
      <button type="button" class="btn danger" disabled={working} onclick={removeRun}><Icon of={Trash} />Move to the trash</button>
    </div>
  </Dialog>
{/if}

{#if trashOpen}
  <Dialog title="Trash" onclose={() => (trashOpen = false)}>
    <TrashPanel project={info.id} {locked} onchange={() => lib.reload(true)} />
  </Dialog>
{/if}

<style>
  .lib { height: 100%; display: flex; flex-direction: column; min-height: 0; min-width: 0; }
  .bar { display: flex; align-items: center; gap: var(--sp-2); padding: var(--sp-2) var(--sp-3); background: var(--bg-panel); border-bottom: 1px solid var(--border); }
  .bar :global(.btn), .bar :global(.input), .lib :global(.tog), .sheetrow :global(.input) { height: 36px; }
  .bar :global(.tog) { min-width: 36px; padding: 0 var(--sp-2); }
  :global(.lib .tog.on), :global(dialog .tog.on) { border-color: var(--accent); background: var(--accent-soft); color: var(--accent-ink); }
  .seg { flex: none; display: flex; }
  .runname { max-width: 180px; overflow-wrap: anywhere; white-space: normal; line-height: 1.15; text-align: left; font-size: var(--fs-sm); }
  .search { flex: 1 1 96px; min-width: 0; display: flex; align-items: center; gap: var(--sp-1); color: var(--text-faint); }
  .search input { flex: 1; width: 100%; height: 36px; color: var(--text); }
  .sort { display: flex; align-items: center; gap: var(--sp-1); color: var(--text-faint); flex: none; }
  .sort select { color: var(--text); height: 36px; padding: 0 var(--sp-2); }
  .size { display: flex; align-items: center; gap: var(--sp-1); color: var(--text-faint); flex: none; }
  .size input { width: 80px; accent-color: var(--accent); }
  .sheetrow { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--sp-2); }
  .warnink { color: var(--warn-ink); }
  .okink { color: var(--truth-ink); }
  .over { padding: var(--sp-2) var(--sp-3) 0; }
  .verify { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); padding: var(--sp-2) var(--sp-3); border-bottom: 1px solid var(--border); background: var(--bg-raised); font-size: var(--fs-sm); }
  .verify ul { order: 1; flex: 1 0 100%; list-style: none; margin: 0; padding: 0; max-height: 25vh; overflow: auto; }
  .verify li { display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-3); padding: 2px 0; overflow-wrap: anywhere; }
  .verify .close { margin-left: auto; }
  .progress { flex: 1 1 120px; height: 4px; border-radius: 2px; background: var(--bg-field); overflow: hidden; }
  .progress i { display: block; height: 100%; background: var(--accent); }
  .link { border: 0; padding: 0; background: none; color: var(--accent-ink); cursor: pointer; text-decoration: underline; }
  .body { flex: 1; min-height: 0; display: flex; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; min-height: 0; position: relative; container-type: inline-size; }
  .side { width: 340px; flex: none; overflow-y: auto; padding: var(--sp-3) var(--sp-4) var(--sp-4); border-left: 1px solid var(--border); background: var(--bg-panel); }
  .sidehead { display: flex; justify-content: flex-end; margin-bottom: var(--sp-2); }
  .loading { padding: var(--sp-4); }
  .blank { flex: 1; min-height: 0; overflow: auto; }
  .actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); padding: var(--sp-2) var(--sp-3); border-top: 1px solid var(--border-strong); background: var(--bg-raised); }
  .actions b { margin-right: auto; font-weight: 600; white-space: nowrap; }
  .actions :global(.btn) { height: 36px; min-width: 36px; }
  .toastline { position: relative; height: 0; }
  .toast { position: absolute; left: 50%; bottom: var(--sp-3); transform: translateX(-50%); z-index: 6; display: flex; gap: var(--sp-2); align-items: center; padding: var(--sp-2) var(--sp-4); background: var(--bg-raised); border: 1px solid var(--border-strong); border-radius: var(--r-pill); box-shadow: var(--shadow-pop); white-space: nowrap; }
  .hint { display: flex; flex-wrap: wrap; justify-content: center; align-items: center; gap: var(--sp-1) var(--sp-4); padding: var(--sp-1) var(--sp-3); border-top: 1px solid var(--border); color: var(--text-faint); font-size: var(--fs-xs); }
  .hint kbd { font-family: var(--mono); color: var(--text-dim); }
  .hint .iconbtn { height: 20px; min-width: 20px; padding: 0; }
  .acts { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--sp-2); }
  .danger { color: var(--error-ink); }
  /* The buttons keep their names while they fit on one line, the details open or not. */
  @container (max-width: 800px) {
    .actions .word { display: none; }
  }
  @media (max-width: 700px) {
    .hint { display: none; }
  }
</style>
