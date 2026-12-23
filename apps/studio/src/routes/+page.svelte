<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type ProjectRow } from '#lib/api.ts';
  import { auth } from '#lib/auth.svelte.ts';
  import { lazyThumb, thumbCache, type ThumbCache } from '#lib/thumbs.ts';
  import { when } from '#lib/stats.ts';
  import Page from '#lib/ui/Page.svelte';
  import Banner from '#lib/ui/Banner.svelte';
  import { goto } from '$app/navigation';
  import Icon from '#lib/Icon.svelte';
  import Plus from 'phosphor-svelte/lib/PlusIcon';
  import Cube from 'phosphor-svelte/lib/CubeIcon';
  import Key from 'phosphor-svelte/lib/KeyIcon';
  import DeviceMobile from 'phosphor-svelte/lib/DeviceMobileIcon';
  import Images from 'phosphor-svelte/lib/ImagesIcon';
  import MagnifyingGlass from 'phosphor-svelte/lib/MagnifyingGlassIcon';

  let rows = $state<ProjectRow[]>([]);
  let name = $state('');
  let error = $state('');
  let loaded = $state(false);
  let filter = $state('');

  async function load() {
    error = '';
    try {
      rows = await api.projects();
    } catch (e) {
      error = (e as Error).message;
    } finally {
      loaded = true;
    }
  }
  $effect(() => {
    void auth.token;
    load();
  });
  // One cache per project: each card shows that project's latest photograph.
  const caches = new Map<string, ThumbCache>();
  const cacheFor = (id: string) => {
    let c = caches.get(id);
    if (!c) caches.set(id, (c = thumbCache(id, 2)));
    return c;
  };
  onMount(() => () => {
    for (const c of caches.values()) c.dispose();
  });

  async function create(e: Event) {
    e.preventDefault();
    if (!name.trim()) return;
    try {
      const { id } = await api.createProject(name.trim());
      name = '';
      await goto(`/projects/${id}`);
    } catch (err) {
      error = (err as Error).message;
    }
  }

  const sorted = $derived(
    [...rows]
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .filter((p) => !filter.trim() || p.name.toLowerCase().includes(filter.trim().toLowerCase()))
  );
  // A stable tint per project, so cards tell apart at a glance without a thumbnail.
  const hue = (s: string) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
</script>

<Page wide title="Projects" lede="Each project holds the photographs of one place, every run of them, and what Recce made from them.">
  {#snippet actions()}
    {#if rows.length > 6}
      <label class="search">
        <Icon of={MagnifyingGlass} />
        <input class="input" placeholder="Find a project" bind:value={filter} aria-label="Find a project" />
      </label>
    {/if}
  {/snippet}

  {#if !auth.token}
    <Banner tone="warn">
      <b>No Studio token yet.</b> Paste the one the engine printed when it started, with the key button at the top right.
      {#snippet action()}<button class="btn small" onclick={() => (auth.prompt = true)}><Icon of={Key} />Set the token</button>{/snippet}
    </Banner>
  {/if}
  {#if error}
    <Banner>
      The projects did not load: {error}
      {#snippet action()}<button class="btn small" onclick={load}>Try again</button>{/snippet}
    </Banner>
  {/if}

  <div class="grid">
    <form class="card new" onsubmit={create}>
      <span class="tile add"><Icon of={Plus} size={28} /></span>
      <label class="field">New project
        <input class="input" placeholder="Name of the place" bind:value={name} />
      </label>
      <button class="btn primary" type="submit" disabled={!name.trim()}>Create project</button>
    </form>

    {#each sorted as p (p.id)}
      <a class="card" href={`/projects/${p.id}`}>
        {#if p.latest_photo}
          <span class="tile photo" {@attach lazyThumb(cacheFor(p.id), p.latest_photo.run_id, p.latest_photo.photo_id)}></span>
        {:else}
          <span class="tile" style:--h={hue(p.id)}><Icon of={Cube} size={28} /></span>
        {/if}
        <span class="name">{p.name}</span>
        <span class="meta">
          <span><Icon of={Images} size={14} />{p.photo_count} {p.photo_count === 1 ? 'photograph' : 'photographs'}</span>
          <span class="faint">{when(p.created_at)}</span>
        </span>
        <span class="mono faint id">{p.id}</span>
      </a>
    {/each}
  </div>

  {#if loaded && !rows.length && !error}
    <div class="first">
      <h2>Start with the phone</h2>
      <ol>
        <li><b>Pair the phone.</b> <a href="/pairing">Pair a phone</a> shows a six-digit code for the capture app.</li>
        <li><b>Walk the place.</b> Each photograph lands in a project as it is taken, placed at once.</li>
        <li><b>Follow the gap list.</b> It says where to stand and what to shoot next.</li>
      </ol>
      <a class="btn" href="/pairing"><Icon of={DeviceMobile} />Pair a phone</a>
    </div>
  {/if}
</Page>

<style>
  .search { display: flex; align-items: center; gap: var(--sp-2); color: var(--text-dim); }
  .search .input { width: 240px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: var(--sp-4); }
  .card {
    display: grid; gap: var(--sp-2); align-content: start; padding: var(--sp-4); min-width: 0; color: var(--text);
    background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3);
    transition: border-color var(--dur-fast), background var(--dur-fast);
  }
  a.card:hover { border-color: var(--border-strong); background: var(--bg-hover); text-decoration: none; }
  .tile {
    height: 96px; border-radius: var(--r-2); display: grid; place-items: center; margin-bottom: var(--sp-2);
    color: hsl(var(--h) 60% 70%);
    background:
      radial-gradient(120% 100% at 30% 20%, hsl(var(--h) 45% 50% / .28), transparent 70%),
      var(--bg-field);
    border: 1px solid var(--border);
  }
  :global(:root[data-theme="light"]) .tile { color: hsl(var(--h) 55% 35%); }
  .tile.photo { background: var(--bg-field) center/cover no-repeat; }
  .tile.add { color: var(--accent-ink); background: var(--accent-soft); border-style: dashed; border-color: var(--accent); }
  .new { gap: var(--sp-3); }
  .name { font-size: var(--fs-lg); font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .meta { display: flex; justify-content: space-between; gap: var(--sp-2); color: var(--text-dim); font-size: var(--fs-sm); }
  .meta > span { display: inline-flex; align-items: center; gap: var(--sp-1); }
  .id { font-size: var(--fs-xs); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .first { display: grid; gap: var(--sp-3); justify-items: start; max-width: 60ch; }
  .first h2 { font-size: var(--fs-xl); }
  .first ol { margin: 0; padding-left: var(--sp-5); display: grid; gap: var(--sp-2); color: var(--text-dim); }
  .first ol b { color: var(--text); font-weight: 500; }
  @media (max-width: 600px) {
    .search .input { width: 100%; }
    .search { width: 100%; }
  }
</style>
