<script lang="ts">
  // The project's passes, newest first: each opens read-only, and two can be compared by their
  // figures.
  import { differences, outcomeWords, passDate, placedWords, productsWords, settingName, tick, withPass, workflowWords, type PassRow } from '../passes.ts';
  import { formatBytes } from '../library.ts';
  import type { ProjectInfo } from '../projectContext.svelte.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import Panel from '../ui/Panel.svelte';
  import Dialog from '../ui/Dialog.svelte';

  let { info, store }: { info: ProjectInfo; store: ProjectStore } = $props();
  const rows = $derived(info.passes ?? []);
  let ticked = $state<string[]>([]);
  let comparing = $state(false);
  // The older of the two stands first.
  const pair = $derived(rows.filter((r) => ticked.includes(r.id)).reverse());
  const differs = $derived(pair.length === 2 ? differences(pair[0], pair[1]) : []);
  const base = $derived(`/projects/${info.id}`);
  const settings = (r: PassRow) => Object.entries(r.settings ?? {}).map(([k, v]) => `${settingName(k).toLowerCase()} ${v}`);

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

{#if info.passesError}
  <Panel title="Passes"><p class="note">The passes did not load: {info.passesError}</p></Panel>
{:else if rows.length}
  <Panel title="Passes" meta={String(rows.length)}>
    <ul>
      {#each rows as r (r.id)}
        <li>
          <input type="checkbox" checked={ticked.includes(r.id)} onchange={() => (ticked = tick(ticked, r.id))} aria-label="Compare the pass of {passDate(r.made_at)}" />
          <div>
            <p class="head">
              <a href={withPass(base, r.shown ? null : r.id)} aria-current={(info.pass ? info.pass === r.id : r.shown) ? 'page' : undefined}>{passDate(r.made_at)}</a>
              {#if r.shown}<span class="chip small ok">Newest</span>{/if}
              {#if info.pass === r.id}<span class="chip small">Open</span>{/if}
            </p>
            <p>{[placedWords(r), r.outcome?.state === 'partial' ? outcomeWords(r.outcome) : ''].filter(Boolean).join(' · ')}</p>
            <p>{productsWords(r.products)}</p>
            <p class="faint">{[workflowWords(r.workflow), ...settings(r), formatBytes(r.bytes)].join(' · ')}</p>
          </div>
        </li>
      {/each}
    </ul>
    {#if rows.length > 1}
      <button class="btn small" disabled={pair.length !== 2} onclick={() => (comparing = true)} title={pair.length === 2 ? undefined : 'Tick two passes'}>Compare two passes</button>
    {/if}
  </Panel>
{/if}

{#if comparing && pair.length === 2}
  <Dialog title="What differs" onclose={() => (comparing = false)}>
    {#if differs.length}
      <table>
        <thead><tr><td></td>{#each pair as r (r.id)}<th scope="col">{passDate(r.made_at)}</th>{/each}</tr></thead>
        <tbody>
          {#each differs as d (d.label)}<tr><th scope="row">{d.label}</th><td>{d.a}</td><td>{d.b}</td></tr>{/each}
        </tbody>
      </table>
    {:else}
      <p>Nothing the list records differs.</p>
    {/if}
    <p class="note">Only recorded figures are compared, not the models.</p>
    <div class="acts"><button class="btn" onclick={() => (comparing = false)}>Close</button></div>
  </Dialog>
{/if}

<style>
  ul { list-style: none; margin: 0 0 var(--sp-3); padding: 0; display: grid; gap: var(--sp-3); }
  li { display: flex; gap: var(--sp-2); align-items: flex-start; min-width: 0; }
  li > div { min-width: 0; overflow-wrap: anywhere; font-size: var(--fs-sm); }
  li p { margin: 0; }
  .head { display: flex; flex-wrap: wrap; gap: var(--sp-2); align-items: center; font-size: var(--fs-md); }
  input { margin-top: 3px; }
  table { width: 100%; table-layout: fixed; border-collapse: collapse; font-size: var(--fs-sm); }
  th, td { text-align: left; vertical-align: top; padding: var(--sp-1) var(--sp-2) var(--sp-1) 0; border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
  th { font-weight: 500; color: var(--text-dim); }
</style>
