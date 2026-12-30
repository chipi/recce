<script lang="ts">
  // Settings, "Catalogs and storage" (ADR-0004): the catalogs on the Studio and where it keeps things.
  import { onMount, untrack } from 'svelte';
  import { api, ApiError, type Catalog, type DeletePreview, type Disk, type Location, type LocationKind, type Move, type StorageView } from './api.ts';
  import { damagedNotice, defaultPath, diskText, folderName, formatBytes, FOUND_NAME_NOTE, reason, stillMeasuring, usedShare } from './catalogs.ts';
  import MoveDialog from './MoveDialog.svelte';
  import BackupDialog from './BackupDialog.svelte';
  import { lastWords, type BackupLast } from './backup.ts';
  import { PROTECTED_HINT } from './projects.ts';
  import StorageRows from './StorageRows.svelte';
  import { asksToGiveUp, moveMark, type OldCopiesView } from './storage.ts';
  import CopyButton from './CopyButton.svelte';
  import { catalogs, loadCatalogs, openCatalog } from './catalogs.svelte.ts';
  import Icon from './Icon.svelte';
  import Banner from './ui/Banner.svelte';
  import Archive from 'phosphor-svelte/lib/ArchiveIcon';
  import FolderDashed from 'phosphor-svelte/lib/FolderDashedIcon';
  import FolderOpen from 'phosphor-svelte/lib/FolderOpenIcon';
  import House from 'phosphor-svelte/lib/HouseIcon';
  import Images from 'phosphor-svelte/lib/ImagesIcon';
  import HardDrive from 'phosphor-svelte/lib/HardDriveIcon';
  import Warning from 'phosphor-svelte/lib/WarningIcon';
  import Pencil from 'phosphor-svelte/lib/PencilSimpleIcon';
  import MinusCircle from 'phosphor-svelte/lib/MinusCircleIcon';
  import Trash from 'phosphor-svelte/lib/TrashIcon';
  import Plus from 'phosphor-svelte/lib/PlusIcon';
  import Download from 'phosphor-svelte/lib/DownloadSimpleIcon';
  import Upload from 'phosphor-svelte/lib/UploadSimpleIcon';

  let storage = $state<StorageView | null>(null);
  let each = $state<Record<string, StorageView>>({});
  let oldCopies = $state<Record<string, OldCopiesView>>({});
  let moving = $state<{ c: Catalog; kind: LocationKind; current: string; backInside: boolean; existing: Move | null } | null>(null);
  let preview = $state<DeletePreview | null>(null);
  let storageError = $state('');
  let backups = $state<Record<string, BackupLast | null>>({});
  let backing = $state<{ c: Catalog; kind: 'backup' | 'import' } | null>(null);
  let round = $state(0);
  let name = $state('');
  let path = $state('');
  let createError = $state('');
  let creating = $state(false);
  let dialog = $state<{ kind: 'rename' | 'remove' | 'delete'; c: Catalog; value: string; error: string; busy: boolean; giveUp?: boolean } | null>(null);

  const list = $derived(catalogs.view?.catalogs ?? []);
  const damaged = $derived(damagedNotice(catalogs.view));
  // Figures of the catalog that was open before are not shown under the new one.
  const current = $derived(storage && storage.catalog.id === catalogs.view?.open ? storage : null);

  async function loadStorage() {
    try {
      storage = await api.storage();
      storageError = '';
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) storage = null;
      else storageError = reason(e);
    }
  }
  async function loadEach() {
    const found = await Promise.all(
      list.filter((c) => c.exists).map((c) => api.storageOf(c.id).then((s) => [c.id, s] as const, () => null))
    );
    each = Object.fromEntries(found.filter((f) => f !== null));
  }
  async function loadBackups() {
    const found = await Promise.all(
      list.map((c) => api.backupStatus(c.id).then((s) => [c.id, s.last] as const, () => null))
    );
    backups = Object.fromEntries(found.filter((f) => f !== null));
  }
  async function refresh() {
    await loadCatalogs();
    await Promise.all([loadStorage(), loadEach(), loadBackups()]);
    round += 1;
  }
  // Which catalogs there are, and which are moving: their rows are asked for again with them.
  const shown = $derived(list.map((c) => `${c.id}:${c.path}:${c.exists}:${moveMark(c.move)}`).join('|'));
  $effect(() => {
    void shown;
    void untrack(loadEach);
    void untrack(loadBackups);
  });
  function change(c: Catalog, kind: LocationKind, row: Location) {
    moving = { c, kind, current: row.path, backInside: kind !== 'catalog' && !row.default, existing: null };
  }
  function openMove(c: Catalog, move: Move) {
    moving = { c, kind: move.kind, current: move.source, backInside: false, existing: move };
  }
  onMount(() => void loadCatalogs());
  $effect(() => {
    void catalogs.generation;
    void loadStorage();
  });
  $effect(() => {
    void round;
    // A catalog no longer listed is not waited for.
    const places = list.flatMap((c) => (each[c.id] && oldCopies[c.id] ? [oldCopies[c.id]] : []));
    if (!stillMeasuring(catalogs.view, current, Object.values(each), places)) return;
    const t = setTimeout(refresh, 3000);
    return () => clearTimeout(t);
  });

  let adding = $state('');
  let addError = $state('');
  async function addFound(folder: string) {
    adding = folder;
    addError = '';
    try {
      await api.createCatalog(folderName(folder), folder, true);
      await refresh();
    } catch (err) {
      addError = reason(err);
    } finally {
      adding = '';
    }
  }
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
    preview = null;
    if (kind === 'delete') {
      api.deletePreview(c.id).then(
        (p) => (preview = p),
        (e) => dialog && (dialog.error = reason(e))
      );
    }
  }
  async function submit(e: Event) {
    e.preventDefault();
    const d = dialog;
    if (!d) return;
    d.busy = true;
    d.error = '';
    try {
      if (d.kind === 'rename') await api.renameCatalog(d.c.id, d.value.trim());
      else await api.removeCatalog(d.c.id, d.kind === 'delete' ? d.value : undefined, d.giveUp);
      dialog = null;
      await refresh();
    } catch (err) {
      d.error = reason(err);
      // A half-finished move is given up only at a second press, after the reason is read.
      d.giveUp = d.kind === 'remove' && asksToGiveUp(d.error);
      d.busy = false;
    }
  }
  const blocked = $derived(
    !dialog || dialog.busy || (dialog.kind === 'rename' && !dialog.value.trim()) || (dialog.kind === 'delete' && (!preview || !!preview.protected?.length || dialog.value !== dialog.c.name))
  );
</script>

{#snippet copyable(text: string)}
  <div class="copyable" data-copyscope><span class="mono path" data-copy>{text}</span><CopyButton {text} /></div>
{/snippet}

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

  {#if damaged}
    <div class="damaged">
      <Banner tone="warn">
        <p>{damaged.text}</p>
        <p>The damaged file is kept at:</p>
        {@render copyable(damaged.kept)}
        {#if damaged.found.length}
          <p>Found beside it and not added:</p>
          <ul class="found" aria-label="Folders found and not added">
            {#each damaged.found as folder (folder)}
              <li>
                {@render copyable(folder)}
                <button class="btn small" type="button" aria-label="Add {folderName(folder)}" disabled={!!adding} onclick={() => addFound(folder)}><Icon of={Plus} />Add</button>
              </li>
            {/each}
          </ul>
          <p>{FOUND_NAME_NOTE}</p>
          {#if addError}<p class="err" role="alert">The catalog was not added: {addError}</p>{/if}
        {/if}
      </Banner>
    </div>
  {/if}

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
          {#if c.move}
            <p class="interrupted" role="status">
              <Icon of={Warning} />{moveMark(c.move) === 'moving' ? 'This catalog is moving.' : 'A move of this catalog was interrupted.'}
              <button class="btn" onclick={() => openMove(c, c.move!)}>{c.move.running ? 'Show the move' : 'Resume or discard…'}</button>
            </p>
          {/if}
          {#if each[c.id]}
            <StorageRows storage={each[c.id]} onchange={(kind, row) => change(c, kind, row)} onrefresh={refresh} onoldcopies={(got) => (oldCopies[c.id] = got)} />
          {/if}
          {#if c.exists}
            <div class="acts backup">
              <button class="btn" onclick={() => (backing = { c, kind: 'backup' })}><Icon of={Download} />Back up this catalog</button>
              <button class="btn" onclick={() => (backing = { c, kind: 'import' })}><Icon of={Upload} />Import a backup</button>
              {#if c.id in backups}<span class="faint">{lastWords(backups[c.id])}</span>{/if}
            </div>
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
    <div class="box home">
      <span class="glyph"><Icon of={House} size={20} /></span>
      <div class="body">
        <p class="head"><b>Studio home</b>{@render size(current.home.bytes)}</p>
        <p class="mono path">{current.home.path}</p>
        {#if current.home.disk}<p class="facts">{@render disk(current.home.disk)}</p>{/if}
      </div>
    </div>
  {/if}
</section>

{#if moving}
  <MoveDialog
    catalog={moving.c}
    kind={moving.kind}
    current={moving.current}
    backInside={moving.backInside}
    existing={moving.existing}
    onclose={() => {
      moving = null;
      void refresh();
    }}
  />
{/if}

{#if backing}
  <BackupDialog
    catalog={backing.c}
    kind={backing.kind}
    onclose={() => {
      backing = null;
      void refresh();
    }}
  />
{/if}

{#if dialog}
  <dialog {@attach (d: HTMLDialogElement) => d.showModal()} onclose={() => (dialog = null)} aria-labelledby="catalog-dialog">
    <form onsubmit={submit}>
      <h3 id="catalog-dialog">{dialog.kind === 'rename' ? 'Rename the catalog' : dialog.kind === 'remove' ? 'Remove from the list' : 'Delete its files'}</h3>
      {#if dialog.kind === 'rename'}
        <label class="field">New name<input class="input" required bind:value={dialog.value} /></label>
      {:else if dialog.kind === 'remove'}
        <p>Remove <b>{dialog.c.name}</b> from the list? Its folder and everything in it stays where it is.</p>
      {:else}
        <p>Delete <b>{dialog.c.name}</b> with every project in it? This cannot be undone.</p>
        {#if preview?.protected?.length}
          <p class="err" role="alert">Protected projects in this catalog: {preview.protected.join(', ')}. {PROTECTED_HINT}.</p>
        {/if}
        {#if preview}
          <ul class="going" aria-label="Folders that are deleted">
            {#each preview.folders as f (f.path)}
              <li><span class="mono path">{f.path}</span><span class="mono">{f.state === 'missing' ? 'not there' : f.bytes === null ? '' : formatBytes(f.bytes)}</span></li>
            {/each}
          </ul>
          {#if preview.left_behind.length}
            <p>Left where they are:</p>
            <ul class="going">
              {#each preview.left_behind as f (f.path)}<li><span class="mono path">{f.path}</span><span class="faint">{f.why}</span></li>{/each}
            </ul>
          {/if}
        {:else if !dialog.error}
          <p class="note" role="status">Listing its folders…</p>
        {/if}
        <label class="field">Type “{dialog.c.name}” to confirm<input class="input" required autocomplete="off" bind:value={dialog.value} /></label>
      {/if}
      {#if dialog.error}<p class="err" role="alert">{dialog.error}</p>{/if}
      <div class="acts end">
        <button class="btn" type="button" onclick={() => (dialog = null)}>Cancel</button>
        <button class={['btn', dialog.kind === 'delete' ? 'danger' : 'primary']} type="submit" disabled={blocked}>
          {dialog.kind === 'rename' ? 'Rename' : dialog.kind === 'remove' ? (dialog.giveUp ? 'Give up the move and remove' : 'Remove') : 'Delete the files'}
        </button>
      </div>
    </form>
  </dialog>
{/if}

<style>
  section { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); scroll-margin-top: var(--sp-4); }
  h2 { font-size: var(--fs-xl); }
  .found li { display: flex; flex-wrap: wrap; gap: var(--sp-2); align-items: center; }
  h3 { font-size: var(--fs-lg); overflow-wrap: anywhere; }
  .damaged { overflow-wrap: anywhere; }
  .copyable { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-3); padding: var(--sp-1) 0; }
  .btn, .input { height: 36px; }
  .btn.danger { color: var(--error-ink); }
  ul { list-style: none; margin: 0; padding: 0; }
  .list { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); }
  .card, .box { padding: var(--sp-4); background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); min-width: 0; }
  .card { display: flex; gap: var(--sp-3); align-items: flex-start; }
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
  .interrupted { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-3); color: var(--warn-ink); }
  .going { display: grid; gap: var(--sp-2); max-height: 12rem; overflow: auto; }
  .going li { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: var(--sp-3); overflow-wrap: anywhere; }
  .acts { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
  .acts.end { justify-content: flex-end; }
  .acts.backup { align-items: center; }
  .new { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 2fr) auto; gap: var(--sp-2); align-items: end; }
  .new h3, .wide { grid-column: 1 / -1; }
  .home { display: flex; gap: var(--sp-3); align-items: flex-start; }
  dialog { width: min(440px, calc(100vw - 32px)); padding: var(--sp-4); background: var(--bg-panel); color: var(--text); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop); }
  dialog::backdrop { background: var(--scrim); }
  dialog form { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); }
  dialog p { overflow-wrap: anywhere; }
  @media (max-width: 600px) { .new { grid-template-columns: minmax(0, 1fr); } }
</style>
