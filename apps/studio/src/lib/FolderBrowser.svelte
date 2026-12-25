<script lang="ts">
  // Add photographs and videos from the Studio's own computer: its cards, disks and folders, one folder at a
  // time. The engine reads them; nothing passes through the browser but small pictures.
  import { onMount } from 'svelte';
  import { api, ApiError, type BrowseAnswer, type ImportAnswer, type ImportPlace } from './api.ts';
  import { addText, countText, crumbs, durationText, join, loadLast, placeOf, saveLast, startAt, type At } from './browse.ts';
  import { plain } from './errors.ts';
  import { importError } from './importing.ts';
  import { lazyThumb, thumbCache } from './thumbs.ts';
  import Banner from './ui/Banner.svelte';
  import Icon from './Icon.svelte';
  import ArrowUp from 'phosphor-svelte/lib/ArrowUpIcon';
  import Folder from 'phosphor-svelte/lib/FolderIcon';
  import FolderOpen from 'phosphor-svelte/lib/FolderOpenIcon';
  import FilmStrip from 'phosphor-svelte/lib/FilmStripIcon';
  import HardDrive from 'phosphor-svelte/lib/HardDriveIcon';
  import House from 'phosphor-svelte/lib/HouseIcon';
  import Images from 'phosphor-svelte/lib/ImagesIcon';
  import SimCard from 'phosphor-svelte/lib/SimCardIcon';

  let {
    projectId,
    workflow,
    active,
    running,
    onlocal,
    onadded
  }: {
    projectId: string;
    workflow: string;
    /** Shown: places are asked for again only then, so that a card just put in appears. */
    active: boolean;
    running: boolean;
    onlocal: (local: boolean) => void;
    onadded: (answer: ImportAnswer, bringBack?: () => void) => void;
  } = $props();

  let places = $state<ImportPlace[]>([]);
  let asked = $state(false);
  // The first-run question stands: nothing is opened until it is answered.
  let waiting = $state(false);
  let at = $state<At | null>(null);
  let listing = $state<BrowseAnswer | null>(null);
  let error = $state('');
  let tone = $state<'err' | 'info'>('err');
  let busy = $state(false);
  let polling = false;
  let wanted = 0;

  const icons = { card: SimCard, volume: HardDrive, home: House, folder: Folder };
  const here = $derived(placeOf(places, at));
  const trail = $derived.by(() => {
    if (!at) return [];
    // The trail starts at the root itself; a shortcut such as Pictures is a step of it.
    const root = places.find((p) => p.root === at!.root && p.rel === '');
    return crumbs(root?.label ?? here?.label ?? 'Folder', at.rel);
  });
  // The whole home folder is too much to search: its folders are what is added.
  const wholeHome = $derived(at?.root === 'home' && at.rel === '');
  const under = $derived(listing?.under);
  const nothing = $derived(!!under && under.complete && !under.photographs && !under.videos);

  // A new cache for each folder: the same path on another card is another photograph.
  let cache = thumbCache('', 4, api.importThumb);
  let cached = '';
  const thumbs = $derived.by(() => {
    const key = listing ? `${listing.root}/${listing.rel}/${listing.path}` : '';
    if (key !== cached) {
      cache.dispose();
      cache = thumbCache('', 4, api.importThumb);
      cached = key;
    }
    return cache;
  });

  async function load() {
    const to = at;
    if (!to) return;
    const mine = ++wanted;
    try {
      const got = await api.importBrowse(to.root, to.rel);
      if (mine !== wanted) return;
      listing = got;
      saveLast(localStorage, to);
    } catch (err) {
      if (mine !== wanted) return;
      listing = null;
      tone = 'err';
      error = plain(err);
      if (err instanceof ApiError && err.status === 404 && to.rel) go(to.root, '');
    }
  }

  function go(root: string, rel: string) {
    at = { root, rel };
    listing = null;
    // Read the pictures again: another card may be at the same path by now.
    cached = '';
    void load();
  }

  async function poll() {
    if (!active || polling) return;
    polling = true;
    try {
      const got = await api.importPlaces();
      places = got.places;
      if (!asked) onlocal(got.local);
      asked = true;
      waiting = got.ask;
      if (waiting) return;
      if (!at || !places.some((p) => p.root === at!.root)) {
        const next = startAt(places, at ? null : loadLast(localStorage));
        if (next) go(next.root, next.rel);
        else (at = null), (listing = null);
      } else if (listing?.state === 'waiting_permission') await load();
    } catch (err) {
      tone = 'err';
      error = plain(err);
    } finally {
      polling = false;
    }
  }

  onMount(() => {
    void poll();
    const timer = setInterval(() => void poll(), 3000);
    return () => {
      clearInterval(timer);
      cache.dispose();
    };
  });

  async function add(from: At, chosen: string, includeDeleted = false) {
    busy = true;
    error = '';
    try {
      const answer = await api.addPhotographs(projectId, {
        ...from,
        workflow: chosen ? { id: chosen } : undefined,
        include_deleted: includeDeleted
      });
      onadded(answer, includeDeleted ? undefined : () => void add(from, chosen, true));
    } catch (err) {
      const why = importError(err instanceof ApiError ? err.status : undefined, (err as Error).message);
      tone = why.busy ? 'info' : 'err';
      error = why.text;
    } finally {
      busy = false;
    }
  }
</script>

<div class="browser">
  <nav class="rail" aria-label="Places">
    {#each places as p (`${p.root}/${p.rel}`)}
      <button type="button" class={['place', here === p && 'on']} aria-current={here === p ? 'location' : undefined} onclick={() => go(p.root, p.rel)}>
        <Icon of={icons[p.kind]} on={here === p} />
        <span class="words">
          <span>{p.label}</span>
          {#if p.state}<small class="faint">not answering</small>{/if}
          {#if p.camera}<small class="faint">{p.camera}</small>{/if}
          {#if p.photographs !== undefined}<small class="faint">{countText({ photographs: p.photographs, raw: p.raw ?? 0, videos: p.videos })}</small>{/if}
        </span>
      </button>
    {:else}
      <p class="note">{asked ? 'No place to add from.' : 'Looking for cards and folders…'}</p>
    {/each}
  </nav>

  <div class="view">
    {#if error}<Banner {tone} ondismiss={() => (error = '')}>{error}</Banner>{/if}
    {#if at}
      <div class="trail">
        <button type="button" class="iconbtn" disabled={!at.rel} onclick={() => go(at!.root, at!.rel.split('/').slice(0, -1).join('/'))} aria-label="Up one folder" title="Up one folder"><Icon of={ArrowUp} /></button>
        <ol>
          {#each trail as c, i (c.rel)}
            <li>
              {#if i === trail.length - 1}<b>{c.label}</b>{:else}<button type="button" class="step" onclick={() => go(at!.root, c.rel)}>{c.label}</button>{/if}
            </li>
          {/each}
        </ol>
      </div>
    {/if}

    {#if waiting}<p class="note" role="status">Answer the question about your photographs first.</p>{/if}
    {#if !listing}
      {#if at && !error}<p class="note" role="status">Reading the folder…</p>{/if}
    {:else if listing.state === 'waiting_permission'}
      <Banner tone="info">The computer is waiting for an answer. Look for its question on the Studio's screen and allow the Studio to read this folder.</Banner>
    {:else if listing.state === 'unreadable'}
      <Banner tone="warn">The Studio cannot read this folder. A disk or a share may have stopped answering; on a Mac, the permission is in System Settings → Privacy &amp; Security → Files and Folders.</Banner>
    {:else}
      {#if listing.folders.length}
        <ul class="folders">
          {#each listing.folders as f (f.rel)}
            <li>
              <button type="button" onclick={() => go(listing!.root, f.rel)}>
                <Icon of={Folder} />
                <span class="name">{f.name}</span>
                <span class="mono faint">{countText(f)}</span>
              </button>
            </li>
          {/each}
        </ul>
      {/if}
      {#if listing.truncated}<p class="note">Only the first {listing.folders.length} folders are shown.</p>{/if}
      {#if listing.videos?.length}
        <ul class="clips">
          {#each listing.videos as v (v.name)}
            <li>
              <Icon of={FilmStrip} />
              <span class="name mono">{v.name}</span>
              <span class="mono faint">{v.duration_s === undefined ? '' : durationText(v.duration_s)}</span>
            </li>
          {/each}
        </ul>
        {#if (listing.here.videos ?? 0) > listing.videos.length}<p class="note">Only the first {listing.videos.length} videos are shown.</p>{/if}
      {/if}
      {#if listing.samples.length}
        <ul class="samples">
          {#each listing.samples as name (`${listing.rel}/${name}`)}
            <li>
              <span class="pic" {@attach lazyThumb(thumbs, listing.root, join(listing.rel, name))}></span>
              <span class="mono faint">{name}</span>
            </li>
          {/each}
        </ul>
      {/if}
      <div class="foot">
        <button type="button" class="btn primary" disabled={busy || running || wholeHome || nothing} onclick={() => add({ root: listing!.root, rel: listing!.rel }, workflow)}>
          <Icon of={wholeHome ? FolderOpen : Images} />{wholeHome ? 'Add photographs' : addText(under!.photographs, under!.complete, under!.videos)}
        </button>
        <span class="note">{wholeHome ? 'Open a folder inside Home to add from it.' : `In this folder and every folder under it: ${countText(under!)}.`}</span>
      </div>
    {/if}
  </div>
</div>

<style>
  .browser { display: grid; grid-template-columns: 14rem minmax(0, 1fr); border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-raised); min-width: 0; }
  .rail { display: grid; align-content: start; gap: 2px; padding: var(--sp-2); border-right: 1px solid var(--border); min-width: 0; }
  .place { display: flex; gap: var(--sp-2); align-items: flex-start; padding: var(--sp-2); border: 0; border-radius: var(--r-2); background: transparent; cursor: pointer; text-align: left; min-width: 0; }
  .place:hover { background: var(--bg-hover); }
  .place.on { background: var(--accent-soft); }
  .words { display: grid; min-width: 0; overflow-wrap: anywhere; }
  .view { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; gap: var(--sp-3); padding: var(--sp-3) var(--sp-4); min-width: 0; }
  .trail { display: flex; align-items: center; gap: var(--sp-3); min-width: 0; }
  .trail .iconbtn:disabled { opacity: .5; cursor: default; }
  ol, ul { list-style: none; margin: 0; padding: 0; }
  ol { display: flex; flex-wrap: wrap; gap: var(--sp-1); min-width: 0; overflow-wrap: anywhere; }
  ol li + li::before { content: '/'; color: var(--text-faint); margin-right: var(--sp-1); }
  .step { border: 0; background: none; padding: 0; color: var(--accent-ink); cursor: pointer; }
  .folders { display: grid; max-height: 22rem; overflow: auto; border: 1px solid var(--border); border-radius: var(--r-2); }
  .folders li + li { border-top: 1px solid var(--border); }
  .folders button { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-1) var(--sp-3); width: 100%; min-height: 36px; padding: var(--sp-1) var(--sp-3); border: 0; background: transparent; cursor: pointer; text-align: left; }
  .folders button:hover { background: var(--bg-hover); }
  .name { flex: 1; min-width: 8rem; overflow-wrap: anywhere; }
  .clips { display: grid; gap: var(--sp-1); }
  .clips li { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-1) var(--sp-3); min-width: 0; }
  .samples { display: grid; grid-template-columns: repeat(auto-fill, minmax(8rem, 1fr)); gap: var(--sp-2); }
  .samples li { display: grid; gap: var(--sp-1); min-width: 0; overflow-wrap: anywhere; }
  .pic { display: block; aspect-ratio: 4 / 3; border-radius: var(--r-2); background: var(--bg-field) center / cover no-repeat; }
  .foot { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-4); }
  @media (max-width: 600px) {
    .browser { grid-template-columns: minmax(0, 1fr); }
    .rail { border-right: 0; border-bottom: 1px solid var(--border); }
  }
</style>
