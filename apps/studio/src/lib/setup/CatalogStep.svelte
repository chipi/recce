<script lang="ts">
  // Where the projects live: the open catalog's folder and disk. Another folder is offered only
  // while the catalog is empty, so that choosing it creates a catalog there and moves nothing.
  import { api, request, type SetupView, type StorageView, type Target } from '../api.ts';
  import { setup } from '../setup.svelte.ts';
  import { reason } from '../catalogs.ts';
  import { catalogs, loadCatalogs, openCatalog } from '../catalogs.svelte.ts';
  import { roomText, whereText } from '../storage.ts';
  import FolderPicker from '../FolderPicker.svelte';
  import Icon from '../Icon.svelte';
  import Check from 'phosphor-svelte/lib/CheckIcon';
  import FolderOpen from 'phosphor-svelte/lib/FolderOpenIcon';

  let { done }: { done: () => void } = $props();

  let storage = $state<StorageView | null>(null);
  let choosing = $state(false);
  let busy = $state(false);
  let error = $state('');

  const open = $derived(catalogs.view?.catalogs.find((c) => c.id === catalogs.view?.open));
  const row = $derived(storage?.catalog.locations?.catalog);

  async function load() {
    try {
      await loadCatalogs();
      storage = await api.storage();
    } catch (e) {
      error = reason(e);
    }
  }
  $effect(() => {
    void load();
  });
  // The count of projects is made behind the answer: asked again until it is there.
  $effect(() => {
    if (!open || open.projects !== null || !open.exists) return;
    const t = setTimeout(() => void loadCatalogs(), 1000);
    return () => clearTimeout(t);
  });

  async function create(_: Target, folder: string) {
    busy = true;
    error = '';
    try {
      const had = new Set(catalogs.view?.catalogs.map((c) => c.id));
      const replaces = catalogs.view?.open;
      const name = folder.split(/[/\\]/).filter(Boolean).pop() ?? 'Catalog';
      const made = (await api.createCatalog(name.slice(0, 200), folder)).catalogs.find((c) => !had.has(c.id));
      await loadCatalogs();
      if (made) await openCatalog(made.id);
      if (made && catalogs.view?.open === made.id) {
        // An empty "Default" left behind goes off the list (the Studio decides what is empty).
        setup.view = await request<SetupView>('/setup/catalog', { method: 'POST', body: JSON.stringify({ state: 'done', replaces }) });
        await loadCatalogs();
      }
      choosing = false;
      storage = await api.storage();
    } catch (e) {
      error = reason(e);
    } finally {
      busy = false;
    }
  }
</script>

<p class="note">A catalog is a folder that holds your projects: their photographs and models.</p>
{#if storage}
  <dl>
    <dt>Folder</dt>
    <dd class="mono">{storage.catalog.path}</dd>
    {#if row}<dt>Disk</dt><dd>{whereText(row)}</dd>{/if}
    {#if storage.catalog.disk}<dt>Room</dt><dd>{roomText(storage.catalog.disk)}</dd>{/if}
  </dl>
{/if}
{#if error}<p class="note err" role="alert">{error}</p>{/if}
{#if choosing}
  <p class="note">Choose an empty folder, or name a new one.</p>
  <FolderPicker onpick={create} asks="Choose a place in the list. macOS may ask about it." />
{/if}
{#if open?.projects}<p class="note">This catalog holds projects. It is moved in <a href="/settings#catalogs">Settings</a>.</p>{/if}
<div class="acts">
  {#if choosing}
    <button type="button" class="btn" onclick={() => (choosing = false)}>Cancel</button>
  {:else if open?.projects === 0}
    <button type="button" class="btn" onclick={() => (choosing = true)}><Icon of={FolderOpen} />Choose another folder…</button>
  {/if}
  <button type="button" class="btn primary" disabled={busy || !storage} onclick={done}><Icon of={Check} />Keep it here</button>
</div>

<style>
  dl { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: var(--sp-2) var(--sp-4); margin: 0; }
  dt { color: var(--text-dim); }
  dd { margin: 0; min-width: 0; overflow-wrap: anywhere; }
</style>
