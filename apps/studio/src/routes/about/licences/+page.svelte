<script lang="ts">
  // Every part the Studio carries and on what terms (ADR-0047).
  import { onMount } from 'svelte';
  import { api, type Licences } from '#lib/api.ts';
  import { byKind, countWords, filterParts } from '#lib/about.ts';
  import { LICENCES } from '#lib/licences.ts';
  import Page from '#lib/ui/Page.svelte';
  import Panel from '#lib/ui/Panel.svelte';

  let said = $state<Licences | null>(null);
  let error = $state('');
  let query = $state('');
  const shown = $derived(said ? filterParts(said.components, query) : []);
  const groups = $derived(said ? byKind(said.families, shown) : []);

  onMount(() => {
    const ctrl = new AbortController();
    api
      .licences(ctrl.signal)
      .then((l) => (said = l))
      .catch((e) => (error = (e as Error).message));
    return () => ctrl.abort();
  });
</script>

<Page title="Licences" lede="What Recce Studio carries, and on what terms." wide>
  {#snippet context()}<a class="note" href="/about">About Recce Studio</a>{/snippet}
  <div class="stack">
  {#if error}<p class="note err" role="alert">{error}</p>{:else if !said}<p class="note">Reading the list…</p>{/if}
  {#if said}
    <div class="terms">
      {#if said.package}
        <p>This package is distributed under the GNU General Public License, version 3 or any later version ({said.package}). You may use it for any purpose, change it and pass it on, under the same licence and with its source. It comes with no warranty.</p>
        <p>Recce's own source is {said.source} and stays so.</p>
      {:else if said.from !== 'environment'}
        <p>This installation carries no part under the GPL. Recce's own source is {said.source}, and each part keeps its own terms.</p>
      {:else}
        <p>This Studio runs from source, which is {said.source}. Each part it runs with keeps its own terms. The desktop app is passed on under GPL-3.0-or-later.</p>
      {/if}
      <p>What you make with it, the models and the measurements, is yours.</p>
      <p class="note">{said.from === 'package' ? 'The list comes from this package.' : said.from === 'installation' ? 'The list comes from this installation.' : 'The list comes from this installation, run from source.'}</p>
    </div>

    <Panel title="What each kind of licence asks">
      <div class="scroll">
        <table class="asks" aria-label="What each kind of licence asks">
          <thead><tr><th scope="col">Kind</th><th scope="col">Licences</th><th scope="col" class="r">Parts</th><th scope="col">What it asks</th></tr></thead>
          <tbody>
            {#each said.families as f (f.name)}
              <tr><th scope="row">{f.name}</th><td>{f.licences}</td><td class="r">{f.parts}</td><td class="long">{f.asks}</td></tr>
            {/each}
          </tbody>
        </table>
      </div>
    </Panel>

    <Panel title="Parts">
      <div class="filters">
        <input class="input" type="search" placeholder="Search name or licence" aria-label="Search by name or licence" bind:value={query} />
        <span class="count" role="status">{countWords(shown.length, said.components.length)}</span>
      </div>
      {#each groups as g (g.family.name)}
        <h3>{g.family.name} <span class="count">{g.parts.length}</span></h3>
        <div class="scroll">
          <table class="parts" aria-label={`Parts: ${g.family.name}`}>
            <thead><tr><th scope="col">Name</th><th scope="col">Version</th><th scope="col">What</th><th scope="col">Licence</th><th scope="col">Carried by</th></tr></thead>
            <tbody>
              {#each g.parts as p, i (i)}
                <tr><th scope="row">{p.name}</th><td>{p.version}</td><td>{p.kind}</td><td>{p.licence || 'not determined'}</td><td>{p.in.join(', ')}</td></tr>
              {/each}
            </tbody>
          </table>
        </div>
      {:else}
        <p class="note">No part matches.</p>
      {/each}
    </Panel>
  {/if}

  <Panel title="The web pages' own parts">
    <ul class="web">
      {#each LICENCES as l (l.from)}<li><span>{l.name}</span><a href={l.href} target="_blank">{l.licence}</a></li>{/each}
    </ul>
  </Panel>
  </div>
</Page>

<style>
  .stack { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-6); }
  .stack :global(.sec) { min-width: 0; background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); }
  .stack :global(.sec > h2) { margin: 0; }
  .terms { display: grid; gap: var(--sp-3); max-width: 75ch; min-width: 0; }
  p { margin: 0; }
  h3 { font-size: var(--fs-md); }
  .filters { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); }
  .filters .input { height: 36px; width: 18rem; max-width: 100%; }
  .count { color: var(--text-dim); font-size: var(--fs-sm); font-weight: 400; }
  .scroll { overflow-x: auto; min-width: 0; border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-panel); }
  table { width: 100%; border-collapse: collapse; font-size: var(--fs-sm); }
  th, td { text-align: left; vertical-align: top; padding: var(--sp-2) var(--sp-3); border-bottom: 1px solid var(--border); overflow-wrap: break-word; }
  tbody tr:last-child > * { border-bottom: 0; }
  thead th { font-size: var(--fs-xs); letter-spacing: .08em; text-transform: uppercase; color: var(--text-faint); font-weight: 600; white-space: nowrap; }
  tbody th { font-weight: 500; }
  .r { text-align: right; }
  .asks { min-width: 36rem; }
  .long { min-width: 18rem; }
  /* The same widths in every kind, so that the columns line up down the page. */
  .parts { min-width: 40rem; table-layout: fixed; }
  .parts th:nth-child(1) { width: 24%; }
  .parts th:nth-child(2) { width: 12%; }
  .parts th:nth-child(3) { width: 15%; }
  .parts th:nth-child(4) { width: 29%; }
  .parts th, .parts td { overflow-wrap: anywhere; }
  .parts thead th { white-space: normal; }
  .web { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); }
  .web li { display: flex; justify-content: space-between; gap: var(--sp-3); }
  .err { color: var(--error-ink); }
</style>
