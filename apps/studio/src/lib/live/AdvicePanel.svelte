<script lang="ts">
  // What to photograph next, one list at a time. With a finished full pass it is what the phone
  // shows too, "Before the next pass". While the preview advises (results.previewAdvises) it is the
  // preview's advice (recon.advice), refreshed when the gaps or the held photographs change. A pass
  // without the block, an earlier one among them, is explained by its findings.
  import { api, type Advice, type CaptureKind } from '../api.ts';
  import { adviceNote } from '../results.ts';
  import { withPass } from '../passes.ts';
  import { shownThings, watchNextPass, type NextPassAnswer, type NextThing } from '../nextPass.ts';
  import { canShow } from '../plan.ts';
  import type { PlanState } from '../plan.svelte.ts';
  import { untrack } from 'svelte';
  import { evidenceLine, topFindings, watchFindings, type Findings } from '../findings.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import Panel from '../ui/Panel.svelte';

  let { store, shared, onshow }: { store: ProjectStore; shared: PlanState; onshow?: () => void } = $props();
  const kinds: { id: CaptureKind; label: string }[] = [
    { id: 'phone', label: 'Phone' },
    { id: 'drone', label: 'Drone' },
    { id: 'diver', label: 'Diver' },
    { id: 'camera', label: 'Camera' },
  ];
  let chosen = $state<CaptureKind | undefined>(undefined);
  let advice = $state<Advice | null>(null);
  let failed = $state('');
  const from = $derived(adviceNote(store.pass));

  let findings = $state.raw<Findings | null>(null);
  let findingsFailed = $state('');
  const ready = $derived(findings?.state === 'ready' ? findings : null);
  const top = $derived(ready ? topFindings(ready) : []);
  const passId = $derived(store.datasheet?.reconstruction);

  let next = $state.raw<NextPassAnswer | null>(null);
  const all = $derived(shared.all);
  let nextFailed = $state(false);
  const plan = $derived(!store.previewAdvises && next && next.state !== 'none' ? next : null);
  const explained = $derived(!store.previewAdvises && !plan && (store.named !== null || nextFailed || next?.state === 'none'));
  // The view draws what the panel reads.
  $effect(() => {
    const block = plan?.state === 'ready' ? plan : null;
    untrack(() => (shared.block = block));
  });
  function show(thing: NextThing) {
    shared.choose(thing.id);
    onshow?.();
  }

  $effect(() => {
    // A new pass, a size given by hand or more photographs change what it says.
    void passId;
    void store.scaleState;
    void store.camList.length;
    nextFailed = false;
    if (store.named !== null || store.datasheet?.kind !== 'full') {
      next = null;
      return;
    }
    const ctrl = new AbortController();
    watchNextPass(() => api.nextPass(store.id, ctrl.signal), (a) => (next = a), ctrl.signal).catch(() => {
      if (ctrl.signal.aborted) return;
      next = null;
      nextFailed = true;
    });
    return () => ctrl.abort();
  });

  $effect(() => {
    if (!explained) return;
    // A new pass has its own findings; a size given by hand takes back those about the size.
    void passId;
    void store.scaleState;
    const ctrl = new AbortController();
    findings = null;
    findingsFailed = '';
    watchFindings(() => api.findings(store.id, ctrl.signal, store.named), (f) => (findings = f), ctrl.signal).catch((e: Error) => {
      if (!ctrl.signal.aborted) findingsFailed = e.message;
    });
    return () => ctrl.abort();
  });

  const version = $derived(`${store.openGaps.length}:${store.s.held.length}:${store.camList.length}`);
  $effect(() => {
    // Without a preview the advice has nothing to work from.
    if (!store.previewAdvises) return;
    void version;
    const ctrl = new AbortController();
    api
      .advice(store.id, chosen, ctrl.signal)
      .then((a) => {
        advice = a;
        failed = '';
      })
      .catch((e: Error) => {
        if (e.name !== 'AbortError') failed = e.message;
      });
    return () => ctrl.abort();
  });
</script>

<Panel title="Next capture" meta={plan ? (plan.state === 'ready' && plan.things.length ? `${plan.things.length} to do` : '') : !store.previewAdvises ? (explained && ready?.measured.length ? `${ready.measured.length} found` : '') : advice?.items.length ? `${advice.items.length} to change` : ''}>
  {#if plan?.state === 'computing'}
    <p class="note" role="status">Reading the full pass and its photographs. A large set takes a few minutes.</p>
  {:else if plan}
    <p class="note">{plan.title}</p>
    {#if plan.change}<p class="summary">{plan.change}</p>{/if}
    {#if plan.added}<p class="note">{plan.added}</p>{/if}
    {#if plan.headline}<p class="summary">{plan.headline}</p>{/if}
    <ol class="items">
      {#each shownThings(plan, all) as thing (thing.id)}
        <li class="card">
          {#snippet words()}
            <span class="number">{thing.number}</span>
            <span class="text">
              <b>{thing.do}</b>
              <span class="do">{thing.why}</span>
              <span class="why">{thing.where}{thing.state === 'open' ? ' Still to do since the pass before.' : ''}</span>
            </span>
          {/snippet}
          {#if canShow(thing)}
            <button
              class={['task', shared.lifted === thing.id && 'lifted']}
              aria-current={shared.chosen?.id === thing.id ? 'true' : undefined}
              onclick={() => show(thing)}
              onpointerenter={() => (shared.lifted = thing.id)}
              onpointerleave={() => (shared.lifted = null)}
              onfocus={() => (shared.lifted = thing.id)}
              onblur={() => (shared.lifted = null)}
            >{@render words()}</button>
          {:else}
            <div class="task">{@render words()}</div>
          {/if}
        </li>
      {/each}
    </ol>
    {#if plan.things.length > plan.top}
      <button class="chip more" onclick={() => (shared.all = !all)}>{all ? 'Show fewer' : `Show all (${plan.things.length})`}</button>
    {/if}
    {#if plan.fixed?.length}
      <ul class="fixed" aria-label="Fixed since the pass before">
        {#each plan.fixed as f (f.id)}<li><span class="number done">{f.number}</span><span>Fixed: {f.do}</span></li>{/each}
      </ul>
    {/if}
    {#if plan.note}<p class="note more">{plan.note}</p>{/if}
    <p class="note more">{plan.cannot_tell.join(' ')}</p>
  {:else if !store.previewAdvises && !explained}
    <p class="note" role="status">Reading the full pass and its photographs. A large set takes a few minutes.</p>
  {:else if explained}
    {#if store.named !== null}
      <p class="note">This is an earlier pass. <a href={`/projects/${store.id}`}>Before the next pass is said for the newest one.</a></p>
    {:else if nextFailed}
      <p class="note">Before the next pass did not load.</p>
    {/if}
    <p class="note">What the pass found{store.noPreview ? '. This project has no live preview.' : ''}</p>
    {#if store.noPreview && store.results.pass === 'stale'}<p class="note">{store.results.note}</p>{/if}
    {#if findingsFailed}
      <p class="note">The findings did not load: {findingsFailed}</p>
    {:else if !ready}
      <p class="note" role="status">Reading the full pass and its photographs. A large set takes a few minutes.</p>
    {:else}
      {#if top.length}
        <ol class="items">
          {#each top as f (f.id)}
            <li class={[(f.severity === 'blocks' || f.severity === 'weakens') && 'p1']}>
              <b>{f.title}</b>
              {#if f.instruction}<p class="do">{f.instruction}</p>{/if}
              {#if f.evidence.length}<p class="why">{evidenceLine(f.evidence[0])}</p>{/if}
            </li>
          {/each}
        </ol>
      {:else}
        <p class="summary">The report lists what was found.</p>
      {/if}
      {#if ready.rerun}<p class="note more">{ready.rerun}</p>{/if}
      <p class="note more"><a href={withPass(`/projects/${store.id}/report`, store.named)}>All findings in the quality report</a></p>
    {/if}
  {:else}
  {#if from}<p class="note">{from}</p>{/if}
  {#if store.results.pass === 'stale'}
    <p class="note">Photographs are newer than the full pass. <a href={`/projects/${store.id}/report`}>What it asked for is in the quality report.</a></p>
  {:else if from}
    <p class="note">For Before the next pass, set Numbers from to Full pass.</p>
  {/if}
  <div class="kinds" role="radiogroup" aria-label="Capture kind">
    {#each kinds as k (k.id)}
      <button class="chip" role="radio" aria-checked={(chosen ?? advice?.kind) === k.id} onclick={() => (chosen = k.id)}>{k.label}</button>
    {/each}
  </div>
  {#if failed}
    <p class="note">The advice did not load: {failed}</p>
  {:else if advice}
    <p class="summary">{advice.summary}</p>
    <ol class="items">
      {#each advice.items as item (item.id)}
        <li class={`p${item.priority}`}>
          <b>{item.title}</b>
          <p class="do">{item.do}</p>
          <p class="why">{item.why}</p>
        </li>
      {/each}
    </ol>
  {/if}
  {/if}
</Panel>

<style>
  .kinds { display: flex; flex-wrap: wrap; gap: var(--sp-1); margin-bottom: var(--sp-3); }
  .chip { font: inherit; font-size: 12px; padding: 2px 10px; border-radius: 999px; border: 1px solid var(--border); background: transparent; color: var(--text-dim); cursor: pointer; }
  .chip[aria-checked='true'] { color: var(--text); border-color: var(--accent); }
  .summary { margin-bottom: var(--sp-2); color: var(--text-dim); }
  .items { list-style: none; padding: 0; margin: 0; display: grid; gap: var(--sp-3); }
  .items li { padding-left: var(--sp-3); border-left: 3px solid var(--border); min-width: 0; }
  .items li.p1 { border-color: var(--accent); }
  .do { margin: 2px 0; }
  .why { color: var(--text-dim); font-size: 12px; }
  .items li.card { padding: 0; border: 0; }
  .task { display: flex; gap: var(--sp-3); width: 100%; padding: var(--sp-2) var(--sp-3); text-align: left; background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); }
  button.task { font: inherit; color: inherit; cursor: pointer; }
  button.task:hover, button.task.lifted { border-color: var(--plan-weak); }
  button.task[aria-current='true'] { border-color: var(--plan-weak); box-shadow: inset 3px 0 0 var(--plan-weak); }
  .number { flex: none; width: 22px; height: 22px; display: grid; place-items: center; border-radius: 50%; background: var(--plan-weak); color: var(--plan-ink); font: 600 12px var(--mono); }
  .number.done { background: var(--plan-stand); }
  .text { display: grid; gap: 2px; min-width: 0; }
  .text .do { margin: 0; }
  .fixed { list-style: none; margin: var(--sp-3) 0 0; padding: 0; display: grid; gap: var(--sp-2); color: var(--text-dim); }
  .fixed li { display: flex; gap: var(--sp-3); align-items: center; padding: 0 var(--sp-3); }
  .note { color: var(--text-dim); }
  .more { margin-top: var(--sp-3); }
</style>
