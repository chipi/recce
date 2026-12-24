<script lang="ts">
  // Settings, "Catalogs and storage" (ADR-0004): the catalogs on the Studio and where it keeps things.
  import { onMount } from 'svelte';
  import { api, ApiError, type Catalog, type Disk, type StorageView } from './api.ts';
  import { defaultPath, diskText, formatBytes, partShares, reason, stillMeasuring, usedShare } from './catalogs.ts';
  import { catalogs, loadCatalogs, openCatalog } from './catalogs.svelte.ts';
  import Icon from './Icon.svelte';
  import Banner from './ui/Banner.svelte';
  import Archive from 'phosphor-svelte/lib/ArchiveIcon';
  import FolderDashed from 'phosphor-svelte/lib/FolderDashedIcon';
  import FolderOpen from 'phosphor-svelte/lib/FolderOpenIcon';
  import House from 'phosphor-svelte/lib/HouseIcon';
  import Images from 'phosphor-svelte/lib/ImagesIcon';
  import HardDrive from 'phosphor-svelte/lib/HardDriveIcon';
  import Pencil from 'phosphor-svelte/lib/PencilSimpleIcon';
  import MinusCircle from 'phosphor-svelte/lib/MinusCircleIcon';
  import Trash from 'phosphor-svelte/lib/TrashIcon';
  import Plus from 'phosphor-svelte/lib/PlusIcon';

  let storage = $state<StorageView | null>(null);
  let storageError = $state('');
  let round = $state(0);
  let name = $state('');
  let path = $state('');
  let createError = $state('');
  let creating = $state(false);
  let dialog = $state<{ kind: 'rename' | 'remove' | 'delete'; c: Catalog; value: string; error: string; busy: boolean } | null>(null);

  const list = $derived(catalogs.view?.catalogs ?? []);
  // Figures of the catalog that was open before are not shown under the new one.
  const current = $derived(storage && storage.catalog.id === catalogs.view?.open ? storage : null);
  const parts = $derived(partShares(current?.catalog.parts ?? null));

  async function loadStorage() {
    try {
      storage = await api.storage();
      storageError = '';
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) storage = null;
      else storageError = reason(e);
    }
  }
  async function refresh() {
    await Promise.all([loadCatalogs(), loadStorage()]);
    round += 1;
  }
  onMount(() => void loadCatalogs());
  $effect(() => {
    void catalogs.generation;
    void loadStorage();
  });
  $effect(() => {
    void round;
    if (!stillMeasuring(catalogs.view, current)) return;
    const t = setTimeout(refresh, 3000);
    return () => clearTimeout(t);
  });

  async function create(e: Event) {
    e.preventDefault();
    creating = true;
    createError = '';
    try {
      await api.createCatalog(name.trim(), path.trim() || undefined);
      name = '';
      path = '';
      await refresh();
    } catch (err) {
      createError = reason(err);
    } finally {
      creating = false;
    }
  }
  function ask(kind: 'rename' | 'remove' | 'delete', c: Catalog) {
    dialog = { kind, c, value: kind === 'rename' ? c.name : '', error: '', busy: false };
  }
  async function submit(e: Event) {
    e.preventDefault();
    const d = dialog;
    if (!d) return;
    d.busy = true;
    d.error = '';
    try {
      if (d.kind === 'rename') await api.renameCatalog(d.c.id, d.value.trim());
      else await api.removeCatalog(d.c.id, d.kind === 'delete' ? d.value : undefined);
      dialog = null;
      await refresh();
    } catch (err) {
      d.error = reason(err);
      d.busy = false;
    }
  }
  const blocked = $derived(
    !dialog || dialog.busy || (dialog.kind === 'rename' && !dialog.value.trim()) || (dialog.kind === 'delete' && dialog.value !== dialog.c.name)
  );
</script>

{#snippet disk(d: Disk)}
  <span class="disk">
    <span class={['meter', usedShare(d) > 0.9 && 'low']} aria-hidden="true"><i style:width="{usedShare(d) * 100}%"></i></span>
    <span>{diskText(d)}</span>
  </span>
{/snippet}

{#snippet size(bytes: number | null)}
  {#if bytes === null}<span class="faint">measuring…</span>{:else}<span class="mono">{formatBytes(bytes)}</span>{/if}
{/snippet}

<section id="catalogs" aria-labelledby="catalogs-title">
  <h2 id="catalogs-title">Catalogs and storage</h2>

  <ul class="list">
    {#each list as c (c.id)}
      <li class={['card', !c.exists && 'missing', c.open && 'open']} aria-label={c.name}>
        <span class="glyph"><Icon of={c.exists ? Archive : FolderDashed} size={24} on={c.open} /></span>
        <div class="body">
          <div class="head"><h3>{c.name}</h3>{#if c.open}<span class="chip small ok">open</span>{/if}</div>
          <p class="mono path">{c.path}</p>
          {#if c.exists}
            <p class="facts">
              <span><Icon of={Images} />{#if c.projects === null}<span class="faint">measuring…</span>{:else}{c.projects} {c.projects === 1 ? 'project' : 'projects'}{/if}</span>
              <span><Icon of={HardDrive} />{@render size(c.bytes)}</span>
              {#if c.disk}{@render disk(c.disk)}{/if}
            </p>
          {:else}
            <p class="gone">Its folder is not there: connect the disk or remove it from the list.</p>
          {/if}
          <div class="acts">
            {#if !c.open && c.exists}<button class="btn primary" disabled={catalogs.switching} onclick={() => openCatalog(c.id)}><Icon of={FolderOpen} />Open</button>{/if}
            <button class="btn" onclick={() => ask('rename', c)}><Icon of={Pencil} />Rename</button>
            {#if !c.open}
              <button class="btn" onclick={() => ask('remove', c)}><Icon of={MinusCircle} />Remove from the list</button>
              {#if c.exists}<button class="btn danger" onclick={() => ask('delete', c)}><Icon of={Trash} />Delete its files…</button>{/if}
            {/if}
          </div>
        </div>
      </li>
    {/each}
  </ul>

  <form class="box new" onsubmit={create}>
    <h3>New catalog</h3>
    <label class="field">Name<input class="input" required bind:value={name} /></label>
    <label class="field folder">Folder (optional)<input class="input mono" placeholder={defaultPath(catalogs.view, name)} bind:value={path} /></label>
    <button class="btn primary" type="submit" disabled={creating || !name.trim()}><Icon of={Plus} />Create</button>
    {#if createError}<div class="wide"><Banner>The catalog was not created: {createError}</Banner></div>{/if}
  </form>

  {#if storageError}
    <Banner>
      The storage figures did not load: {storageError}
      {#snippet action()}<button class="btn" onclick={refresh}>Try again</button>{/snippet}
    </Banner>
  {/if}
  {#if current}
    <div class="box">
      <h3>Storage</h3>
      {#snippet location(icon: typeof Archive, label: string, at: { path: string; bytes: number | null; disk: Disk | null })}
        <span class="glyph"><Icon of={icon} size={20} /></span>
        <div class="body">
          <p class="head"><b>{label}</b>{@render size(at.bytes)}</p>
          <p class="mono path">{at.path}</p>
          {#if at.disk}<p class="facts">{@render disk(at.disk)}</p>{/if}
        </div>
      {/snippet}
      <div class="location">{@render location(Archive, `Catalog “${current.catalog.name}”`, current.catalog)}</div>
      <div class="parts">
        <div class="stack" aria-hidden="true">
          {#each parts as p (p.id)}{#if p.share > 0}<i class={p.id} style:flex-grow={p.share}></i>{/if}{/each}
        </div>
        <ul aria-label="What the catalog holds">
          {#each parts as p (p.id)}<li><i class={p.id} aria-hidden="true"></i>{p.label} {@render size(p.bytes)}</li>{/each}
        </ul>
      </div>
      <div class="location">{@render location(House, 'Studio home', current.home)}</div>
      <p class="note">A catalog's databases must stay on a local disk.</p>
    </div>
  {/if}
</section>

{#if dialog}
  <dialog {@attach (d: HTMLDialogElement) => d.showModal()} onclose={() => (dialog = null)} aria-labelledby="catalog-dialog">
    <form onsubmit={submit}>
      <h3 id="catalog-dialog">{dialog.kind === 'rename' ? 'Rename the catalog' : dialog.kind === 'remove' ? 'Remove from the list' : 'Delete its files'}</h3>
      {#if dialog.kind === 'rename'}
        <label class="field">New name<input class="input" required bind:value={dialog.value} /></label>
      {:else if dialog.kind === 'remove'}
        <p>Remove <b>{dialog.c.name}</b> from the list? Its folder and everything in it stays where it is.</p>
      {:else}
        <p>Delete the folder of <b>{dialog.c.name}</b> with every project in it? This cannot be undone.</p>
        <p class="mono path">{dialog.c.path}</p>
        <label class="field">Type “{dialog.c.name}” to confirm<input class="input" required autocomplete="off" bind:value={dialog.value} /></label>
      {/if}
      {#if dialog.error}<p class="err" role="alert">{dialog.error}</p>{/if}
      <div class="acts end">
        <button class="btn" type="button" onclick={() => (dialog = null)}>Cancel</button>
        <button class={['btn', dialog.kind === 'delete' ? 'danger' : 'primary']} type="submit" disabled={blocked}>
          {dialog.kind === 'rename' ? 'Rename' : dialog.kind === 'remove' ? 'Remove' : 'Delete the files'}
        </button>
      </div>
    </form>
  </dialog>
{/if}

<style>
  section { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); scroll-margin-top: var(--sp-4); }
  h2 { font-size: var(--fs-xl); }
  h3 { font-size: var(--fs-lg); overflow-wrap: anywhere; }
  .btn, .input { height: 36px; }
  .btn.danger { color: var(--error-ink); }
  ul { list-style: none; margin: 0; padding: 0; }
  .list { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); }
  .card, .box { padding: var(--sp-4); background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); min-width: 0; }
  .card, .location { display: flex; gap: var(--sp-3); align-items: flex-start; }
  .card.open { border-color: var(--accent); }
  .card.missing { border-style: dashed; background: transparent; }
  .card.missing h3, .card.missing .glyph { color: var(--text-dim); }
  .glyph { display: inline-flex; flex: none; color: var(--accent-ink); }
  .body { flex: 1; display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-2); min-width: 0; }
  .head { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); }
  .path { color: var(--text-dim); overflow-wrap: anywhere; }
  .facts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-5); }
  .facts > span, .disk { display: inline-flex; align-items: center; gap: var(--sp-2); }
  .meter { width: 120px; height: 8px; flex: none; border-radius: var(--r-pill); background: var(--bg-field); border: 1px solid var(--border-strong); overflow: hidden; }
  .meter i { display: block; height: 100%; background: var(--accent-ink); }
  .meter.low i { background: var(--warn-ink); }
  .gone { color: var(--warn-ink); }
  .acts { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
  .acts.end { justify-content: flex-end; }
  .new { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 2fr) auto; gap: var(--sp-2); align-items: end; }
  .new h3, .wide { grid-column: 1 / -1; }
  .box:not(.new) { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-4); }
  .parts { display: grid; gap: var(--sp-2); }
  .stack { display: flex; gap: 2px; height: 14px; border-radius: var(--r-1); background: var(--bg-field); overflow: hidden; }
  .stack i { flex-basis: 0; min-width: 2px; }
  .parts ul { display: flex; flex-wrap: wrap; gap: var(--sp-2) var(--sp-5); }
  .parts li { display: inline-flex; align-items: center; gap: var(--sp-2); }
  .parts li i { width: 10px; height: 10px; border-radius: 2px; }
  .originals { background: var(--run-1); }
  .results { background: var(--run-2); }
  .caches { background: var(--run-3); }
  .catalog { background: var(--run-4); }
  dialog { width: min(440px, calc(100vw - 32px)); padding: var(--sp-4); background: var(--bg-panel); color: var(--text); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop); }
  dialog::backdrop { background: var(--scrim); }
  dialog form { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); }
  dialog p { overflow-wrap: anywhere; }
  @media (max-width: 600px) { .new { grid-template-columns: minmax(0, 1fr); } }
</style>
