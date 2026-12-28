<script lang="ts">
  // What to change in the next capture, for the whole run (recon.advice); the gap list below says
  // where. Refreshed when the gaps or the held photographs change. Without a preview, the full
  // pass's findings that are shown by default stand here instead: never both.
  import { api, type Advice, type CaptureKind } from '../api.ts';
  import { adviceNote } from '../results.ts';
  import { withPass } from '../passes.ts';
  import { evidenceLine, topFindings, watchFindings, type Findings } from '../findings.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import Panel from '../ui/Panel.svelte';

  let { store }: { store: ProjectStore } = $props();
  const kinds: { id: CaptureKind; label: string }[] = [
    { id: 'phone', label: 'Phone' },
    { id: 'drone', label: 'Drone' },
    { id: 'diver', label: 'Diver' },
    { id: 'camera', label: 'Camera' },
  ];
  let chosen = $state<CaptureKind | undefined>(undefined);
  let advice = $state<Advice | null>(null);
  let failed = $state('');
  const from = $derived(adviceNote(store.results, store.pass));

  let findings = $state.raw<Findings | null>(null);
  let findingsFailed = $state('');
  const ready = $derived(findings?.state === 'ready' ? findings : null);
  const top = $derived(ready ? topFindings(ready) : []);
  const passId = $derived(store.datasheet?.reconstruction);

  $effect(() => {
    if (!store.noPreview) return;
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
    if (store.noPreview) return;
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

<Panel title="Next capture" meta={store.noPreview ? (ready?.measured.length ? `${ready.measured.length} found` : '') : advice?.items.length ? `${advice.items.length} to change` : ''}>
  {#if store.noPreview}
    <p class="note">From the full pass: this project has no live preview.</p>
    {#if store.results.pass === 'stale'}<p class="note">{store.results.note}</p>{/if}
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
  .note { color: var(--text-dim); }
  .more { margin-top: var(--sp-3); }
</style>
