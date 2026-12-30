<script lang="ts">
  // The plan before the next pass, full screen, for a paired phone (RC-IA). The cards are read
  // first; the drawing comes after them, over what may be a weak connection.
  import { onMount, type Component } from 'svelte';
  import { page } from '$app/state';
  import { ApiError, api } from '#lib/api.ts';
  import { auth } from '#lib/auth.svelte.ts';
  import { watchNextPass, type NextPass, type NextPassAnswer, type Picture } from '#lib/nextPass.ts';
  import { seenBy } from '#lib/plan.ts';
  import { thumbCache } from '#lib/thumbs.ts';
  import PlanPicture from '#lib/PlanPicture.svelte';

  const id = $derived(page.params.id ?? '');
  let answer = $state.raw<NextPassAnswer | null>(null);
  let error = $state('');
  let at = $state(0);
  let all = $state(false);
  let flown = $state(0);
  let loading = $state('Loading the drawing');
  let PlanView = $state.raw<Component<any> | null>(null);

  const thumbs = $derived(thumbCache(id, 4));
  const block = $derived<NextPass | null>(answer?.state === 'ready' ? answer : null);
  const things = $derived(block?.things ?? []);
  const thing = $derived(things[Math.min(at, things.length - 1)]);
  const fixed = $state<{ id: string | null }>({ id: null });
  const done = $derived(block?.fixed?.find((f) => f.id === fixed.id));
  const chips = $derived(all ? things : things.slice(0, block?.top ?? 3));
  // A side is shown by the photographs at its two edges.
  const pictures = $derived<Picture[]>(thing?.between?.length ? thing.between : thing?.picture ? [thing.picture] : []);

  function choose(index: number) {
    fixed.id = null;
    at = index;
    if (index >= (block?.top ?? 3)) all = true;
    flown += 1;
  }
  function pick(picked: string) {
    const index = things.findIndex((t) => t.id === picked);
    if (index >= 0) choose(index);
    else fixed.id = picked;
  }

  onMount(() => {
    const ctrl = new AbortController();
    if (!auth.token) {
      error = 'This page opens from the Recce app.';
      return;
    }
    const ask = () => api.nextPass(id, ctrl.signal, true);
    watchNextPass(ask, (a) => (answer = a), ctrl.signal).catch((e: Error) => {
      if (ctrl.signal.aborted) return;
      error = e instanceof ApiError && e.status === 401 ? 'The Studio refused this phone: pair it again.' : e.message;
    });
    return () => {
      ctrl.abort();
      thumbs.dispose();
    };
  });

  // The drawing's code is fetched only once there are cards to read.
  $effect(() => {
    if (block && !PlanView)
      void import('#lib/phone/PlanView.svelte')
        .then((m) => (PlanView = m.default as Component<any>))
        .catch(() => (loading = 'The drawing did not load. The cards stand as they are.'));
  });
</script>

<svelte:head><title>Before the next pass</title></svelte:head>

<div class="phone">
  {#if error}
    <div class="middle" role="alert"><p>{error}</p></div>
  {:else if !answer}
    <div class="middle" role="status"><p>Loading the plan</p></div>
  {:else if answer.state === 'none'}
    <div class="middle"><p>No full pass yet</p></div>
  {:else if !block}
    <div class="middle" role="status"><p>Reading the last pass. A large set takes a few minutes.</p></div>
  {:else}
    <div class="stage">
      {#if PlanView}
        <PlanView {id} {block} {all} current={done ? done.id : (thing?.id ?? null)} {flown} onpick={pick} onload={(line: string) => (loading = line)} />
      {/if}
      {#if loading}<p class="pill" role="status">{loading}</p>{/if}
    </div>

    <div class="sheet">
      {#if things.length > 1}
        <nav aria-label="Tasks">
          {#each chips as t, i (t.id)}
            <button class="chip" aria-current={!done && i === at ? 'true' : undefined} onclick={() => choose(i)}>{t.number}</button>
          {/each}
          {#if !all && things.length > chips.length}<button class="chip more" onclick={() => (all = true)}>Show all ({things.length})</button>{/if}
        </nav>
      {/if}
      <div class="card" aria-live="polite">
        {#if done}
          <h1><span class="number done">{done.number}</span>Fixed: {done.do}</h1>
        {:else if thing}
          <h1><span class="number">{thing.number}</span>{thing.do}</h1>
          <p>{thing.why}</p>
          {#if pictures.length}
            <div class={['pictures', pictures.length > 1 && 'two']}>
              {#each pictures as p (`${p.run_id}/${p.photo_id}`)}
                <figure>
                  <PlanPicture load={() => thumbs.get(p.run_id, p.photo_id)} turn={p.turn} mark={p.mark} label={p.number ? `Photograph ${p.number}` : p.mark ? 'A photograph with the place circled' : 'A photograph near the place'} />
                  {#if p.number}<figcaption>Photograph {p.number}</figcaption>{/if}
                </figure>
              {/each}
            </div>
          {:else if !seenBy(thing).length}
            <p class="dim">No photograph shows this.</p>
          {/if}
          {#if thing.where || thing.state === 'open'}<p class="dim">{thing.where}{thing.state === 'open' ? ' Still to do since the pass before.' : ''}</p>{/if}
        {:else}
          {#if block.headline}<p>{block.headline}</p>{/if}
          {#if block.change}<p class="dim">{block.change}</p>{/if}
        {/if}
      </div>
      {#if things.length > 1}
        <button class="next" onclick={() => choose(done ? at : (at + 1) % things.length)}>Next</button>
      {/if}
    </div>
  {/if}
</div>

<style>
  .phone { position: fixed; inset: 0; display: flex; flex-direction: column; background: var(--bg-app); font-size: 16px; -webkit-text-size-adjust: 100%; }
  .middle { margin: auto; padding: var(--sp-6); text-align: center; }
  .stage { position: relative; flex: 1; min-height: 42dvh; }
  .pill {
    position: absolute; top: max(var(--sp-3), env(safe-area-inset-top)); left: 50%; transform: translateX(-50%); width: max-content; max-width: calc(100% - 24px); margin: 0;
    padding: var(--sp-2) var(--sp-3); background: var(--bg-label); border: 1px solid var(--border); border-radius: var(--r-3); color: var(--text-dim); pointer-events: none; z-index: 3;
  }
  .sheet {
    display: flex; flex-direction: column; gap: var(--sp-2); min-height: 0; max-height: 52dvh; background: var(--bg-panel); border-top: 1px solid var(--border);
    padding: var(--sp-3) max(var(--sp-3), env(safe-area-inset-right)) max(var(--sp-3), env(safe-area-inset-bottom)) max(var(--sp-3), env(safe-area-inset-left));
  }
  nav { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
  button { touch-action: manipulation; cursor: pointer; }
  .chip { min-width: 44px; min-height: 44px; border-radius: 22px; border: 1px solid var(--border); background: var(--bg-field); font: 600 17px var(--mono); }
  .chip[aria-current='true'] { background: var(--plan-weak); border-color: var(--plan-weak); color: var(--plan-ink); }
  .chip.more { padding: 0 var(--sp-3); font: inherit; }
  .card { overflow-y: auto; -webkit-overflow-scrolling: touch; min-height: 0; display: flex; flex-direction: column; gap: var(--sp-2); }
  .card > * { flex: none; margin: 0; }
  h1 { font-size: 18px; line-height: 1.3; display: flex; gap: var(--sp-3); align-items: flex-start; }
  .number { flex: none; width: 30px; height: 30px; display: grid; place-items: center; border-radius: 50%; background: var(--plan-weak); color: var(--plan-ink); font: 600 16px var(--mono); }
  .number.done { background: var(--plan-stand); }
  .dim { color: var(--text-dim); font-size: 14px; }
  .pictures { display: flex; justify-content: center; height: 150px; }
  .pictures.two { gap: var(--sp-2); height: 130px; }
  figure { margin: 0; min-width: 0; min-height: 0; display: flex; flex-direction: column; align-items: center; gap: 2px; }
  figure :global(canvas) { min-height: 0; }
  figcaption { font-size: 13px; color: var(--text-dim); }
  .next { flex: none; min-height: 56px; border-radius: 28px; border: 0; background: var(--button); color: var(--on-button); font-weight: 600; font-size: 18px; }
</style>
