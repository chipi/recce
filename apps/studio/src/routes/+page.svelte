<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import { catalogs, openName } from '#lib/catalogs.svelte.ts';
  import Archive from 'phosphor-svelte/lib/ArchiveIcon';
  import CopyButton from '#lib/CopyButton.svelte';
  import { damagedText, PROTECTED_HINT } from '#lib/projects.ts';
  import LockSimple from 'phosphor-svelte/lib/LockSimpleIcon';
  import { missingWords } from '#lib/download.ts';
  import { api, PROJECT_NAME_CHARS, type ProjectRow, type WorkflowSummary } from '#lib/api.ts';
  import { defaultWorkflowId } from '#lib/workflows.ts';
  import { auth } from '#lib/auth.svelte.ts';
  import { lazyThumb, thumbCache, type ThumbCache } from '#lib/thumbs.ts';
  import { when } from '#lib/stats.ts';
  import { placedLow } from '#lib/placement.ts';
  import Warning from 'phosphor-svelte/lib/WarningIcon';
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
  import DotsThree from 'phosphor-svelte/lib/DotsThreeIcon';
  import UploadSimple from 'phosphor-svelte/lib/UploadSimpleIcon';

  let rows = $state<ProjectRow[]>([]);
  let name = $state('');
  let error = $state('');
  // What an action on a project did not do, in its own words; `error` is the list's.
  let failure = $state('');
  let notice = $state('');
  let loaded = $state(false);
  let filter = $state('');
  // The catalog (owner, 2026-12-24): tags to filter by, archived projects hidden unless asked for,
  // a menu per project, and import from another Studio's export.
  let showArchived = $state(false);
  let tag = $state<string | null>(null);
  let sortBy = $state<'recent' | 'name'>('recent');
  let menu = $state<string | null>(null);
  let dialog = $state<{ kind: 'rename' | 'tags' | 'delete' | 'workflow'; p: ProjectRow; value: string } | null>(null);
  let workflows = $state<WorkflowSummary[]>([]);
  let workflowError = $state('');
  let workflow = $state('');
  let busy = $state('');
  let importInput = $state<HTMLInputElement>();
  const allTags = $derived([...new Set(rows.flatMap((p) => p.tags ?? []))].sort((a, b) => a.localeCompare(b)));

  /** `label` while it runs; `failed` begins what is said when it does not work. */
  async function act(run: () => Promise<unknown>, label: string, failed: string) {
    busy = label;
    failure = '';
    if (label !== 'Exporting') notice = '';
    try {
      await run();
      await load();
    } catch (e) {
      failure = `${failed}: ${(e as Error).message}`;
    } finally {
      busy = '';
      menu = null;
    }
  }
  async function submitDialog(e: Event) {
    e.preventDefault();
    const d = dialog;
    if (!d) return;
    dialog = null;
    const named = `“${d.p.name}”`;
    if (d.kind === 'rename') await act(() => api.editProject(d.p.id, { name: d.value }), 'Renaming', `${named} was not renamed`);
    else if (d.kind === 'tags') await act(() => api.editProject(d.p.id, { tags: d.value.split(',') }), 'Saving the tags', `The tags of ${named} were not saved`);
    else if (d.kind === 'workflow') await act(() => api.editProject(d.p.id, { workflow: { id: d.value } }), 'Saving the workflow', `The workflow of ${named} was not changed`);
    else await act(() => api.deleteProject(d.p.id, d.value), 'Deleting', `${named} was not deleted`);
  }
  // What an export lacks is said until it is dismissed: it is not to pass unread.
  let lacking = $state('');
  async function exportProject(p: ProjectRow, results: boolean) {
    lacking = '';
    notice = `Preparing the export of “${p.name}”. The download starts by itself when it is ready.`;
    await act(async () => {
      const made = await api.exportProject(p.id, results, (said) => (failure = `“${p.name}” was not exported: ${said}`));
      lacking = missingWords(p.name, made.missing, made.files);
      notice = `The export of “${p.name}” is downloading.`;
    }, 'Exporting', `“${p.name}” was not exported`);
    if (failure) notice = '';
  }
  async function importFile(e: Event) {
    const file = (e.target as HTMLInputElement).files?.[0];
    if (!file) return;
    await act(async () => {
      const p = await api.importProject(file);
      await goto(`/projects/${p.id}`);
    }, 'Importing', `“${file.name}” was not imported`);
  }

  // An answer for the catalog that was open before must not replace the new one's.
  let asked = 0;
  async function load() {
    const turn = ++asked;
    error = '';
    try {
      const got = await api.projects();
      if (turn === asked) rows = got;
    } catch (e) {
      if (turn === asked) error = (e as Error).message;
    } finally {
      if (turn === asked) loaded = true;
    }
  }
  async function loadWorkflows() {
    try {
      workflows = (await api.workflows()).workflows;
      workflowError = '';
      if (!workflows.some((w) => w.id === workflow)) workflow = defaultWorkflowId(workflows);
    } catch (e) {
      workflowError = (e as Error).message;
    }
  }
  $effect(() => {
    void auth.token;
    load();
    void loadWorkflows();
  });
  let seen = catalogs.generation;
  $effect(() => {
    if (catalogs.generation === seen) return;
    seen = catalogs.generation;
    untrack(() => {
      rows = [];
      loaded = false;
      tag = null;
      menu = null;
      dialog = null;
      for (const c of caches.values()) c.dispose();
      caches.clear();
      void load();
    });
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
      const { id } = await api.createProject(name.trim(), workflow ? { id: workflow } : undefined);
      name = '';
      await goto(`/projects/${id}`);
    } catch (err) {
      failure = `The project was not created: ${(err as Error).message}`;
    }
  }

  const sorted = $derived(
    [...rows]
      .sort((a, b) =>
        sortBy === 'name' ? a.name.localeCompare(b.name) : (b.updated_at ?? b.created_at).localeCompare(a.updated_at ?? a.created_at)
      )
      .filter((p) => showArchived || !p.archived)
      .filter((p) => !tag || (p.tags ?? []).includes(tag))
      .filter((p) => {
        const q = filter.trim().toLowerCase();
        return !q || p.name.toLowerCase().includes(q) || (p.tags ?? []).some((t) => t.toLowerCase().includes(q));
      })
  );
  const archivedCount = $derived(rows.filter((p) => p.archived).length);
  // The project's picture from its 3D view (fetched with the token, shown as a background).
  function picture(id: string) {
    return (node: HTMLElement) => {
      const ctl = new AbortController();
      let url: string | null = null;
      api.thumbnailUrl(id, ctl.signal).then((u) => {
        url = u;
        if (u) node.style.backgroundImage = `url(${u})`;
      }).catch(() => undefined);
      return () => {
        ctl.abort();
        if (url) URL.revokeObjectURL(url);
      };
    };
  }
  // A stable tint per project, so cards tell apart at a glance without a thumbnail.
  const hue = (s: string) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
</script>

<Page wide title="Projects" lede="Each project holds the photographs of one place, every run of them, and what Recce made from them.">
  {#snippet context()}
    {#if openName()}
      <a class="catalog" href="/settings#catalogs" title="Catalogs and storage"><Icon of={Archive} size={14} />Catalog: {openName()}</a>
    {/if}
  {/snippet}
  {#snippet actions()}
    <label class="search">
      <Icon of={MagnifyingGlass} />
      <input class="input" placeholder="Find by name or tag" bind:value={filter} aria-label="Find a project" />
    </label>
    <button class="btn" onclick={() => importInput?.click()} disabled={!!busy}><Icon of={UploadSimple} />Import a project</button>
    <input type="file" accept=".zip" hidden bind:this={importInput} onchange={importFile} />
  {/snippet}

  {#if rows.length}
    <div class="filters">
      <div class="seg" role="group" aria-label="Sort">
        <button aria-pressed={sortBy === 'recent'} onclick={() => (sortBy = 'recent')}>Recent</button>
        <button aria-pressed={sortBy === 'name'} onclick={() => (sortBy = 'name')}>Name</button>
      </div>
      {#each allTags as t (t)}
        <button class={['chip', tag === t && 'on']} onclick={() => (tag = tag === t ? null : t)}>{t}</button>
      {/each}
      {#if archivedCount}
        <label class="archived"><input type="checkbox" bind:checked={showArchived} /> Show archived ({archivedCount})</label>
      {/if}
      {#if busy}<span class="faint">{busy}…</span>{/if}
    </div>
  {/if}

  {#if !auth.token}
    <Banner tone="warn">
      <b>Not signed in.</b> Open the Studio with its sign-in link, or paste its token.
      {#snippet action()}<button class="btn small" onclick={() => (auth.prompt = true)}><Icon of={Key} />Sign in</button>{/snippet}
    </Banner>
  {/if}
  {#if error}
    <Banner>
      The projects did not load: {error}
      {#snippet action()}<button class="btn small" onclick={load}>Try again</button>{/snippet}
    </Banner>
  {/if}

  {#if failure}
    <Banner ondismiss={() => (failure = '')}>{failure}</Banner>
  {/if}
  {#if lacking}
    <Banner tone="warn" ondismiss={() => (lacking = '')}>{lacking}</Banner>
  {/if}
  {#if notice}
    <Banner tone="info" ondismiss={() => (notice = '')}>{notice}</Banner>
  {/if}

  {#if workflowError}
    <Banner tone="warn">
      The workflows did not load: {workflowError}
      {#snippet action()}<button class="btn small" onclick={loadWorkflows}>Try again</button>{/snippet}
    </Banner>
  {/if}

  <div class="grid">
    <form class="card new" onsubmit={create}>
      <span class="tile add"><Icon of={Plus} size={28} /></span>
      <label class="field">New project
        <input class="input" placeholder="Name of the place" maxlength={PROJECT_NAME_CHARS} bind:value={name} />
      </label>
      {#if workflows.length}
        <label class="field">Workflow
          <select class="input" bind:value={workflow}>
            {#each workflows as w (w.id)}<option value={w.id}>{w.name}</option>{/each}
          </select>
        </label>
      {/if}
      <button class="btn primary" type="submit" disabled={!name.trim()}>Create project</button>
    </form>

    {#each sorted as p (p.id)}
      {#if p.damaged}
        <article class="card broken" data-copyscope aria-label="{p.name}, cannot be opened">
          <span class="tile"><Icon of={Warning} size={28} on /></span>
          <span class="name">{p.name}</span>
          <p class="why" role="status">{damagedText(p.damaged.reason)}</p>
          <p class="mono path" data-copy>{p.damaged.path}</p>
          <CopyButton text={p.damaged.path} />
        </article>
      {:else}
      <div class={['cardwrap', p.archived && 'archived']}>
      <button class="iconbtn more" aria-label="Actions for {p.name}" aria-expanded={menu === p.id} onclick={() => (menu = menu === p.id ? null : p.id)}><Icon of={DotsThree} /></button>
      {#if menu === p.id}
        <div class="menu" role="menu">
          <button role="menuitem" onclick={() => ((dialog = { kind: 'rename', p, value: p.name }), (menu = null))}>Rename</button>
          <button role="menuitem" onclick={() => ((dialog = { kind: 'tags', p, value: (p.tags ?? []).join(', ') }), (menu = null))}>Tags</button>
          {#if workflows.length}<button role="menuitem" onclick={() => ((dialog = { kind: 'workflow', p, value: p.workflow?.id ?? '' }), (menu = null))}>Workflow…</button>{/if}
          <button role="menuitem" onclick={() => act(() => api.editProject(p.id, { archived: !p.archived }), p.archived ? 'Reopening' : 'Archiving', `“${p.name}” was not ${p.archived ? 'reopened' : 'archived'}`)}>{p.archived ? 'Reopen' : 'Archive'}</button>
          {#if p.picture_pinned}<button role="menuitem" onclick={() => act(() => api.clearThumbnail(p.id), 'Changing the picture', `The picture of “${p.name}” was not changed`)}>Use the 3D view as the picture</button>{/if}
          <button role="menuitem" onclick={() => exportProject(p, true)}>Export with results</button>
          <button role="menuitem" onclick={() => exportProject(p, false)}>Export photographs only</button>
          <button role="menuitemcheckbox" aria-checked={!!p.protected} onclick={() => act(() => api.editProject(p.id, { protected: !p.protected }), 'Saving the protection', `The protection of “${p.name}” was not changed`)}>{p.protected ? 'Switch protection off' : 'Protect'}</button>
          <button role="menuitem" class="danger" disabled={p.protected} title={p.protected ? PROTECTED_HINT : undefined} onclick={() => ((dialog = { kind: 'delete', p, value: '' }), (menu = null))}>Delete…</button>
          {#if p.protected}<p class="hint">{PROTECTED_HINT}</p>{/if}
        </div>
      {/if}
      <a class="card" href={`/projects/${p.id}`}>
        {#if p.thumbnail}
          {#key p.thumbnail}<span class="tile photo picture" {@attach picture(p.id)}></span>{/key}
        {:else if p.latest_photo}
          <span class="tile photo" {@attach lazyThumb(cacheFor(p.id), p.latest_photo.run_id, p.latest_photo.photo_id)}></span>
        {:else}
          <span class="tile" style:--h={hue(p.id)}><Icon of={Cube} size={28} /></span>
        {/if}
        <span class="name">{p.name}{#if p.protected}<span class="lock" role="img" aria-label="Protected" title="Protected"><Icon of={LockSimple} size={14} on /></span>{/if}</span>
        <span class="meta">
          <span><Icon of={Images} size={14} />{p.photo_count} {p.photo_count === 1 ? 'photograph' : 'photographs'}</span>
          <span class="faint">{when(p.created_at)}</span>
        </span>
        {#if p.workflow}<span class="flow">Workflow: {p.workflow.name}</span>{/if}
        {#if p.tags?.length || p.has_full_pass || p.archived}
          <span class="badges">
            {#if p.has_full_pass}<span class="badge ok">full pass</span>{/if}
            {#if placedLow(p.placed_share)}<span class="badge warn" title="The latest full pass placed {Math.round(p.placed_share! * 100)}% of the photographs"><Icon of={Warning} size={12} on />{Math.round(p.placed_share! * 100)}% placed</span>{/if}
            {#if p.archived}<span class="badge">archived</span>{/if}
            {#each p.tags ?? [] as t (t)}<span class="badge tag">{t}</span>{/each}
          </span>
        {/if}
        <span class="mono faint id">{p.id}</span>
      </a>
      </div>
      {/if}
    {/each}
  </div>

  {#if dialog}
    <div class="scrim" role="presentation" onclick={() => (dialog = null)}></div>
    <form class="dialog" onsubmit={submitDialog}>
      {#if dialog.kind === 'rename'}
        <label class="field">New name<input class="input" required maxlength={PROJECT_NAME_CHARS} bind:value={dialog.value} /></label>
      {:else if dialog.kind === 'tags'}
        <label class="field">Tags, separated by commas<input class="input" placeholder="home, lidar, gopro" bind:value={dialog.value} /></label>
      {:else if dialog.kind === 'workflow'}
        <label class="field">Workflow of {dialog.p.name}
          <select class="input" required bind:value={dialog.value}>
            {#each workflows as w (w.id)}<option value={w.id}>{w.name}</option>{/each}
          </select>
        </label>
        <p class="note">Results already made stay as they are until the project is run again.</p>
      {:else}
        <p>Delete <b>{dialog.p.name}</b>? It leaves the Studio; its folder moves to the trash folder in the projects folder, where it can be recovered by hand.</p>
        <label class="field">Type its name to confirm<input class="input" required bind:value={dialog.value} /></label>
      {/if}
      <div class="acts">
        <button class="btn" type="button" onclick={() => (dialog = null)}>Cancel</button>
        <button class={['btn', dialog.kind === 'delete' ? 'danger' : 'primary']} type="submit" disabled={(dialog.kind === 'delete' && dialog.value !== dialog.p.name) || (dialog.kind === 'workflow' && (!dialog.value || dialog.value === dialog.p.workflow?.id))}>
          {dialog.kind === 'rename' ? 'Rename' : dialog.kind === 'tags' ? 'Save tags' : dialog.kind === 'workflow' ? 'Change workflow' : 'Delete'}
        </button>
      </div>
    </form>
  {/if}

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
  .catalog { display: inline-flex; align-items: center; gap: var(--sp-1); justify-self: start; font-size: var(--fs-sm); overflow-wrap: anywhere; }
  .search { display: flex; align-items: center; gap: var(--sp-2); color: var(--text-dim); }
  .filters { display: flex; flex-wrap: wrap; gap: var(--sp-2); align-items: center; }
  .filters .seg { display: inline-flex; background: var(--bg-field); border: 1px solid var(--border); border-radius: var(--r-3); padding: 2px; }
  .filters .seg button { height: 26px; border: 0; background: transparent; padding: 0 var(--sp-3); border-radius: var(--r-2); color: var(--text-dim); cursor: pointer; }
  .filters .seg button[aria-pressed='true'] { background: var(--bg-raised); color: var(--text); box-shadow: var(--seg-shadow); }
  .chip { font: inherit; font-size: 12px; padding: 2px 10px; border-radius: 999px; border: 1px solid var(--border); background: transparent; color: var(--text-dim); cursor: pointer; }
  .chip.on { color: var(--accent-ink); border-color: var(--accent); background: var(--accent-soft); }
  .archived { font-size: 12px; color: var(--text-dim); display: inline-flex; gap: 4px; align-items: center; }
  .cardwrap { position: relative; min-width: 0; display: grid; }
  .cardwrap.archived .card { opacity: .6; }
  .broken { border-color: var(--warn-ink); cursor: default; justify-items: start; overflow-wrap: anywhere; }
  .broken .why { color: var(--warn-ink); font-size: var(--fs-sm); margin: 0; }
  .broken .path { color: var(--text-dim); font-size: var(--fs-sm); margin: 0; }
  .more { position: absolute; top: var(--sp-2); right: var(--sp-2); z-index: 2; background: var(--bg-panel); }
  .menu { position: absolute; top: 40px; right: var(--sp-2); z-index: 3; display: grid; min-width: 200px; background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--r-2); box-shadow: var(--shadow-pop); padding: 4px; }
  .menu button { text-align: left; font: inherit; font-size: 13px; padding: 6px 10px; border: 0; background: transparent; color: var(--text); border-radius: var(--r-1); cursor: pointer; }
  .menu button:hover { background: var(--bg-hover); }
  .menu .danger, .btn.danger { color: var(--error-ink); }
  .menu button:disabled { opacity: .5; cursor: default; background: transparent; }
  .hint { margin: 0; padding: 0 10px 6px; font-size: var(--fs-xs); color: var(--text-dim); max-width: 200px; }
  .lock { display: inline-block; vertical-align: -1px; margin-left: var(--sp-2); color: var(--text-dim); }
  .flow { font-size: var(--fs-sm); color: var(--text-dim); overflow-wrap: anywhere; }
  .badges { display: flex; flex-wrap: wrap; gap: 4px; }
  .badge { font-size: 11px; padding: 1px 6px; border-radius: 999px; border: 1px solid var(--border); color: var(--text-dim); }
  .badge.ok { color: var(--truth-ink); border-color: var(--truth); }
  .badge.warn { display: inline-flex; gap: 3px; align-items: center; color: var(--warn-ink); border-color: var(--warn); }
  .badge.tag { color: var(--accent-ink); }
  .scrim { position: fixed; inset: 0; background: var(--scrim); z-index: 40; }
  .dialog { position: fixed; z-index: 41; left: 50%; top: 30%; transform: translateX(-50%); width: min(440px, calc(100vw - 32px)); background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--r-3); padding: var(--sp-4); display: grid; gap: var(--sp-3); box-shadow: var(--shadow-pop); }
  .dialog .acts { display: flex; gap: var(--sp-2); justify-content: flex-end; }
  .search .input { width: 240px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: var(--sp-4); }
  .card {
    display: grid; gap: var(--sp-2); align-content: start; padding: var(--sp-4); min-width: 0; color: var(--text);
    background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3);
    transition: border-color var(--dur-fast), background var(--dur-fast);
  }
  a.card:hover { border-color: var(--border-strong); background: var(--bg-hover); text-decoration: none; }
  .tile {
    height: 150px; border-radius: var(--r-2); display: grid; place-items: center; margin-bottom: var(--sp-2);
    color: hsl(var(--h) 60% 70%);
    background:
      radial-gradient(120% 100% at 30% 20%, hsl(var(--h) 45% 50% / .28), transparent 70%),
      var(--bg-field);
    border: 1px solid var(--border);
  }
  :global(:root[data-theme="light"]) .tile { color: hsl(var(--h) 55% 35%); }
  .tile.photo { background: var(--bg-field) center/cover no-repeat; }
  .tile.picture { background-size: cover; background-color: var(--bg-canvas, var(--bg-field)); }
  .tile.add { color: var(--accent-ink); background: var(--accent-soft); border-style: dashed; border-color: var(--accent); }
  .new { gap: var(--sp-3); }
  .name { font-size: var(--fs-lg); font-weight: 600; overflow-wrap: anywhere; }
  .meta { display: flex; justify-content: space-between; gap: var(--sp-2); color: var(--text-dim); font-size: var(--fs-sm); }
  .meta > span { display: inline-flex; align-items: center; gap: var(--sp-1); }
  .id { font-size: var(--fs-xs); overflow-wrap: anywhere; }
  .first { display: grid; gap: var(--sp-3); justify-items: start; max-width: 60ch; }
  .first h2 { font-size: var(--fs-xl); }
  .first ol { margin: 0; padding-left: var(--sp-5); display: grid; gap: var(--sp-2); color: var(--text-dim); }
  .first ol b { color: var(--text); font-weight: 500; }
  @media (max-width: 600px) {
    .search .input { width: 100%; }
    .search { width: 100%; }
  }
</style>
