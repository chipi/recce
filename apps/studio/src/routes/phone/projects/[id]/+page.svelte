<script lang="ts">
  // A project's results for a paired phone (RC-IA): the model full-bleed and a sheet under it.
  // The app opens this page; it has none of the Studio's own bars.
  import { onMount, tick } from 'svelte';
  import { page } from '$app/state';
  import { API_BASE, ApiError, api, authHeaders, request, type Datasheet } from '#lib/api.ts';
  import { auth } from '#lib/auth.svelte.ts';
  import { readBytes, type Progress } from '#lib/products.ts';
  import { stamps } from '#lib/readiness.ts';
  import type { Scale } from '#lib/measure.ts';
  import { lazyThumb, thumbCache } from '#lib/thumbs.ts';
  import type { PassView } from '#lib/pass.ts';
  import Icon from '#lib/Icon.svelte';
  import Viewer from '#lib/phone/Viewer.svelte';
  import OutcomeBadge from '#lib/OutcomeBadge.svelte';
  import { unsaid } from '#lib/placement.ts';
  import {
    bareWords, carriedWords, firstShown, fullLabel, lightLabel, limitsOf, limitsWords, madeWords, megabytes, refusedWords, noPassLines, noun, offers, summaryLine, unplacedRows, warningLines,
    type Offer, type PhoneSummary, type ProductId
  } from '#lib/phone/results.ts';
  import CornersOut from 'phosphor-svelte/lib/CornersOutIcon';
  import Warning from 'phosphor-svelte/lib/WarningIcon';
  import CaretUp from 'phosphor-svelte/lib/CaretUpIcon';
  import CaretDown from 'phosphor-svelte/lib/CaretDownIcon';
  import CaretLeft from 'phosphor-svelte/lib/CaretLeftIcon';
  import ImageBroken from 'phosphor-svelte/lib/ImageBrokenIcon';
  import DownloadSimple from 'phosphor-svelte/lib/DownloadSimpleIcon';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';
  import XCircle from 'phosphor-svelte/lib/XCircleIcon';
  import Question from 'phosphor-svelte/lib/QuestionIcon';
  import ProductIcon from '#lib/ProductIcon.svelte';

  const id = $derived(page.params.id ?? '');
  const word = { pass: 'Ready', fail: 'Not ready', unknown: 'Not known' } as const;
  const verdicts = { pass: CheckCircle, fail: XCircle, unknown: Question } as const;

  let summary = $state.raw<PhoneSummary | null>(null);
  let sheet = $state.raw<Datasheet | null>(null);
  let sized = $state.raw<Scale | null>(null);
  let error = $state('');
  let open = $state<'closed' | 'summary' | 'unplaced'>('closed');
  let viewer = $state<Viewer>();
  let shown = $state<ProductId | null>(null);
  let wanted = $state<ProductId | null>(null);
  let cameras = $state.raw<PassView | null>(null);
  let full = $state<Partial<Record<ProductId, boolean>>>({});
  let loading = $state('');
  let failure = $state('');
  // The product whose light copy the Studio could not make: its full file is offered.
  let refused = $state.raw<Offer | null>(null);

  const thumbs = $derived(thumbCache(id, 4));
  const products = $derived(summary ? offers(summary) : []);
  const line = $derived(summaryLine(sheet, sized, summary?.photographs, summary?.line));
  const warnings = $derived(summary ? warningLines(summary) : []);
  const rows = $derived(unplacedRows(summary?.photographs));
  const limits = $derived(limitsOf(sheet));
  const list = $derived(sheet ? stamps(sheet, sized) : []);
  const current = $derived(products.find((p) => p.id === shown));
  const bare = $derived(bareWords(cameras?.cameras.length ?? 0));

  // Light copies downloaded once; a full original is not held after it is drawn.
  const kept = new Map<ProductId, ArrayBuffer>();
  let turn = 0;
  let abort = new AbortController();

  async function light(offer: Offer, progress: Progress, signal: AbortSignal) {
    const have = kept.get(offer.id);
    if (have) return have;
    let res: Response;
    for (;;) {
      res = await fetch(`${API_BASE}/projects/${id}/phone/${offer.id}`, { headers: authHeaders(), signal });
      if (res.status !== 202) break;
      // Being made: asked again, or the Studio stops making it.
      loading = 'Preparing a light copy…';
      await new Promise((r) => setTimeout(r, 2000));
      signal.throwIfAborted();
    }
    if (!res.ok) {
      const said = await res.json().then((j) => String(j.detail ?? '')).catch(() => '');
      throw new ApiError(res.status, said || res.statusText);
    }
    const buf = await readBytes(res, progress);
    kept.set(offer.id, buf);
    return buf;
  }

  async function load(offer: Offer, original = false) {
    if (offer.state !== 'ready') {
      failure = offer.note;
      return;
    }
    const mine = ++turn;
    abort.abort();
    abort = new AbortController();
    const { signal } = abort;
    wanted = offer.id;
    failure = '';
    refused = null;
    const what = noun(offer);
    const progress: Progress = (received, total) => {
      if (mine !== turn) return;
      loading = total ? `Loading the ${what} · ${Math.round(received / 1e6)} of ${megabytes(total)}` : `Loading the ${what} · ${megabytes(received)}`;
    };
    const asFull = original || !!full[offer.id];
    loading = asFull || offer.bytes || kept.has(offer.id) ? `Loading the ${what}` : 'Preparing a light copy…';
    try {
      await viewer!.show(offer.id, `${offer.id}:${asFull}`, async () => {
        const buf = asFull && offer.path ? await api.file(id, offer.path, signal, progress) : await light(offer, progress, signal);
        if (mine !== turn) throw new DOMException('replaced', 'AbortError');
        loading = `Drawing the ${what}`;
        return buf;
      });
      if (mine !== turn) return;
      shown = offer.id;
      full[offer.id] = asFull;
    } catch (e) {
      if (mine !== turn || signal.aborted) return;
      const uncopied = !asFull && e instanceof ApiError && e.status === 422;
      failure = uncopied ? refusedWords((e as Error).message) : `The ${what} did not load: ${(e as Error).message}`;
      if (uncopied && offer.path) refused = offer;
    }
    if (mine === turn) loading = '';
  }

  async function read() {
    error = '';
    try {
      const got = await request<PhoneSummary>(`/projects/${id}/phone`);
      if (got.pass) {
        [sheet, sized, cameras] = await Promise.all([
          api.datasheet(id).catch(() => null), api.scale(id).catch(() => null), api.passCameras(id).catch(() => null)
        ]);
      }
      summary = got;
      await tick();
      viewer?.setViewpoint(got.viewpoint, !!got.up);
      viewer?.setCameras(cameras?.cameras ?? [], !!got.up);
      const first = offers(got).find((o) => o.id === firstShown(offers(got)));
      if (first) void load(first);
      else if (cameras?.cameras.length) viewer?.showCameras(cameras);
    } catch (e) {
      error = e instanceof ApiError && e.status === 401 ? 'The Studio refused this phone: pair it again.' : (e as Error).message;
    }
  }

  onMount(() => {
    if (!auth.token) error = 'This page opens from the Recce app.';
    else void read();
    return () => {
      abort.abort();
      thumbs.dispose();
    };
  });
</script>

<svelte:head><title>{summary?.name ?? 'Results'}</title></svelte:head>

<div class="phone">
  {#if error}
    <div class="middle" role="alert"><p>{error}</p></div>
  {:else if !summary}
    <div class="middle" role="status"><p>Loading the results</p></div>
  {:else if !summary.pass}
    <div class="middle">
      {#each noPassLines(summary) as text, i (i)}<p class={[i && 'dim']}>{text}</p>{/each}
    </div>
  {:else}
    <div class="stage">
      <Viewer bind:this={viewer} />
      {#if loading}<p class="pill" role="status">{loading}</p>{:else if failure}<p class="pill bad" role="alert">{failure}</p>{/if}
    </div>

    <div class={['sheet', open !== 'closed' && 'tall']}>
      <div class="bar">
        {#if products.length}
          <div class="seg" role="group" aria-label="Product shown">
            {#each products as p (p.id)}
              <button aria-pressed={(wanted ?? shown) === p.id} class={[p.state !== 'ready' && 'off']} onclick={() => load(p)}>
                {#if p.state === 'failed'}<Icon of={Warning} on={(wanted ?? shown) === p.id} />{/if}<span class={['of', p.state === 'failed' && 'lost']}><ProductIcon name={p.id} on={(wanted ?? shown) === p.id} /></span>{p.label}{p.state === 'running' ? ' …' : ''}
              </button>
            {/each}
          </div>
        {:else}
          <p class="dim">{bare}</p>
        {/if}
        <button class="fit" onclick={() => viewer?.fit()}><Icon of={CornersOut} />Fit</button>
      </div>

      <button class="line" aria-expanded={open !== 'closed'} onclick={() => (open = open === 'closed' ? 'summary' : 'closed')}>
        <span>
          <b>{line}</b>
          <OutcomeBadge outcome={summary.outcome} />
          {#if current?.carried}<small>{carriedWords(current)}</small>{/if}
          <small>{madeWords(summary.pass.made_at) && `Full pass · ${madeWords(summary.pass.made_at)}`}</small>
        </span>
        <Icon of={open === 'closed' ? CaretUp : CaretDown} />
      </button>

      {#if warnings.length && open === 'closed'}
        <button class="warn" onclick={() => (open = 'summary')}>
          <Icon of={Warning} on />
          <span>{warnings[0]}{warnings.length > 1 ? ` (+${warnings.length - 1})` : ''}</span>
        </button>
      {/if}

      <!-- What the model does not know comes before what it is good for. -->
      {#if limits.length && open === 'closed'}
        <button class="warn" onclick={() => (open = 'summary')}><Icon of={Warning} on /><span>{limitsWords(limits.length)}</span></button>
      {/if}

      {#if refused}
        <button class="full" onclick={() => load(refused!, true)}><Icon of={DownloadSimple} />{fullLabel(refused)}</button>
      {:else if current && !full[current.id]}
        <button class="full" disabled={!current.path || !!loading} onclick={() => load(current, true)}><Icon of={DownloadSimple} />{lightLabel(current)}</button>
      {/if}

      {#if open === 'summary'}
        <div class="more">
          {#each unsaid(summary.outcome, warnings) as r (r)}<p class="warnrow"><Icon of={Warning} on /><span>{r}</span></p>{/each}
          {#each warnings as w (w)}<p class="warnrow"><Icon of={Warning} on /><span>{w}</span></p>{/each}
          {#each products.filter((p) => p.note && !warnings.includes(p.note)) as p (p.id)}<p class="warnrow"><Icon of={Warning} on /><span>{p.note}</span></p>{/each}
          {#if limits.length}
            <h2 class="limitshead">What this model does not know</h2>
            <ul class="limits">{#each limits as l, i (i)}<li>{l}</li>{/each}</ul>
          {/if}
          {#if rows.length}
            <button class="row" onclick={() => (open = 'unplaced')}><Icon of={ImageBroken} />Not placed: {rows.length}</button>
          {/if}
          <ul class="fits" aria-label="What the model is fit for">
            {#each list as s (s.id)}
              <li class={s.verdict}>
                <p><Icon of={verdicts[s.verdict]} on /><b>{s.use}</b><span class="verdict">{word[s.verdict]}</span></p>
                <p class="dim">{s.because}</p>
              </li>
            {/each}
          </ul>
        </div>
      {:else if open === 'unplaced'}
        <div class="more">
          <button class="row" onclick={() => (open = 'summary')}><Icon of={CaretLeft} />Not placed: {rows.length}</button>
          <ul class="photos">
            {#each rows as r (r.key)}
              <li>
                <i {@attach lazyThumb(thumbs, r.run, r.photo)}></i>
                <span><b>{r.name}</b><small>{r.said}</small></span>
              </li>
            {/each}
          </ul>
        </div>
      {/if}
    </div>
  {/if}
</div>

<style>
  .phone { position: fixed; inset: 0; display: flex; flex-direction: column; background: var(--bg-app); font-size: 15px; -webkit-text-size-adjust: 100%; }
  .middle { margin: auto; padding: var(--sp-6); text-align: center; display: grid; gap: var(--sp-2); }
  .dim { color: var(--text-dim); }
  .stage { position: relative; flex: 1; min-height: 30dvh; }
  .pill {
    position: absolute; top: max(var(--sp-3), env(safe-area-inset-top)); left: 50%; transform: translateX(-50%); width: max-content; max-width: calc(100% - 24px);
    padding: var(--sp-2) var(--sp-3); background: var(--bg-label); border: 1px solid var(--border); border-radius: var(--r-3); color: var(--text-dim); pointer-events: none;
  }
  .pill.bad { color: var(--error-ink); }
  .sheet {
    display: flex; flex-direction: column; gap: var(--sp-2); min-height: 0; max-height: 40dvh; touch-action: pan-y;
    padding: var(--sp-3) max(var(--sp-3), env(safe-area-inset-right)) max(var(--sp-3), env(safe-area-inset-bottom)) max(var(--sp-3), env(safe-area-inset-left));
    background: var(--bg-panel); border-top: 1px solid var(--border);
  }
  .sheet.tall { max-height: 62dvh; }
  button { touch-action: manipulation; cursor: pointer; display: inline-flex; align-items: center; gap: var(--sp-2); background: none; border: 0; padding: 0; text-align: left; }
  .bar { display: flex; gap: var(--sp-2); align-items: center; justify-content: space-between; flex-wrap: wrap; }
  .seg { display: inline-flex; background: var(--bg-field); border: 1px solid var(--border); border-radius: 12px; padding: 2px; }
  .seg button { min-height: 40px; padding: 0 var(--sp-3); border-radius: 10px; color: var(--text-dim); white-space: nowrap; }
  .seg button[aria-pressed='true'] { background: var(--accent-soft); color: var(--accent-ink); }
  .seg button.off { opacity: .6; }
  .of { display: inline-flex; }
  .of.lost { color: var(--error-ink); }
  .fit { min-height: 44px; padding: 0 var(--sp-3); border: 1px solid var(--border); border-radius: 12px; background: var(--bg-field); margin-left: auto; }
  .line { justify-content: space-between; min-height: 44px; }
  .line span { display: grid; gap: 2px; }
  .line b { font-weight: 500; }
  small { color: var(--text-dim); font-size: 13px; }
  .warn, .warnrow { color: var(--warn-ink); display: flex; gap: var(--sp-2); align-items: flex-start; }
  .warn { min-height: 32px; align-items: center; }
  .full, .row { min-height: 44px; color: var(--accent-ink); flex: none; }
  .full:disabled { opacity: .6; }
  .more { overflow-y: auto; -webkit-overflow-scrolling: touch; min-height: 0; display: flex; flex-direction: column; gap: var(--sp-2); }
  .more > * { flex: none; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-3); }
  .limitshead { font-size: 15px; }
  .limits { list-style: disc; padding-left: 20px; gap: var(--sp-2); color: var(--warn-ink); line-height: 1.45; }
  .fits p { display: flex; gap: var(--sp-2); align-items: center; }
  .fits b { font-weight: 500; }
  .verdict { margin-left: auto; font-size: 13px; }
  .pass .verdict, .pass p:first-child :global(.ic) { color: var(--truth-ink); }
  .fail .verdict, .fail p:first-child :global(.ic) { color: var(--error-ink); }
  .fits .dim { font-size: 13px; line-height: 1.45; padding-left: 24px; }
  .photos li { display: flex; gap: var(--sp-3); align-items: flex-start; }
  .photos i { width: 72px; height: 54px; flex: none; border-radius: var(--r-2); background: var(--bg-field) center / cover no-repeat; }
  .photos span { display: grid; gap: 2px; min-width: 0; overflow-wrap: anywhere; }
  .photos b { font-weight: 500; }
</style>
