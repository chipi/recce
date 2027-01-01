<script lang="ts">
  // The quality report (RC-05 section 7, RC-M3 without AI): what the reconstruction is, what it is
  // fit for, what it does not know, and what to shoot next. The datasheet's readable side; the
  // datasheet itself stays one click away.
  import { onMount, tick } from 'svelte';
  import { goto } from '$app/navigation';
  import { api, ApiError, type Datasheet, type GapsDoc } from '#lib/api.ts';
  import { projectInfo } from '#lib/projectContext.svelte.ts';
  import { clearFrame, frame } from '#lib/frame.svelte.ts';
  import { stamps } from '#lib/readiness.ts';
  import type { Scale } from '#lib/measure.ts';
  import { flat, fromGps, isMetric, scaleShort, when } from '#lib/stats.ts';
  import { gapLabel, gapVar } from '#lib/model.ts';
  import { evidenceLine, POSSIBLE_TITLE, UNCHECKED_TITLE, watchFindings, type Finding, type Findings } from '#lib/findings.ts';
  import Page from '#lib/ui/Page.svelte';
  import Banner from '#lib/ui/Banner.svelte';
  import EmptyState from '#lib/ui/EmptyState.svelte';
  import StampCard from '#lib/ui/Stamp.svelte';
  import PlacementLine from '#lib/PlacementLine.svelte';
  import OutcomeBadge from '#lib/OutcomeBadge.svelte';
  import CheckPoints from '#lib/CheckPoints.svelte';
  import SizeCard from '#lib/SizeCard.svelte';
  import SizeLengths from '#lib/SizeLengths.svelte';
  import SizePicture from '#lib/SizePicture.svelte';
  import type { Drawing } from '#lib/size.ts';
  import ScaleBars from '#lib/ScaleBars.svelte';
  import SheetPhotos from '#lib/SheetPhotos.svelte';
  import type { CheckPoints as Checked } from '#lib/checkPoints.ts';
  import ProductIcon from '#lib/ProductIcon.svelte';
  import { productsLine } from '#lib/placement.ts';
  import { withPass } from '#lib/passes.ts';
  import { shownThings, watchNextPass, type NextPassAnswer } from '#lib/nextPass.ts';
  import FileText from 'phosphor-svelte/lib/FileTextIcon';

  const info = projectInfo();
  let sheet = $state<Datasheet | null>(null);
  let gaps = $state<GapsDoc | null>(null);
  let sized = $state<Scale | null>(null);
  let loaded = $state(false);
  let findings = $state.raw<Findings | null>(null);
  let findingsFailed = $state('');
  // "Before the next pass", as the Live page and the phone have it.
  let next = $state.raw<NextPassAnswer | null>(null);
  let nextFailed = $state('');
  let all = $state(false);
  let error = $state('');
  let raw = $state(false);

  async function load(signal?: AbortSignal) {
    error = '';
    try {
      const [s, g, scale] = await Promise.all([
        api.datasheet(info.id, signal, info.pass).catch((e) => (e instanceof ApiError && e.status === 404 ? null : Promise.reject(e))),
        // The gaps are the preview's of now: not an earlier pass's.
        info.pass ? null : api.gaps(info.id, signal).catch(() => null),
        api.scale(info.id, signal, info.pass).catch(() => null)
      ]);
      sheet = s;
      gaps = g;
      sized = scale;
    } catch (e) {
      if (!signal?.aborted) error = (e as Error).message;
    } finally {
      loaded = true;
    }
  }
  let watching: AbortController | undefined;
  /** What the full pass found and what to do before the next: both change with the size. */
  function watch() {
    watching?.abort();
    const ctrl = (watching = new AbortController());
    findingsFailed = nextFailed = '';
    // 404: no full pass yet, so there is nothing to say of one. 403: a phone is not told them.
    watchFindings(() => api.findings(info.id, ctrl.signal, info.pass), (f) => (findings = f), ctrl.signal).catch((e: Error) => {
      if (ctrl.signal.aborted) return;
      if (!(e instanceof ApiError && (e.status === 404 || e.status === 403))) findingsFailed = e.message;
    });
    // It is said of the newest pass alone.
    if (!info.pass) {
      watchNextPass(() => api.nextPass(info.id, ctrl.signal), (a) => (next = a), ctrl.signal).catch((e: Error) => {
        if (!ctrl.signal.aborted) nextFailed = e.message;
      });
    }
  }
  onMount(() => {
    const ctrl = new AbortController();
    try {
      details = localStorage.getItem(DETAILS) === 'open';
      numbers = localStorage.getItem(NUMBERS) === 'open' || location.hash === '#check-points' || location.hash === '#scale-bars';
    } catch {
      numbers = false;
    }
    void load(ctrl.signal);
    watch();
    return () => {
      ctrl.abort();
      watching?.abort();
      clearFrame();
    };
  });
  $effect(() => {
    frame.crumbs = [{ label: 'Projects', href: '/' }, { label: info.name || info.id, href: withPass(`/projects/${info.id}`, info.pass) }, { label: 'Report' }];
  });

  const list = $derived(stamps(sheet, sized));
  const scaleState = $derived(sized?.state ?? sheet?.scale?.state ?? 'unknown');
  const statement = $derived(sized?.statement ?? sheet?.scale?.statement);
  const factor = $derived(sized ? sized.factor : isMetric(scaleState) ? 1 : null);
  const reg = $derived(sheet?.registration as { photos?: number; registered?: number; share?: number; pieces?: number; components?: number; component_sizes?: number[] } | undefined);
  const mesh = $derived(sheet?.mesh as { triangles?: number; vertices?: number; unit?: string; depth_maps?: number; bbox_min?: number[]; bbox_max?: number[] } | undefined);
  const frameDoc = $derived(sheet?.frame as { name?: string; up?: string; axes?: { up?: string } } | undefined);
  let checked = $state.raw<Checked | null>(null);
  let pointsFailed = $state('');
  // "Can I trust a length on this model?" (ADR-0052): the picture, and under it the numbers.
  let drawing = $state.raw<Drawing>(null);
  let shownLength = $state(0);
  let version = $state(0);
  let numbers = $state(false);
  let picture = $state<HTMLElement>();
  const NUMBERS = 'recce.studio.numbers';
  function keep(open: boolean) {
    numbers = open;
    try {
      localStorage.setItem(NUMBERS, open ? 'open' : '');
    } catch {
      /* private window: the choice lasts this visit */
    }
  }
  // What the page does not say at once: folded, the choice remembered.
  let details = $state(false);
  const DETAILS = 'recce.studio.report.details';
  function keepDetails(open: boolean) {
    details = open;
    try {
      localStorage.setItem(DETAILS, open ? 'open' : '');
    } catch {
      /* private window: the choice lasts this visit */
    }
  }
  async function toNumbers(at: 'points' | 'bars') {
    keep(true);
    await tick();
    const section = document.getElementById(at === 'points' ? 'check-points' : 'scale-bars');
    section?.scrollIntoView();
    section?.querySelector<HTMLElement>('select, input, button')?.focus({ preventScroll: true });
  }
  function changedByCard(found: Checked) {
    checked = found;
    version += 1;
    void load();
    watch();
  }
  // The pass found the printed sheet: it sized the model, or did not agree with itself.
  const hasSheet = $derived(sheet?.kind === 'full' && !!((sheet.scale as { markers?: unknown } | undefined)?.markers || (sheet.sfm as { marker_check?: unknown } | undefined)?.marker_check));
  const limits = $derived((sheet?.limits as string[] | undefined) ?? []);
  const made = $derived(productsLine(sheet?.product_states, reg));
  // A full pass says what to photograph itself: the preview's gaps stand only without one.
  const full = $derived(sheet?.kind === 'full');
  const open = $derived(full ? [] : (gaps?.gaps ?? []).filter((g) => g.status?.state !== 'closed'));
  const plan = $derived(next?.state === 'ready' ? next : null);
  const ready = $derived(findings?.state === 'ready' ? findings : null);
  const size = $derived.by(() => {
    const a = mesh?.bbox_min;
    const b = mesh?.bbox_max;
    if (!a || !b || a.length < 3 || b.length < 3) return null;
    return [0, 1, 2].map((i) => ((b[i] - a[i]) * (factor ?? 1)).toFixed(2));
  });
</script>

<Page title="Quality report">

  {#if error}
    <Banner>
      The report did not load: {error}
      {#snippet action()}<button class="btn small" onclick={() => load()}>Try again</button>{/snippet}
    </Banner>
  {/if}

  {#if loaded && !sheet && !error}
    <EmptyState icon={FileText} title="No report yet">
      <p>The preview writes a datasheet when a run ends; the full pass writes a fuller one. Finish a capture, or start a full pass from the live view.</p>
      {#snippet actions()}<a class="btn primary" href={withPass(`/projects/${info.id}`, info.pass)}>Open the live view</a>{/snippet}
    </EmptyState>
  {:else if sheet}
    <section class="size" aria-label="Can I trust a length on this model?">
      <h2>Can I trust a length on this model?</h2>
      <div class="sizebox" bind:this={picture}>
        <SizePicture project={info.id} {sheet} pass={info.pass} draw={drawing} up={checked?.placement?.covers ? null : (checked?.placement?.up ?? null)} />
        <SizeCard project={info.id} pass={info.pass} failed={pointsFailed} {checked} sized={sized} bind:index={shownLength} bind:draw={drawing} onchange={changedByCard} onnumbers={toNumbers} ontype={() => goto(`/projects/${info.id}?measure=1`)} />
      </div>
      <details class="numbers" open={numbers} ontoggle={(e) => keep(e.currentTarget.open)}>
        <summary>The numbers</summary>
        <div class="tables">
          <SizeLengths lengths={checked?.lengths ?? null} unit={checked?.given?.unit ?? 'unknown'} index={shownLength} onpick={(i) => ((shownLength = i), picture?.scrollIntoView({ block: 'nearest' }))} />
          {#key version}
            <CheckPoints project={info.id} pass={info.pass} onfail={(why) => (pointsFailed = why)} onchange={(found, changed) => { checked = found; if (changed) { shownLength = 0; void load(); watch(); } }} />
          {/key}
          <ScaleBars project={info.id} pass={info.pass} scale={sized} onchange={() => { void load(); watch(); }} />
        </div>
      </details>
    </section>

    <div class="plain">
        <OutcomeBadge outcome={sheet.outcome} products={sheet.product_states} />
        {#if sheet.outcome?.state === 'partial'}<p class={['why', sheet.outcome.poor ? 'err' : 'warn']}>{sheet.outcome.reasons.join('; ')}</p>{/if}
        {#if made}<p class="why warn">{made}</p>{/if}
        <PlacementLine project={info.id} registration={reg} outcome={sheet.outcome} link={!info.pass} />

        {#if ready?.measured.length}
          <h2>What is wrong</h2>
          <ol class="findings">{#each ready.measured as f (f.id)}{@render finding(f)}{/each}</ol>
        {/if}
        <h2>What next?</h2>
        {#if !full}
          {#if open.length}
            <ol class="gaps">
              {#each open as g (g.id)}
                <li style:--kind={gapVar(g.kind)}>
                  <b>{g.text?.title ?? gapLabel(g.kind)}</b>
                  {#if g.text?.instruction}<span>{g.text.instruction}</span>{/if}
                  {#if g.text?.where}<span class="faint">{g.text.where}</span>{/if}
                </li>
              {/each}
            </ol>
          {:else}
            <p class="note">{gaps ? 'No open gaps.' : 'The gap list did not load.'}</p>
          {/if}
        {:else if info.pass}
          <p class="note">This is an earlier pass. <a href={`/projects/${info.id}/report`}>Before the next pass is said for the newest one.</a></p>
        {:else if nextFailed}
          <p class="note">Before the next pass did not load: {nextFailed}</p>
        {:else if !plan}
          <p class="note" role="status">Reading the full pass and its photographs. A large set takes a few minutes.</p>
        {:else}
          {#if plan.change}<p>{plan.change}</p>{/if}
          {#if plan.added}<p class="why warn">{plan.added}</p>{/if}
          {#if plan.headline}<p>{plan.headline}</p>{/if}
          {#if plan.things.length}
            <ol class="tasks">
              {#each shownThings(plan, all) as thing (thing.id)}
                <li>
                  <span class="number">{thing.number}</span>
                  <b>{thing.do}</b>
                  <span>{thing.why}</span>
                  <span class="faint">{thing.where}{thing.state === 'open' ? ' Still to do since the pass before.' : ''}</span>
                </li>
              {/each}
            </ol>
          {/if}
          {#if plan.things.length > plan.top}
            <button class="btn small more" onclick={() => (all = !all)}>{all ? 'Show fewer' : `Show all (${plan.things.length})`}</button>
          {/if}
          {#if plan.fixed?.length}
            <ul class="limits" aria-label="Fixed since the pass before">{#each plan.fixed as f (f.id)}<li>Fixed, {f.number}: {f.do}</li>{/each}</ul>
          {/if}
          {#if plan.note}<p class="note">{plan.note}</p>{/if}
          {#if plan.things.length}<p class="note"><a href={`/projects/${info.id}?plan=1`}>Open the plan on the model</a></p>{/if}
        {/if}
      {#if findingsFailed}<p class="note">The findings of the full pass did not load: {findingsFailed}</p>{/if}
    </div>

    <details class="numbers all" open={details} ontoggle={(e) => keepDetails(e.currentTarget.open)}>
      <summary>All the details{#if limits.length}<span class="count">{limits.length} {limits.length === 1 ? 'thing' : 'things'} this model does not know</span>{/if}</summary>
      <div class="cols">
        <article class="doc">
        <p class="kicker mono">{[sheet.kind === 'full' ? 'Full pass' : 'Preview', typeof sheet.made_at === 'string' ? when(sheet.made_at) : '', typeof sheet.reconstruction === 'string' ? sheet.reconstruction : ''].filter(Boolean).join(' · ')}</p>
        <h2>{scaleShort(scaleState, fromGps(sized, sheet))}</h2>
        {#if statement}<p class="lead">{statement}</p>{/if}
        <!-- The point of the report: said before any number. -->
        <section class="unknown" aria-label="What it does not know">
          <h3>What it does not know</h3>
          {#if limits.length}
            <ul class="limits">{#each limits as l, i (i)}<li>{l}</li>{/each}</ul>
          {:else if !checked?.given}
            <p class="note">The datasheet lists no limits.</p>
          {/if}
          {#if plan?.cannot_tell.length}<p class="note">{plan.cannot_tell.join(' ')}</p>{/if}
        </section>

        {#if hasSheet}<SheetPhotos project={info.id} pass={info.pass} />{/if}

        <h3>What it holds</h3>
        <dl class="kv">
          {#if reg}
            <dt>Photographs joined</dt><dd>{reg.registered ?? 0} / {reg.photos ?? 0}</dd>
            {#if typeof (reg.pieces ?? reg.components) === 'number'}<dt>Pieces</dt><dd>{reg.pieces ?? reg.components}{#if reg.component_sizes?.length} <span class="unit">({reg.component_sizes.join(', ')} photographs)</span>{/if}</dd>{/if}
          {/if}
          {#if mesh?.triangles}<dt><span class="of"><ProductIcon name="mesh" /></span>Mesh</dt><dd>{mesh.triangles.toLocaleString()} <span class="unit">triangles</span></dd>{/if}
          {#if mesh?.depth_maps}<dt>Depth maps fused</dt><dd>{mesh.depth_maps}</dd>{/if}
          {#if size}<dt>Extent</dt><dd>{size.join(' × ')} <span class="unit">{factor === null ? 'model units' : 'm'}</span></dd>{/if}
          {#if frameDoc?.name}<dt>Frame</dt><dd>{frameDoc.name}, up {frameDoc.up ?? frameDoc.axes?.up ?? 'unknown'}</dd>{/if}
        </dl>

        {#if full || findings}
          <h3>What the pass found</h3>
          {#if findings?.state === 'computing'}
            <p class="note" role="status">Reading the full pass and its photographs for findings. A large set takes a few minutes.</p>
          {/if}
          {#if ready?.rerun}<p class="note">{ready.rerun}</p>{/if}
          {#if ready && (ready.measured.length || ready.unchecked.length || ready.possible.length)}
            {#if !ready.measured.length}<p class="note">Nothing checked on real sets was found.</p>{/if}
            {#if ready.unchecked.length}
              <details class="unchecked">
                <summary>{UNCHECKED_TITLE} ({ready.unchecked.length})</summary>
                <ul class="findings">{#each ready.unchecked as f (f.id)}{@render finding(f)}{/each}</ul>
              </details>
            {/if}
            {#if ready.possible.length}
              <h4>{POSSIBLE_TITLE}</h4>
              <ul class="findings">{#each ready.possible as f (f.id)}{@render finding(f)}{/each}</ul>
            {/if}
          {:else if ready && !ready.rerun}
            <p class="note">No findings from the full pass.</p>
          {/if}
        {/if}
        {#if ready?.not_computed.length}
          <details class="note">
            <summary>Not assessed ({ready.not_computed.length})</summary>
            <ul class="limits">{#each ready.not_computed as n (n.what)}<li>{n.what}: {n.why}</li>{/each}</ul>
          </details>
        {/if}
          <button class="btn small" onclick={() => (raw = !raw)} aria-pressed={raw}><ProductIcon name="datasheet" on={raw} /><span>{raw ? 'Hide' : 'Show'} the datasheet</span></button>
      </article>

      <aside class="stamps" aria-label="Readiness">
        <h3 class="side">Fit for</h3>
        {#each list as s (s.id)}<StampCard stamp={s} />{/each}
        <p class="note">Each stamp is a rule over the datasheet, stated beside it; none is a judgement.</p>
      </aside>
      </div>

    {#if raw}
      <section class="raw" aria-label="The datasheet">
        <!-- The stored `confidence` is a label of the method, not a probability. -->
        <dl class="kv">{#each flat(sheet).filter(([k]) => k !== 'sfm.upright.confidence') as [k, v] (k)}<dt class="mono">{k}</dt><dd>{v}</dd>{/each}</dl>
      </section>
    {/if}
  {#if info.detail?.history?.length}
    <section class="hist" aria-label="History">
      <h3>History</h3>
      <ul>
        {#each info.detail.history as h, i (i)}<li><span class="mono faint">{when(h.at)}</span><span>{h.what}</span></li>{/each}
      </ul>
    </section>
  {/if}
    </details>
  {:else if info.detail?.history?.length}
    <section class="hist" aria-label="History">
      <h3>History</h3>
      <ul>
        {#each info.detail.history as h, i (i)}<li><span class="mono faint">{when(h.at)}</span><span>{h.what}</span></li>{/each}
      </ul>
    </section>
  {/if}
</Page>

{#snippet finding(f: Finding)}
  <li>
    <b>{f.title}</b>
    {#if f.instruction}<span>{f.instruction}</span>{/if}
    <span class="faint">{f.because}</span>
    <ul class="evidence">{#each f.evidence as e, i (i)}<li>{evidenceLine(e)}</li>{/each}</ul>
  </li>
{/snippet}

<style>
  .size { display: grid; gap: var(--sp-3); min-width: 0; margin-bottom: var(--sp-6); }
  .size h2 { font-size: var(--fs-2xl); font-weight: 600; }
  .sizebox { border: 1px solid var(--border); border-radius: var(--r-3); overflow: hidden; min-width: 0; }
  .numbers { border: 1px solid var(--border); border-radius: var(--r-3); }
  .plain { margin: var(--sp-4) 0 var(--sp-6); max-width: 720px; font-size: var(--fs-xl); line-height: 1.5; }
  .plain h2 { margin: var(--sp-6) 0 var(--sp-2); }
  .plain:empty { display: none; }
  .all .cols, .all .raw, .all .hist { padding: 0 var(--sp-4) var(--sp-4); }
  .count { margin-left: var(--sp-3); font-weight: 400; font-size: var(--fs-md); color: var(--text-dim); }
  .numbers > summary { padding: var(--sp-3) var(--sp-4); font-size: var(--fs-lg); font-weight: 600; }
  .tables { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-4); padding: 0 var(--sp-4) var(--sp-4); }
  .cols { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: var(--sp-8); align-items: start; }
  .doc { font-family: var(--serif); font-size: var(--fs-lg); line-height: 1.6; display: grid; gap: var(--sp-3); min-width: 0; }
  .doc .kv { font-family: var(--ui); font-size: var(--fs-md); }
  .of { display: inline-flex; margin-right: var(--sp-1); vertical-align: -2px; }
  .why { font-family: var(--ui); font-size: var(--fs-md); overflow-wrap: anywhere; }
  .why.warn { color: var(--warn-ink); }
  .why.err { color: var(--error-ink); }
  .kicker { color: var(--text-faint); font-family: var(--mono); }
  .doc h2 { font-family: var(--serif); font-size: 26px; font-weight: 500; }
  .lead { font-size: var(--fs-xl); color: var(--text); max-width: 62ch; }
  .doc h3, .side, .hist h3 { font-family: var(--ui); margin-top: var(--sp-4); font-size: var(--fs-xs); letter-spacing: .08em; text-transform: uppercase; color: var(--text-faint); }
  .side { margin-top: 0; }
  .unknown { border: 1px solid var(--warn); border-left-width: 3px; border-radius: var(--r-2); padding: var(--sp-3) var(--sp-4); }
  .unknown h3 { margin-top: 0; }
  .limits { margin: 0; padding-left: var(--sp-5); display: grid; gap: var(--sp-1); max-width: 64ch; }
  .gaps { margin: 0; padding: 0; list-style: none; display: grid; gap: var(--sp-3); counter-reset: g; }
  .gaps li { display: grid; gap: 2px; padding-left: var(--sp-6); position: relative; counter-increment: g; max-width: 64ch; }
  .gaps li::before {
    content: counter(g); position: absolute; left: 0; top: 3px; width: 18px; height: 18px; border-radius: 50%;
    background: var(--kind); color: var(--pin-text); font: 600 var(--fs-xs)/18px var(--mono); text-align: center;
  }
  .gaps b { font-weight: 500; }
  .tasks { margin: 0; padding: 0; list-style: none; display: grid; gap: var(--sp-3); }
  .tasks li { display: grid; gap: 2px; padding-left: var(--sp-6); position: relative; max-width: 64ch; }
  .tasks b { font-weight: 500; }
  .number { position: absolute; left: 0; top: 3px; width: 18px; height: 18px; border-radius: 50%; background: var(--plan-weak); color: var(--plan-ink); font: 600 var(--fs-xs)/18px var(--mono); text-align: center; }
  .more { justify-self: start; }
  .findings { margin: 0; padding: 0; list-style: none; display: grid; gap: var(--sp-4); }
  .findings > li { display: grid; gap: 2px; max-width: 64ch; overflow-wrap: anywhere; }
  .findings b { font-weight: 500; }
  .evidence { margin: var(--sp-1) 0 0; padding-left: var(--sp-5); font-family: var(--ui); font-size: var(--fs-sm); color: var(--text-dim); }
  .doc h4 { font-family: var(--ui); margin-top: var(--sp-3); font-size: var(--fs-md); font-weight: 500; }
  details summary { cursor: pointer; }
  .unchecked > summary { font-family: var(--ui); font-size: var(--fs-md); font-weight: 500; }
  .unchecked > ul { margin-top: var(--sp-3); }
  .stamps { display: grid; gap: var(--sp-3); position: sticky; top: var(--sp-4); }
  .raw { padding: var(--sp-4); background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--r-3); overflow-x: auto; }
  .raw .kv dd { text-align: left; }
  .hist ul { list-style: none; margin: var(--sp-2) 0 0; padding: 0; display: grid; gap: var(--sp-1); font-size: var(--fs-sm); color: var(--text-dim); }
  .hist li { display: grid; grid-template-columns: 140px minmax(0, 1fr); gap: var(--sp-3); }
  @media (max-width: 860px) {
    .cols { grid-template-columns: minmax(0, 1fr); }
    .stamps { position: static; }
    .hist li { grid-template-columns: minmax(0, 1fr); gap: 0; }
  }
</style>
