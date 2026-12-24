<script lang="ts">
  // The open catalog in the top bar. The name is drawn whole and a native menu lies over it: the
  // closed control then never cuts a label, and the list never clips inside the bar.
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { catalogs, openCatalog, openName } from './catalogs.svelte.ts';
  import Icon from './Icon.svelte';
  import Archive from 'phosphor-svelte/lib/ArchiveIcon';
  import CaretDown from 'phosphor-svelte/lib/CaretDownIcon';

  const MANAGE = ':manage';

  async function choose(e: Event & { currentTarget: HTMLSelectElement }) {
    const select = e.currentTarget;
    const id = select.value;
    select.value = catalogs.view?.open ?? '';
    if (id === MANAGE) return goto('/settings#catalogs');
    // Leave the page first: its guard for unsaved work may keep the person there, and then
    // the catalog under it must not change.
    await goto('/');
    if (page.url.pathname === '/') await openCatalog(id);
  }
</script>

{#if catalogs.view}
  <span class="catalog" title="Catalog: {openName()}">
    <Icon of={Archive} />
    <span class="name">{openName()}</span>
    <span class="caret"><Icon of={CaretDown} size={12} /></span>
    <select aria-label="Catalog" value={catalogs.view.open} disabled={catalogs.switching} onchange={choose}>
      <optgroup label="Catalogs">
        {#each catalogs.view.catalogs as c (c.id)}
          <option value={c.id} disabled={!c.exists && !c.open}>{c.name}{c.open ? ' · open' : c.exists ? '' : ' · not found'}</option>
        {/each}
      </optgroup>
      <option value={MANAGE}>Manage catalogs…</option>
    </select>
  </span>
{/if}

<style>
  .catalog {
    position: relative; display: inline-flex; align-items: center; gap: var(--sp-1); flex: none; min-height: 28px; padding: 0 var(--sp-2);
    border: 1px solid var(--border); border-radius: var(--r-2); background: var(--bg-field); color: var(--text);
  }
  .catalog:hover { background: var(--bg-hover); }
  .catalog:focus-within { outline: 2px solid var(--accent-ink); outline-offset: -2px; }
  .name { max-width: 20ch; white-space: normal; overflow-wrap: anywhere; line-height: 1.15; font-size: var(--fs-sm); font-weight: 500; }
  .caret { display: inline-flex; color: var(--text-faint); }
  select { position: absolute; inset: 0; width: 100%; opacity: 0; cursor: pointer; appearance: none; }
  option, optgroup { background: var(--bg-raised); color: var(--text); }
  @media (max-width: 960px) {
    .catalog { padding: 0 var(--sp-1); min-width: 28px; justify-content: center; }
    .name { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
    .caret { display: none; }
  }
</style>
