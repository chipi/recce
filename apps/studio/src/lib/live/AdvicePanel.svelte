<script lang="ts">
  // What to change in the next capture, for the whole run (recon.advice); the gap list below says
  // where. Refreshed when the gaps or the held photographs change.
  import { api, type Advice, type CaptureKind } from '../api.ts';
  import { adviceNote } from '../results.ts';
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

  const version = $derived(`${store.openGaps.length}:${store.s.held.length}:${store.camList.length}`);
  $effect(() => {
    // Without a preview there is nothing to advise from.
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

<Panel title="Next capture" meta={!store.noPreview && advice?.items.length ? `${advice.items.length} to change` : ''}>
  {#if store.noPreview}
    <p class="note">This project has no live preview. This panel would say what to change in the next capture, worked out from the preview. What the full pass found is in the quality report.</p>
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
</style>
