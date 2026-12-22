<script lang="ts">
  import { api, token, type ProjectRow } from '#lib/api.ts';
  import { goto } from '$app/navigation';

  let rows = $state<ProjectRow[]>([]);
  let name = $state('');
  let error = $state('');
  let loaded = $state(false);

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
</script>

<section class="wrap">
  <h1>Projects</h1>
  {#if !$token}
    <p class="note">
      No token is set. Paste a Studio token with Dev login (top right). The Studio window gets its own token from the engine in a later slice.
    </p>
  {/if}
  <form class="new" onsubmit={create}>
    <input class="field" placeholder="New project name" bind:value={name} aria-label="Project name" />
    <button class="btn primary" type="submit" disabled={!name.trim()}>Create project</button>
  </form>
  {#if error}<p class="err">{error}</p>{/if}

  {#if loaded && !rows.length && !error}
    <p class="dim">No projects yet.</p>
  {/if}
  <ul>
    {#each rows as p (p.id)}
      <li>
        <a href={`/projects/${p.id}`}>
          <span class="n">{p.name}</span>
          <span class="mono faint">{p.id}</span>
          <span class="dim">{p.photo_count} {p.photo_count === 1 ? 'photograph' : 'photographs'}</span>
          <span class="mono faint">{new Date(p.created_at).toLocaleString()}</span>
        </a>
      </li>
    {/each}
  </ul>
</section>

<style>
  .wrap { max-width: 860px; margin: var(--sp-8) auto; padding: 0 var(--sp-4); display: grid; gap: var(--sp-4); }
  h1 { font-size: var(--fs-2xl); }
  .new { display: flex; gap: var(--sp-2); }
  .new input { flex: 1; }
  .note { background: var(--bg-raised); border: 1px solid var(--border-strong); border-radius: var(--r-3); padding: var(--sp-3) var(--sp-4); margin: 0; color: var(--warn-ink); }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); }
  li a {
    display: grid; grid-template-columns: 1.5fr 1fr 1fr 1.2fr; gap: var(--sp-3); align-items: center;
    padding: var(--sp-3) var(--sp-4); background: var(--bg-raised); border: 1px solid var(--border);
    border-radius: var(--r-3); color: var(--text);
  }
  li a:hover { background: var(--bg-hover); text-decoration: none; }
  .n { font-weight: 500; }
</style>
