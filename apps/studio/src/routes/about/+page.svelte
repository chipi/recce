<script lang="ts">
  // What this Studio is: the version a bug report needs, the terms, and where to read more.
  import { onMount } from 'svelte';
  import { api, type About } from '#lib/api.ts';
  import { detailsText, GUIDE, SOURCE, versionRows } from '#lib/about.ts';
  import CopyButton from '#lib/CopyButton.svelte';
  import Page from '#lib/ui/Page.svelte';
  import Panel from '#lib/ui/Panel.svelte';

  let about = $state<About | null>(null);
  let error = $state('');

  onMount(() => {
    const ctrl = new AbortController();
    api
      .about(ctrl.signal)
      .then((a) => (about = a))
      .catch((e) => (error = (e as Error).message));
    return () => ctrl.abort();
  });
</script>

<Page title="About Recce Studio" lede="3D models from photographs, saying what they know and what they do not.">
  <div class="stack">
  <Panel title="Version">
    {#if about}
      <div class="body" data-copyscope>
        <dl class="kv" data-copy>
          {#each versionRows(about) as [label, value] (label)}<dt>{label}</dt><dd>{value}</dd>{/each}
        </dl>
        <div class="acts"><CopyButton text={detailsText(about)} words="Copy details" /></div>
      </div>
    {:else if error}
      <p class="note err" role="alert">{error}</p>
    {:else}
      <p class="note">Checking…</p>
    {/if}
  </Panel>

  <Panel title="Licence">
    <div class="body">
      <p>Recce is free to use for anything. What you make with it, the models and the measurements, is yours.</p>
      <p>The packaged app is passed on under GPL-3.0-or-later; the source is MIT.</p>
      <p><a href="/about/licences">Licences</a> lists what Recce carries and what each licence asks.</p>
    </div>
  </Panel>

  <Panel title="Help">
    <div class="body">
      <p><a href={GUIDE} target="_blank" rel="noreferrer">User guide</a></p>
      <p><a href={SOURCE} target="_blank" rel="noreferrer">Source and releases</a></p>
    </div>
  </Panel>
  </div>
</Page>

<style>
  .stack { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-4); }
  .stack :global(.sec) { min-width: 0; background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); display: grid; gap: var(--sp-3); }
  .stack :global(.sec > h2) { margin: 0; }
  .body { display: grid; gap: var(--sp-3); min-width: 0; }
  p { margin: 0; }
  .acts { display: flex; align-items: center; gap: var(--sp-2); flex-wrap: wrap; }
  .err { color: var(--error-ink); }
</style>
