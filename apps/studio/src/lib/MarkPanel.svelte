<script lang="ts">
  // Marking by hand in the photographs: surveyed points (ADR-0050) and the ends of scale bars
  // (ADR-0051). Nothing of a survey comes here: the component asks the photograph, region and
  // thumbnail routes, and the marking routes it is handed as `source`. A guide is the server's,
  // from the marks of what is marked: a search aid, with nothing to accept. A click or an arrow in
  // the zoomed view places a pending mark; only Enter or "Save mark" stores it.
  import { onDestroy, onMount, tick, untrack } from 'svelte';
  import { api, ApiError } from './api.ts';
  import {
    answered, clicked, escaping, frameSize, guideShows, handMark, inCrop, markOn, nudge, nudged, oneIsOff, photoKey, qualityLines, removalKey, saveable, step, stored,
    toImage, ZOOM, zoomCrop,
    type Crop, type Guide, type Mark, type MarkItem, type MarkSource, type Offered, type PointView, type Px, type Size
  } from './marking.ts';
  import PointMark from './PointMark.svelte';
  import Dialog from './ui/Dialog.svelte';

  let {
    project,
    source,
    start = null,
    onclose,
    onchange
  }: {
    project: string;
    source: MarkSource;
    /** The item to open at; else the source's first. */
    start?: string | null;
    onclose: () => void;
    /** A mark was made or removed. */
    onchange: () => void;
  } = $props();

  type Photo = Size & { run_id: string; photo_id: string; name: string };
  type Change = { id: string; run_id: string; photo_id: string; before: Px | null; centred?: boolean };

  let items = $state.raw<MarkItem[]>([]);
  let id = $state<string | null>(untrack(() => start));
  let view = $state.raw<PointView | null>(null);
  let failed = $state('');
  let refused = $state('');
  let busy = $state(false);
  let shown = $state.raw<Photo | null>(null);
  let crop = $state.raw<Crop | null>(null);
  let whole = $state.raw<{ url: string; key: string } | null>(null);
  let cut = $state.raw<{ url: string; key: string; crop: Crop } | null>(null);
  let pending = $state.raw<Px | null>(null);
  /** Where the person clicked and the centre the pending mark was moved to from there. */
  let centred = $state.raw<{ click: Px; at: Px } | null>(null);
  let asked: AbortController | null = null;
  /** The removal that waits for a yes: it is recorded for good on a point whose error was seen. */
  let asking = $state.raw<(Change & { undo: boolean }) | null>(null);
  let panel = $state<HTMLElement>();
  // The browser may send the dialog's cancel for the Escape a key handler has taken.
  let escaped = false;
  /** Where the keys point on the whole photograph; null until one is pressed. */
  let cursor = $state.raw<Px | null>(null);
  let aim: Px = [0, 0];
  let undos = $state.raw<Change[]>([]);
  let thumbs = $state<Record<string, string>>({});
  let stage = $state<HTMLElement>();
  let scroller = $state<HTMLElement>();
  const sizes = new Map<string, Size>();
  const gone = new AbortController();

  const at = $derived(items.findIndex((i) => i.id === id));
  const offered = $derived(view?.photographs ?? []);
  const key = $derived(shown && photoKey(shown));
  const current = $derived(offered.find((p) => photoKey(p) === key) ?? null);
  const guide = $derived(current?.guide ?? null);
  const mark = $derived(view && key ? markOn(view, key) : null);
  const removable = $derived(view && key ? handMark(view, key) : null);
  const loaded = $derived(!!cut && cut.key === key && cut.crop === crop);
  /** Any other pending mark, or none, is the person's own. */
  const moved = $derived(centred && pending === centred.at ? centred : null);

  onMount(() => {
    void open();
    return () => gone.abort();
  });
  onDestroy(() => {
    for (const url of Object.values(thumbs)) URL.revokeObjectURL(url);
  });

  async function open() {
    failed = '';
    try {
      const got = await source.list(gone.signal);
      items = got.items;
      await show(items.some((i) => i.id === id) ? id : got.first);
    } catch (e) {
      if (!gone.signal.aborted) failed = (e as Error).message;
    }
  }

  async function show(next: string | null) {
    id = next;
    view = shown = crop = pending = cursor = asking = null;
    refused = '';
    if (next === null) return;
    try {
      const got = await source.view(next, gone.signal);
      if (id !== next) return;
      take(got);
      const first = got.photographs[0];
      if (first) await choose(first);
    } catch (e) {
      if (!gone.signal.aborted) failed = (e as Error).message;
    }
  }

  function take(got: PointView) {
    view = got;
    for (const p of got.photographs) sizes.set(photoKey(p), { width: p.width, height: p.height });
  }

  async function choose(p: Offered) {
    shown = p;
    crop = pending = cursor = asking = null;
    await tick();
    stage?.focus({ preventScroll: true });
  }

  /** A photograph that is marked already is offered no longer: its frame is asked for. */
  async function chooseMarked(m: Mark) {
    if (!m.run_id || !m.photo_id) return;
    const [run, photo, of] = [m.run_id, m.photo_id, photoKey(m)];
    refused = '';
    try {
      let size = sizes.get(of);
      if (!size) {
        const record = await api.photo(project, run, photo, gone.signal);
        if (!record.width || !record.height) throw new Error('the photograph’s size is not known');
        size = await frameSize({ width: record.width, height: record.height }, async (s) => {
          try {
            URL.revokeObjectURL((await api.region(project, run, photo, { x: 0, y: 0, w: s.width, h: s.height }, 16, gone.signal)).url);
            return true;
          } catch (e) {
            if (e instanceof ApiError && e.status === 422) return false;
            throw e;
          }
        });
        sizes.set(of, size);
      }
      await choose({ run_id: run, photo_id: photo, name: m.name, guide: null, ...size });
    } catch (e) {
      if (!gone.signal.aborted) refused = `The photograph did not open: ${(e as Error).message}`;
    }
  }

  // The whole photograph, then the crop that is zoomed: each is let go when another is shown.
  $effect(() => {
    const p = shown;
    whole = null;
    if (!p) return;
    return fetched(p, { x: 0, y: 0, w: p.width, h: p.height }, 2048, (url) => (whole = { url, key: photoKey(p) }));
  });
  $effect(() => {
    const [p, r] = [shown, crop];
    cut = null;
    if (!p || !r) return;
    return fetched(p, r, Math.max(r.w, r.h), (url) => (cut = { url, key: photoKey(p), crop: r }));
  });
  function fetched(p: Photo, r: Crop, size: number, got: (url: string) => void) {
    const ctrl = new AbortController();
    let url = '';
    api.region(project, p.run_id, p.photo_id, r, size, ctrl.signal).then(
      (a) => {
        url = a.url;
        if (ctrl.signal.aborted) URL.revokeObjectURL(url);
        else got(url);
      },
      (e: Error) => {
        if (!ctrl.signal.aborted) refused = `The photograph did not load: ${e.message}`;
      }
    );
    return () => {
      ctrl.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }

  /** Asks for a target's centre at the pending mark, which moves there if it is still the one
   *  asked about. Nothing found, or no answer: nothing is said and nothing moves. */
  async function centre() {
    const [at, photo] = [pending, shown];
    asked?.abort();
    if (!at || !photo) return;
    asked = new AbortController();
    const found = await api.targetCentre(project, photo.run_id, photo.photo_id, at, AbortSignal.any([asked.signal, gone.signal])).catch(() => null);
    const to = answered(pending, at, found && [found.x, found.y], photo);
    if (!to) return;
    centred = { click: at, at: to };
    pending = to;
    void tick().then(() => follow(to));
  }

  function click(to: Px | null) {
    if (to === pending) return;
    pending = to;
    void centre();
  }

  function thumbnail(p: { run_id: string; photo_id: string }) {
    return (node: Element) => {
      const of = photoKey(p);
      const io = new IntersectionObserver((entries) => {
        if (!entries.some((e) => e.isIntersecting)) return;
        io.disconnect();
        if (untrack(() => thumbs[of])) return;
        api.thumb(project, p.run_id, p.photo_id).then(
          (url) => {
            if (!url) return;
            if (gone.signal.aborted) URL.revokeObjectURL(url);
            else thumbs[of] = url;
          },
          () => {}
        );
      }, { rootMargin: '200px' });
      io.observe(node);
      return () => io.disconnect();
    };
  }

  async function zoom(where: Px) {
    if (!shown) return;
    aim = where;
    pending = asking = null;
    crop = zoomCrop(where, shown);
    await tick();
    stage?.focus({ preventScroll: true });
    follow(where, true);
  }

  async function leaveZoom() {
    crop = pending = asking = null;
    await tick();
    stage?.focus({ preventScroll: true });
  }

  /** Keeps `p` in the scrolled view; `centre` puts it in the middle. */
  function follow(p: Px, centre = false) {
    if (!scroller || !crop) return;
    const [x, y] = [(p[0] - crop.x) * ZOOM, (p[1] - crop.y) * ZOOM];
    const { clientWidth: w, clientHeight: h, scrollLeft, scrollTop } = scroller;
    if (centre || x < scrollLeft + 24 || x > scrollLeft + w - 24) scroller.scrollLeft = x - w / 2;
    if (centre || y < scrollTop + 24 || y > scrollTop + h - 24) scroller.scrollTop = y - h / 2;
  }

  // One change after another, so that two quick ones arrive in their order.
  let changes = Promise.resolve();
  function change(of: string, photo: { run_id: string; photo_id: string }, to: Px | null, before: Px | null | 'undo', centring = false, wasCentred = false) {
    changes = changes.then(async () => {
      busy = true;
      refused = '';
      try {
        const got = to
          ? await source.put(of, { run_id: photo.run_id, photo_id: photo.photo_id, x: to[0], y: to[1], ...(centring ? { centred: true } : {}) })
          : await source.remove(of, photo.run_id, photo.photo_id);
        if (before !== 'undo') undos = [...undos, { id: of, run_id: photo.run_id, photo_id: photo.photo_id, before, centred: wasCentred }].slice(-100);
        if (id === of) take(got);
        pending = null;
        onchange();
        items = (await source.list(gone.signal)).items;
      } catch (e) {
        if (!gone.signal.aborted) refused = (e as Error).message;
      } finally {
        busy = false;
      }
    });
    return changes;
  }

  /** The hand mark as it stood, for Undo. */
  const was = (of: string): Px | null => {
    const m = view && handMark(view, of);
    return m ? [m.x, m.y] : null;
  };

  const wasCentred = (of: string) => !!(view && handMark(view, of)?.centred);

  function save() {
    const p = saveable(pending, loaded);
    if (!p || !shown || !id || busy) return;
    busy = true;
    const centring = moved !== null;
    pending = stored(p, shown);
    const of = photoKey(shown);
    void change(id, shown, pending, was(of), centring, wasCentred(of));
  }

  function remove() {
    if (!shown || !id || !removable) return;
    const { run_id, photo_id } = shown;
    asking = { id, run_id, photo_id, before: [removable.x, removable.y], centred: removable.centred, undo: false };
  }

  function removeAsked() {
    const asked = asking;
    if (!asked || busy) return;
    asking = pending = null;
    if (asked.undo) undos = undos.slice(0, -1);
    void change(asked.id, asked, null, asked.undo ? 'undo' : asked.before, false, asked.centred);
  }

  async function undo() {
    const last = undos.at(-1);
    if (!last || busy) return;
    if (last.id !== id) await show(last.id);
    // Undoing a new mark removes it.
    if (last.before === null) {
      asking = { ...last, undo: true };
      return;
    }
    undos = undos.slice(0, -1);
    await change(last.id, last, last.before, 'undo', last.centred);
  }

  function escape() {
    if (asking) asking = null;
    else {
      const what = escaping(pending, !!crop);
      if (what === 'discard') pending = null;
      else if (what === 'leave') void leaveZoom();
      else onclose();
    }
  }

  function turn(by: 1 | -1) {
    const next = step(offered, key, by);
    if (next) void choose(next);
  }

  function under(e: MouseEvent, region: Crop) {
    const box = (e.currentTarget as HTMLElement).getBoundingClientRect();
    return toImage(e.clientX, e.clientY, box, region);
  }

  /** Arrows and Enter, on the photograph itself. */
  function stageKeys(e: KeyboardEvent) {
    if (!shown || e.ctrlKey || e.metaKey) return;
    if (crop) {
      const from: Px = mark && inCrop([mark.x, mark.y], crop) ? [mark.x, mark.y] : aim;
      const to = nudged(pending, from, e.key, e.altKey ? 0.25 : 1, shown, loaded);
      if (e.key.startsWith('Arrow')) e.preventDefault();
      if (to) {
        pending = to;
        if (!inCrop(to, crop)) crop = zoomCrop(to, shown);
        void tick().then(() => follow(to));
      } else if (e.key === 'Enter') {
        e.preventDefault();
        save();
      }
    } else {
      const from: Px = cursor ?? [shown.width / 2, shown.height / 2];
      const to = nudge(from, e.key, Math.max(shown.width, shown.height) / (e.altKey ? 200 : 40), shown);
      if (to) {
        e.preventDefault();
        cursor = to;
      } else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        void zoom(from);
      }
    }
  }

  function keys(e: KeyboardEvent) {
    const field = e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement || e.target instanceof HTMLTextAreaElement;
    if (field) return;
    const k = e.key.toLowerCase();
    if (e.key === 'Escape') {
      e.preventDefault();
      escaped = true;
      setTimeout(() => (escaped = false));
      escape();
    } else if ((e.metaKey || e.ctrlKey) && k === 'z') {
      e.preventDefault();
      void undo();
    } else if (e.metaKey || e.ctrlKey || e.altKey) return;
    else if (k === 'c' && crop && pending) void centre();
    else if (k === 'n') turn(1);
    else if (k === 'p') turn(-1);
    else if (removalKey(e.key, !!panel?.contains(e.target as Node), field)) {
      e.preventDefault();
      remove();
    }
  }

  const px = (v: number) => (v < 9.95 ? v.toFixed(1) : String(Math.round(v)));
  const path = (points: Px[]) => points.map((p) => p.join(',')).join(' ');
</script>

<svelte:window onkeydown={keys} />

{#snippet aid(g: Guide, least: number)}
  {#if g.kind === 'line'}
    <polyline class="edge" points={path(g.points)} /><polyline class="guide" points={path(g.points)} />
  {:else}
    <circle class="edge" cx={g.centre[0]} cy={g.centre[1]} r={Math.max(g.radius, least)} /><circle class="guide" cx={g.centre[0]} cy={g.centre[1]} r={Math.max(g.radius, least)} />
  {/if}
{/snippet}

<!-- Escape leaves the zoomed view first; a browser may send the cancel whatever the key did. -->
<Dialog title={source.dialog} full onclose={() => { if (!escaped) escape(); }}>
  <div class="mark" bind:this={panel}>
    <aside aria-label="The {source.noun} and its marks">
      <div class="nav">
        <button class="btn small" disabled={at <= 0} onclick={() => show(items[at - 1].id)}>Previous {source.noun}</button>
        <button class="btn small" disabled={at < 0 || at >= items.length - 1} onclick={() => show(items[at + 1].id)}>Next {source.noun}</button>
      </div>
      <h3 class="mono">{items[at]?.title ?? (source.noun === 'point' ? id ?? '' : '')}</h3>
      <p class="note">{items[at]?.note ?? source.unlisted}</p>
      {#if failed}<p class="err" role="alert">{failed} <button class="btn small" onclick={() => ((failed = ''), open())}>Try again</button></p>{/if}
      {#if view}
        {#if view.error}<p class="err" role="alert">{view.error}</p>{/if}
        <h4>Marks</h4>
        {#if view.marks.length}
          <ul class="marks">
            {#each view.marks as m, i (i)}
              <li class={[key === photoKey(m) && 'here']}>
                <button type="button" class="link mono" disabled={!m.photo_id} onclick={() => chooseMarked(m)}>{m.name}</button>
                <span>{m.by === 'hand' ? 'by hand' : 'from the file'}{#if m.residual_px !== null}, {px(m.residual_px)} px off{/if}</span>
                {#if m.flagged && !oneIsOff(view)}<span class="warn">Flagged: far from where the others put the point.</span>{/if}
                {#if m.unused}<span class="warn">Not used: {m.unused}.</span>{/if}
              </li>
            {/each}
          </ul>
        {:else}
          <p class="note">None yet.</p>
        {/if}
        <div role="status">
          {#each qualityLines(view) as line (line)}<p>{line}</p>{/each}
        </div>
      {:else if !failed}
        <p role="status">Reading the {source.noun}.</p>
      {/if}
      {#if refused}<p class="err" role="alert">{refused}</p>{/if}
      {#if asking}
        <div class="nav" role="alertdialog" aria-label="Remove this mark?">
          <p>Remove this mark?</p>
          <button class="btn small" disabled={busy} onclick={removeAsked}>Remove it</button>
          <button class="btn small" onclick={() => (asking = null)}>Keep it</button>
        </div>
      {/if}
      <div class="nav">
        <button class="btn small" disabled={!removable || busy} onclick={remove}>Remove mark</button>
        <button class="btn small" disabled={!undos.length || busy} onclick={undo}>Undo</button>
        <button class="btn small" onclick={onclose}>Close</button>
      </div>
      <p class="note keys">
        <span class="kbd">N</span> <span class="kbd">P</span> photograph, <span class="kbd">arrows</span> move (with <span class="kbd">Alt</span> finer), <span class="kbd">Enter</span> zoom or save, <span class="kbd">C</span> target’s centre,
        <span class="kbd">Esc</span> discard, then whole photograph, <span class="kbd">Delete</span> remove.
      </p>
    </aside>

    <div class="main">
      <ul class="strip" aria-label="Photographs to mark">
        {#each offered as p (photoKey(p))}
          <li>
            <button type="button" class={['thumb', key === photoKey(p) && 'here']} aria-pressed={key === photoKey(p)} onclick={() => choose(p)} {@attach thumbnail(p)}>
              {#if thumbs[photoKey(p)]}<img src={thumbs[photoKey(p)]} alt="" />{:else}<span class="blank"></span>{/if}
              <span class="mono">{p.name}</span>
            </button>
          </li>
        {/each}
      </ul>
      {#if view && !offered.length}<p class="note">No photograph is left to offer for this {source.noun}.</p>{/if}

      {#if shown}
        <div class="head">
          <p class="mono">{shown.name}</p>
          <p class="note">
            {#if crop}Click where the point is, or move with the arrows. Enter or Save mark stores it.{:else}Click where to zoom in. Nothing is marked by this click.{/if}
            {#if guide?.kind === 'line'} The dashed line: the point lies along it.{:else if guide?.kind === 'ring'} The ring is where your earlier marks put the point. Mark what you see; if the target is not in it, an earlier mark is wrong.{/if}
            {#if crop && guide && !guideShows(guide, crop)} It does not cross this part of the photograph.{/if}
          </p>
          {#if crop}
            <button class="btn small primary" disabled={!saveable(pending, loaded) || busy} onclick={save}>Save mark</button>
            <button class="btn small" onclick={leaveZoom}>Whole photograph</button>
          {/if}
        </div>
        <div class="surface">
          <!-- A surface to point at, where the keys do what the pointer does. -->
          <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
          <div class="stage" role="application" tabindex="0" aria-label={crop ? `${shown.name}, zoomed: arrows move the mark, Enter saves it` : `${shown.name}, whole: arrows choose where, Enter zooms in`} bind:this={stage} onkeydown={stageKeys}>
            {#if crop}
              <div class="scroll" bind:this={scroller}>
                <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
                <div class="zoom" data-zoom style:width="{crop.w * ZOOM}px" style:height="{crop.h * ZOOM}px" onclick={(e) => click(clicked(pending, under(e, crop!), loaded, e.detail))}>
                  {#if cut && loaded}<img src={cut.url} alt="" draggable="false" />{:else}<p class="state">Cutting from the photograph.</p>{/if}
                  <svg viewBox="{crop.x} {crop.y} {crop.w} {crop.h}" preserveAspectRatio="none" aria-hidden="true">
                    {#if guide}{@render aid(guide, 0)}{/if}
                    {#if mark && !mark.unused}<g class="saved"><PointMark kind="given" at={[mark.x, mark.y]} px={1 / ZOOM} /></g>{/if}
                    {#if pending}<circle class="pending" cx={pending[0]} cy={pending[1]} r="6" stroke-dasharray="3 3" /><path class="pending" d="M {pending[0] - 4} {pending[1]} h 3 m 2 0 h 3 M {pending[0]} {pending[1] - 4} v 3 m 0 2 v 3" />{/if}
                  </svg>
                </div>
              </div>
            {:else}
              <div class="fit">
                <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
                <div class="whole" data-whole style:--ratio={shown.width / shown.height} style:aspect-ratio="{shown.width} / {shown.height}" onclick={(e) => zoom(under(e, { x: 0, y: 0, w: shown!.width, h: shown!.height }))}>
                  {#if whole && whole.key === key}<img src={whole.url} alt="" draggable="false" />{:else}<p class="state">Reading the photograph.</p>{/if}
                  <svg viewBox="0 0 {shown.width} {shown.height}" preserveAspectRatio="none" aria-hidden="true">
                    {#if guide}{@render aid(guide, shown.width / 120)}{/if}
                    {#if mark && !mark.unused}<PointMark kind="given" at={[mark.x, mark.y]} px={shown.width / 900} />{/if}
                    {#if cursor}<path class="cursor" d="M {cursor[0]} 0 V {shown.height} M 0 {cursor[1]} H {shown.width}" />{/if}
                  </svg>
                </div>
              </div>
            {/if}
          </div>
          <!-- Over the picture, so that it does not move under the pointer, and outside the stage,
               whose Enter saves. -->
          <div role="status" class="centred">
            {#if moved}
              <div>
                <span>Moved to the target’s centre.</span>
                <button class="btn small" onclick={() => (pending = moved.click)}>Use my click</button>
              </div>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>
</Dialog>

<style>
  .mark { flex: 1; min-height: 0; font-family: var(--ui); display: grid; grid-template-columns: minmax(230px, 300px) minmax(0, 1fr); grid-template-rows: minmax(0, 1fr); gap: var(--sp-4); }
  p, h3, h4 { margin: 0; overflow-wrap: anywhere; }
  h4 { font-size: var(--fs-md); }
  aside { display: flex; flex-direction: column; gap: var(--sp-2); overflow-y: auto; min-height: 0; padding-right: var(--sp-1); }
  .note { color: var(--text-dim); font-size: var(--fs-sm); }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
  .nav { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
  ul { list-style: none; margin: 0; padding: 0; }
  .marks { display: grid; gap: var(--sp-2); font-size: var(--fs-sm); }
  .marks li { display: grid; gap: 2px; justify-items: start; padding: var(--sp-1) var(--sp-2); border: 1px solid var(--border); border-radius: var(--r-2); }
  .marks li.here { border-color: var(--accent); }
  .link { border: 0; background: none; padding: 0; color: var(--accent-ink); text-decoration: underline; cursor: pointer; }
  .link:disabled { color: var(--text-dim); text-decoration: none; cursor: default; }
  .keys { line-height: 1.9; margin-top: auto; }
  .main { display: flex; flex-direction: column; gap: var(--sp-2); min-width: 0; min-height: 0; }
  .strip { display: flex; gap: var(--sp-2); overflow-x: auto; flex: none; padding: 2px; }
  .strip li { flex: none; }
  .thumb { display: grid; gap: 2px; justify-items: center; width: 116px; padding: var(--sp-1); border: 1px solid var(--border); border-radius: var(--r-2); background: var(--bg-field); color: var(--text); cursor: pointer; }
  .thumb.here { border-color: var(--accent); background: var(--accent-soft); }
  .thumb img, .blank { width: 104px; height: 70px; object-fit: contain; }
  .thumb .mono { max-width: 104px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--fs-xs); }
  .head { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-3); }
  .head .note { flex: 1; min-width: 220px; }
  .surface { position: relative; flex: 1; display: flex; flex-direction: column; min-height: 240px; }
  .centred { position: absolute; left: var(--sp-3); bottom: var(--sp-3); max-width: calc(100% - 2 * var(--sp-3)); font-size: var(--fs-sm); }
  .centred div { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); padding: var(--sp-1) var(--sp-2); background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--r-2); }
  .stage { flex: 1; min-height: 240px; display: flex; flex-direction: column; background: var(--bg-field); border: 1px solid var(--border); border-radius: var(--r-2); }
  .fit { flex: 1; min-height: 0; container-type: size; display: grid; place-items: center; }
  .whole { position: relative; width: min(100cqw, 100cqh * var(--ratio)); cursor: zoom-in; }
  .scroll { flex: 1; min-height: 0; overflow: auto; }
  /* Kept at its own size in the scrolled box: a mark is read from where the pointer is in it. */
  .zoom { position: relative; margin: 0 auto; cursor: crosshair; }
  img { display: block; user-select: none; }
  .whole img, .zoom img { position: absolute; inset: 0; width: 100%; height: 100%; }
  .zoom img { image-rendering: pixelated; }
  svg { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
  .state { position: absolute; left: var(--sp-2); top: var(--sp-2); padding: var(--sp-1) var(--sp-2); background: var(--bg-panel); border-radius: var(--r-2); font-size: var(--fs-sm); }
  /* Drawn on the photograph: its colours, not the theme's, as PointMark's. */
  .edge, .guide, .pending, .cursor { fill: none; vector-effect: non-scaling-stroke; }
  .edge { stroke: #000; stroke-width: 4; stroke-opacity: .6; }
  .guide { stroke: #ffd400; stroke-width: 2; stroke-dasharray: 8 6; }
  .pending { stroke: #00d8ff; stroke-width: 2; }
  .cursor { stroke: #fff; stroke-width: 1; stroke-dasharray: 2 3; mix-blend-mode: difference; }
  @media (max-width: 720px) {
    .mark { display: flex; flex-direction: column; overflow-y: auto; }
    aside { overflow: visible; flex: none; }
    .main { flex: none; }
    .surface { flex: none; }
    .stage { height: 60vh; flex: none; }
  }
</style>
