<script lang="ts">
  // A folder of the Studio's computer, picked by browsing the same places as "Add photographs",
  // with a new folder in it when wanted. No path is typed.
  import { onMount } from 'svelte';
  import { api, type BrowseAnswer, type ImportPlace, type Target } from './api.ts';
  import { crumbs, join, placeOf, type At } from './browse.ts';
  import { plain } from './errors.ts';
  import { newFolderError } from './storage.ts';
  import FolderTrail from './FolderTrail.svelte';
  import Icon from './Icon.svelte';
  import PlaceRail from './PlaceRail.svelte';
  import Banner from './ui/Banner.svelte';
  import Folder from 'phosphor-svelte/lib/FolderIcon';
  import Check from 'phosphor-svelte/lib/CheckIcon';

  /** `asks`: what stands in place of the note while the permissions are unanswered. */
  let { onpick, asks = 'Answer the question about your photographs first.' }: { onpick: (to: Target, shown: string) => void; asks?: string } = $props();

  let places = $state<ImportPlace[]>([]);
  let asked = $state(false);
  let waiting = $state(false);
  let at = $state<At | null>(null);
  let listing = $state<BrowseAnswer | null>(null);
  let error = $state('');
  let name = $state('');
  let wanted = 0;

  const here = $derived(placeOf(places, at));
  const trail = $derived.by(() => {
    if (!at) return [];
    const root = places.find((p) => p.root === at!.root && p.rel === '');
    return crumbs(root?.label ?? here?.label ?? 'Folder', at.rel);
  });
  const wrong = $derived(newFolderError(name));
  const chosen = $derived(listing?.path ? (name.trim() ? `${listing.path.replace(/[/\\]$/, '')}/${name.trim()}` : listing.path) : '');

  async function go(root: string, rel: string) {
    at = { root, rel };
    listing = null;
    error = '';
    const mine = ++wanted;
    try {
      const got = await api.importBrowse(root, rel);
      if (mine === wanted) listing = got;
    } catch (e) {
      if (mine === wanted) error = plain(e);
    }
  }

  onMount(() => {
    void (async () => {
      try {
        const got = await api.importPlaces();
        places = got.places;
        waiting = got.ask;
        const first = places.find((p) => p.kind === 'home' && !p.state) ?? places.find((p) => !p.state);
        if (!waiting && first) await go(first.root, first.rel);
      } catch (e) {
        error = plain(e);
      }
      asked = true;
    })();
  });
</script>

<div class="picker">
  <PlaceRail {places} {here} {asked} empty="No place to move to." onpick={(p) => go(p.root, p.rel)} />
  <div class="view">
    {#if error}<Banner>{error}</Banner>{/if}
    {#if at}<FolderTrail {trail} rel={at.rel} ongo={(rel) => go(at!.root, rel)} />{/if}
    {#if waiting}<p class="note" role="status">{asks}</p>{/if}
    {#if !listing}
      {#if at && !error}<p class="note" role="status">Reading the folder…</p>{/if}
    {:else if listing.state !== 'ok'}
      <Banner tone="warn">The Studio cannot read this folder.</Banner>
    {:else}
      {#if listing.folders.length}
        <ul>
          {#each listing.folders as f (f.rel)}
            <li><button type="button" onclick={() => go(listing!.root, join(listing!.rel, f.name))}><Icon of={Folder} /><span>{f.name}</span></button></li>
          {/each}
        </ul>
      {:else}
        <p class="note">No folders here.</p>
      {/if}
      <label class="field">New folder here (optional)<input class="input" bind:value={name} /></label>
      {#if wrong}<p class="err" role="alert">{wrong}</p>{/if}
      <p class="mono path" aria-live="polite">{chosen}</p>
      <button type="button" class="btn primary use" disabled={!!wrong} onclick={() => onpick({ root: listing!.root, rel: listing!.rel, new_folder: name.trim() || null }, chosen)}><Icon of={Check} />Use this folder</button>
    {/if}
    <p class="note">A disk that is not listed: start the Studio with --import-from and its folder.</p>
  </div>
</div>

<style>
  .picker { display: grid; grid-template-columns: 12rem minmax(0, 1fr); border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-raised); min-width: 0; }
  .view { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; gap: var(--sp-3); padding: var(--sp-3); min-width: 0; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; max-height: 14rem; overflow: auto; border: 1px solid var(--border); border-radius: var(--r-2); }
  li + li { border-top: 1px solid var(--border); }
  li button { display: flex; align-items: center; gap: var(--sp-2); width: 100%; min-height: 36px; padding: var(--sp-1) var(--sp-3); border: 0; background: transparent; cursor: pointer; text-align: left; overflow-wrap: anywhere; }
  li button:hover { background: var(--bg-hover); }
  .path { overflow-wrap: anywhere; color: var(--text-dim); }
  .input, .btn { height: 36px; }
  .use { justify-self: start; }
  @media (max-width: 600px) { .picker { grid-template-columns: minmax(0, 1fr); } }
</style>
