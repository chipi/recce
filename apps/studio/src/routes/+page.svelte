<script lang="ts">
  import { api, token, type ProjectRow } from '#lib/api.ts';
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
    void $token;
    load();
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
  const when = (iso: string) => {
    const d = new Date(iso);
    const days = Math.floor((Date.now() - d.getTime()) / 86400000);
    if (days < 1) return `today, ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
    if (days < 2) return 'yesterday';
    if (days < 14) return `${days} days ago`;
    return d.toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' });
  };
  // A stable tint per project, so cards tell apart at a glance without a thumbnail.
  const hue = (s: string) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
</script>

<section class="wrap">
  <header class="head">
    <div>
      <h1>Projects</h1>
      <p class="note">Each project holds the photographs of one place, every run of them, and what Recce made from them.</p>
    </div>
    {#if rows.length > 6}
      <label class="search">
        <Icon of={MagnifyingGlass} />
        <input class="input" placeholder="Find a project" bind:value={filter} aria-label="Find a project" />
      </label>
    {/if}
  </header>

  {#if !$token}
    <div class="callout">
      <Icon of={Key} size={20} />
      <div>
        <b>No Studio token yet.</b>
        <p class="note">Paste one with the key button at the top right. The Studio window gets its own token from the engine in a later slice.</p>
      </div>
    </div>
  {/if}
  {#if error}<p class="err" role="alert">The projects did not load: {error}</p>{/if}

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
        <span class="tile" style:--h={hue(p.id)}><Icon of={Cube} size={28} /></span>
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
</section>

<style>
  .wrap { max-width: 1120px; margin: 0 auto; padding: var(--sp-8) var(--sp-4); display: grid; gap: var(--sp-6); }
  .head { display: flex; justify-content: space-between; align-items: flex-end; gap: var(--sp-4); flex-wrap: wrap; }
  .head > div { display: grid; gap: var(--sp-2); }
  h1 { font-size: var(--fs-2xl); font-weight: 600; }
  .search { display: flex; align-items: center; gap: var(--sp-2); color: var(--text-dim); }
  .search .input { width: 240px; }
  .callout {
    display: flex; gap: var(--sp-3); align-items: flex-start; padding: var(--sp-3) var(--sp-4); color: var(--warn-ink);
    background: var(--bg-raised); border: 1px solid var(--border-strong); border-radius: var(--r-3);
  }
  .callout b { color: var(--text); font-weight: 500; }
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
    .wrap { padding: var(--sp-6) var(--sp-4); }
    .search .input { width: 100%; }
    .search { width: 100%; }
  }
</style>
