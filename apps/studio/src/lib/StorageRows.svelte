<script lang="ts">
  // A catalog's four locations and the staging nothing came of (ADR-0006).
  import { api, type Forgotten, type Location, type LocationKind, type Returned, type StorageView } from './api.ts';
  import { formatBytes, reason, usedShare } from './catalogs.ts';
  import { actionFor, broughtText, clearable, clearExpiredText, expired, forgetText, forgottenText, KINDS, kindLabel, returnedText, roomText, stagingText, totalText, whereText, type OldCopiesView } from './storage.ts';
  import Icon from './Icon.svelte';
  import OldCopies from './OldCopies.svelte';
  import Archive from 'phosphor-svelte/lib/ArchiveIcon';
  import Broom from 'phosphor-svelte/lib/BroomIcon';
  import Cube from 'phosphor-svelte/lib/CubeIcon';
  import Images from 'phosphor-svelte/lib/ImagesIcon';
  import Lightning from 'phosphor-svelte/lib/LightningIcon';
  import Pencil from 'phosphor-svelte/lib/PencilSimpleIcon';
  import Check from 'phosphor-svelte/lib/CheckIcon';
  import Warning from 'phosphor-svelte/lib/WarningIcon';

  let {
    storage,
    onchange,
    onrefresh,
    onoldcopies
  }: {
    storage: StorageView;
    onchange: (kind: LocationKind, row: Location) => void;
    onrefresh: () => Promise<void>;
    onoldcopies: (got: OldCopiesView) => void;
  } = $props();

  const icons = { catalog: Archive, originals: Images, results: Cube, caches: Lightning };
  const catalog = $derived(storage.catalog);
  const items = $derived(catalog.staging?.items ?? []);
  const returned = $derived(catalog.forgotten ?? []);
  let confirming = $state<
    | { kind: 'adopt'; row: Location; of: LocationKind }
    | { kind: 'clear'; ids: string[] }
    | { kind: 'forget'; of: LocationKind; said: Forgotten }
    | null
  >(null);
  let typed = $state('');
  let told = $state('');
  let error = $state('');
  let busy = $state(false);

  async function finish(id: string, aside = false) {
    busy = true;
    error = '';
    try {
      await (aside ? api.putAsideStaging(catalog.id, id) : api.finishStaging(catalog.id, id));
      await onrefresh();
    } catch (e) {
      error = reason(e);
    } finally {
      busy = false;
    }
  }

  async function askForget(of: LocationKind) {
    error = '';
    typed = '';
    try {
      confirming = { kind: 'forget', of, said: await api.forgetCheck(catalog.id, of) };
    } catch (e) {
      error = reason(e);
    }
  }

  async function takeBack(r: Returned, leave = false) {
    busy = true;
    error = '';
    told = '';
    try {
      if (leave) await api.leaveForgotten(catalog.id, r.id);
      else told = broughtText(await api.bringBack(catalog.id, r.id));
      await onrefresh();
    } catch (e) {
      error = reason(e);
    } finally {
      busy = false;
    }
  }

  async function confirm() {
    const c = confirming;
    if (!c) return;
    busy = true;
    error = '';
    try {
      if (c.kind === 'adopt') await api.adoptLocation(catalog.id, c.of, c.row.owner ?? '');
      else if (c.kind === 'forget') await api.forgetLocation(catalog.id, c.of, typed);
      else await api.clearStaging(catalog.id, c.ids);
      confirming = null;
      await onrefresh();
    } catch (e) {
      error = reason(e);
    } finally {
      busy = false;
    }
  }
  const clearing = $derived(confirming?.kind === 'clear' ? items.filter((i) => confirming?.kind === 'clear' && confirming.ids.includes(i.id)) : []);
</script>

{#if catalog.locations}
  <ul class="rows" aria-label="Where {catalog.name} is kept">
    {#each KINDS as k (k.id)}
      {const row = $derived(catalog.locations![k.id])}
      {const action = $derived(actionFor(row, k.id))}
      <li>
        <span class="kind"><Icon of={icons[k.id]} />{k.label}</span>
        <div class="at">
          <p class="mono path">{row.path}{#if row.default && k.id !== 'catalog'}<span class="faint"> · inside each project</span>{/if}</p>
          <p class={['where', row.state !== 'ok' && 'warn']}>
            {#if row.state !== 'ok'}<Icon of={Warning} />{/if}
            <span>{whereText(row)}</span>
          </p>
          {#if row.disk}
            <p class="room">
              <span class={['meter', usedShare(row.disk) > 0.9 && 'low']} aria-hidden="true"><i style:width="{usedShare(row.disk) * 100}%"></i></span>
              <span>{roomText(row.disk)}</span>
            </p>
          {/if}
        </div>
        <span class="size mono">{#if row.bytes !== null}holds {formatBytes(row.bytes)}{:else if row.state !== 'missing'}<span class="faint">measuring…</span>{/if}</span>
        <span class="act">
          {#if action === 'change'}
            <button class="btn" aria-label="Change where {k.label.toLowerCase()} is" onclick={() => onchange(k.id, row)}><Icon of={Pencil} />Change…</button>
          {:else if action === 'confirm'}
            <button class="btn" onclick={() => ((error = ''), (confirming = { kind: 'adopt', row, of: k.id }))}><Icon of={Check} />Confirm it is this catalog…</button>
          {:else if action === 'forget'}
            <button class="btn" aria-label="Stop using the {k.label.toLowerCase()} folder" onclick={() => askForget(k.id)}>Stop using this folder…</button>
          {/if}
        </span>
      </li>
    {/each}
  </ul>
  <p class="note">The catalog's databases, and the results, stay on a local disk.</p>
  {#each returned as r (r.id)}
    <div class="returned">
      <p><b>{kindLabel(r.kind)}.</b> {returnedText(r)}.</p>
      <span class="two">
        {#if r.files}<button class="btn" disabled={busy} onclick={() => takeBack(r)}>Bring them back</button>{/if}
        <button class="btn" disabled={busy} title="Stop listing them; the files stay on that disk" onclick={() => takeBack(r, true)}>Leave them</button>
      </span>
    </div>
  {/each}
  {#if catalog.forgotten_state}
    <p class={['returned', catalog.forgotten_state === 'unreachable' ? 'warn where' : 'faint']} role="status">
      {#if catalog.forgotten_state === 'unreachable'}<Icon of={Warning} />{/if}{forgottenText(catalog.forgotten_state)}
    </p>
  {/if}
  {#if told}<p class="note" role="status">{told}</p>{/if}
  {#if error && !confirming && !items.length}<p class="err" role="alert">{error}</p>{/if}
  <OldCopies {catalog} at={storage} onanswer={onoldcopies} />
{/if}

{#if items.length}
  <div class="staging">
    <div class="head">
      <b>Left over</b>
      <span>{totalText(items)}</span>
      {#if expired(items).length}
        <button class="btn first" onclick={() => ((error = ''), (confirming = { kind: 'clear', ids: expired(items).map((i) => i.id) }))}><Icon of={Broom} />{clearExpiredText(items)}…</button>
      {/if}
      {#if clearable(items).length}
        <button class="btn" onclick={() => ((error = ''), (confirming = { kind: 'clear', ids: clearable(items).map((i) => i.id) }))}><Icon of={Broom} />Clear all…</button>
      {/if}
    </div>
    <ul>
      {#each items as i (i.id)}
        <li>
          <span class="what"><span>{stagingText(i)}</span><span class="mono faint">{i.name}</span></span>
          <span class="mono">{formatBytes(i.bytes)}</span>
          <span class="mono faint">{new Date(i.at).toLocaleDateString()}</span>
          {#if i.kind === 'pending'}
            <span class="two">
              <button class="btn" aria-label="Finish importing {i.name}" disabled={busy} onclick={() => finish(i.id)}>Finish importing</button>
              <button class="btn" aria-label="Put aside {i.name}" title="Import nothing more; keep the files with those that could not be read" disabled={busy} onclick={() => finish(i.id, true)}>Put aside</button>
            </span>
          {:else}
            <button class="btn" aria-label="Clear {i.name}" onclick={() => ((error = ''), (confirming = { kind: 'clear', ids: [i.id] }))}>Clear…</button>
          {/if}
        </li>
      {/each}
    </ul>
    {#if error && !confirming}<p class="err" role="alert">{error}</p>{/if}
  </div>
{/if}

{#if confirming}
  <dialog {@attach (d: HTMLDialogElement) => d.showModal()} onclose={() => (confirming = null)} aria-labelledby="storage-confirm">
    <div class="ask">
      {#if confirming.kind === 'adopt'}
        <h3 id="storage-confirm">Confirm it is this catalog</h3>
        <p>This folder belongs to a catalog that was at <span class="mono">{confirming.row.owner}</span>.</p>
        <p>Confirm only if <b>{catalog.name}</b> is that catalog, moved. A copy must not take the original's folder.</p>
      {:else if confirming.kind === 'forget'}
        <h3 id="storage-confirm">Stop using this folder</h3>
        <p>Use this only when the disk is gone for good: <span class="mono">{confirming.said.path}</span>. Nothing is moved and nothing is deleted.</p>
        {#each forgetText(confirming.said) as line}<p>{line}</p>{/each}
        {#if confirming.said.projects.length}
          <ul class="lost">
            {#each confirming.said.projects as p (p.id)}
              <li>
                <b>{p.name}</b>{p.trashed ? ' (in the trash)' : ''}:
                {p.reconstructions ? `${p.reconstructions} reconstructions` : `${p.files} files, ${formatBytes(p.bytes)}`}
                {#if p.names.length}<span class="mono faint">{p.names.slice(0, 5).join(', ')}{p.photographs > 5 ? `, and ${p.photographs - 5} more` : ''}</span>{/if}
              </li>
            {/each}
          </ul>
        {/if}
        <label><span>Type the catalog's name, <b>{catalog.name}</b></span>
          <input class="field" bind:value={typed} autocomplete="off" />
        </label>
      {:else}
        <h3 id="storage-confirm">Delete what is left over</h3>
        <p>{totalText(clearing)}. This cannot be undone.</p>
        {#if clearing.some((i) => i.kind === 'unimported' || i.kind === 'upload')}
          <p>These may be the only copies of photographs on this computer.</p>
        {/if}
      {/if}
      {#if error}<p class="err" role="alert">{error}</p>{/if}
      <div class="acts">
        <button class="btn" onclick={() => (confirming = null)}>Cancel</button>
        <button class={['btn', confirming.kind === 'adopt' ? 'primary' : 'danger']} disabled={busy || (confirming.kind === 'forget' && typed !== catalog.name)} onclick={confirm}>{confirming.kind === 'clear' ? 'Delete' : confirming.kind === 'forget' ? 'Stop using it' : 'Confirm'}</button>
      </div>
    </div>
  </dialog>
{/if}

<style>
  ul { list-style: none; margin: 0; padding: 0; }
  .rows { display: grid; border-top: 1px solid var(--border); }
  .rows li { display: grid; grid-template-columns: 8.5rem minmax(0, 1fr) 7.5rem auto; gap: var(--sp-2) var(--sp-3); align-items: start; padding: var(--sp-2) 0; border-bottom: 1px solid var(--border); }
  .kind, .where, .room { display: flex; align-items: center; gap: var(--sp-2); }
  .kind { min-height: 36px; font-weight: 500; }
  .at { display: grid; grid-template-columns: minmax(0, 1fr); gap: 2px; min-width: 0; padding-top: var(--sp-2); }
  .path { overflow-wrap: anywhere; color: var(--text-dim); }
  .where, .room { flex-wrap: wrap; font-size: var(--fs-sm); }
  .warn { color: var(--warn-ink); }
  .size { min-height: 36px; display: flex; align-items: center; justify-content: flex-end; text-align: right; }
  .act { display: flex; justify-content: flex-end; }
  .btn { height: 36px; }
  .meter { width: 96px; height: 8px; flex: none; border-radius: var(--r-pill); background: var(--bg-field); border: 1px solid var(--border-strong); overflow: hidden; }
  .meter i { display: block; height: 100%; background: var(--accent-ink); }
  .meter.low i { background: var(--warn-ink); }
  .staging { display: grid; gap: var(--sp-2); }
  .head { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-4); }
  .head .btn { margin-left: auto; }
  .head .btn.first + .btn { margin-left: 0; }
  .returned { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--sp-2) var(--sp-3); padding: var(--sp-2) 0; border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
  .returned p { min-width: 0; flex: 1 1 20rem; }
  p.returned { justify-content: flex-start; }
  .lost { display: grid; gap: var(--sp-1); max-height: 30vh; overflow: auto; }
  label { display: grid; gap: var(--sp-1); }
  .staging li { display: grid; grid-template-columns: minmax(0, 1fr) auto auto auto; gap: var(--sp-3); align-items: center; padding: var(--sp-1) 0; border-top: 1px solid var(--border); }
  .what { display: grid; min-width: 0; overflow-wrap: anywhere; }
  .two { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--sp-2); }
  dialog { width: min(440px, calc(100vw - 32px)); padding: var(--sp-4); background: var(--bg-panel); color: var(--text); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop); }
  dialog::backdrop { background: var(--scrim); }
  .ask { display: grid; gap: var(--sp-3); overflow-wrap: anywhere; }
  .acts { display: flex; justify-content: flex-end; gap: var(--sp-2); }
  .danger { color: var(--error-ink); }
  @media (max-width: 1000px) {
    .rows li { grid-template-columns: minmax(0, 1fr) auto; }
    .at { grid-column: 1 / -1; grid-row: 2; padding-top: 0; }
    .size { grid-column: 2; grid-row: 1; }
    .act { grid-column: 1 / -1; justify-content: flex-start; }
    .act:empty { display: none; }
    .staging li { grid-template-columns: minmax(0, 1fr) auto; }
  }
</style>
