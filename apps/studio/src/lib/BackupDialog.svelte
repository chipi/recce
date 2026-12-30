<script lang="ts">
  // Back up a catalog as one download, or bring a backup into it (ADR-0040).
  import { onMount } from 'svelte';
  import { api, type Catalog } from './api.ts';
  import { broughtLines, endedWords, holdsWords, problemWords, sentWords, type BackupChoice, type BackupContents, type BackupLast } from './backup.ts';
  import { formatBytes, reason } from './catalogs.ts';

  let { catalog, kind, onclose }: { catalog: Catalog; kind: 'backup' | 'import'; onclose: () => void } = $props();

  let contents = $state<BackupContents | null>(null);
  let choice = $state<BackupChoice>('everything');
  let phase = $state<'ask' | 'working' | 'done'>('ask');
  let progress = $state('');
  let written = $state<BackupLast | null>(null);
  let brought = $state<string[]>([]);
  let file = $state<File | null>(null);
  let error = $state('');
  let open = true;

  onMount(() => {
    if (kind === 'backup') {
      api.backupContents(catalog.id).then(
        (c) => (contents = c),
        (e) => (error = reason(e))
      );
    }
    return () => (open = false);
  });

  async function download() {
    error = '';
    phase = 'working';
    progress = 'Writing the backup…';
    try {
      const before = (await api.backupStatus(catalog.id)).ended?.times ?? 0;
      let refused = '';
      await api.downloadBackup(catalog.id, choice, (said) => (refused = said));
      let waited = 0;
      while (open) {
        await new Promise((r) => setTimeout(r, 1000));
        const now = await api.backupStatus(catalog.id);
        if (refused) throw new Error(refused);
        if (now.running) progress = sentWords(now.running.sent, now.running.total);
        else if ((now.ended?.times ?? 0) > before) {
          if (!now.ended!.whole) throw new Error('The download did not finish. What was saved does not open; nothing was recorded as a backup.');
          written = now.last;
          phase = 'done';
          return;
        } else if (++waited > 60) throw new Error('The download did not start.');
      }
    } catch (e) {
      error = reason(e);
      phase = 'ask';
    }
  }

  async function bring() {
    if (!file) return;
    error = '';
    phase = 'working';
    try {
      brought = broughtLines(await api.importBackup(catalog.id, file));
      phase = 'done';
    } catch (e) {
      error = reason(e);
      phase = 'ask';
    }
  }

  function submit(e: Event) {
    e.preventDefault();
    void (kind === 'backup' ? download() : bring());
  }
</script>

<dialog {@attach (d: HTMLDialogElement) => d.showModal()} {onclose} aria-labelledby="backup-dialog">
  <form onsubmit={submit}>
    <h3 id="backup-dialog">{kind === 'backup' ? `Back up ${catalog.name}` : `Import a backup into ${catalog.name}`}</h3>

    {#if kind === 'backup'}
      {#if !contents}
        {#if !error}<p class="note" role="status">Counting what is in it…</p>{/if}
      {:else if phase === 'ask'}
        <p>{holdsWords(contents.projects, contents.photographs)} One file, saved where your browser saves downloads.</p>
        <fieldset>
          <legend class="visually-hidden">What the backup holds</legend>
          <label>
            <input type="radio" name="what" value="everything" bind:group={choice} />
            <span><b>Everything</b>, about <span class="mono">{formatBytes(contents.everything.bytes)}</span></span>
            <span class="note">Originals, passes, products and the projects' settings.</span>
          </label>
          <label>
            <input type="radio" name="what" value="lean" bind:group={choice} />
            <span><b>Without what can be made again</b>, about <span class="mono">{formatBytes(contents.lean.bytes)}</span></span>
            <span class="note">Originals, records, measurements and settings. Leaves out viewing copies, previews and the results of passes: a new pass makes those again.</span>
          </label>
        </fieldset>
        <p class="note">Tokens, keys, paired phones and linked servers are not in it.</p>
      {:else if phase === 'working'}
        <p role="status">{progress}</p>
        <p class="note">You can close this: the download goes on. Keep the Studio running until your browser has the file.</p>
      {:else if written}
        <p role="status">{endedWords(written)}</p>
        {#if problemWords(written)}
          <p class="warn">{problemWords(written)} The text file in the backup, READ ME.txt, names each.</p>
          <ul class="named" aria-label="Missing, damaged and left out">
            {#each written.named as line, i (i)}<li>{line}</li>{/each}
          </ul>
          {#if written.more}<p class="note">{written.more} more are named in READ ME.txt.</p>{/if}
        {/if}
      {/if}
    {:else if phase === 'ask'}
      <label class="field">Backup file (.zip)<input type="file" accept=".zip,application/zip" required onchange={(e) => (file = e.currentTarget.files?.[0] ?? null)} /></label>
      <p class="note">Choose the file as it was saved; do not unpack it. A project that this catalog already has is left as it is.</p>
    {:else if phase === 'working'}
      <p role="status">Reading the backup…</p>
      <p class="note">A large one takes a long time. Keep this page open.</p>
    {:else}
      <ul class="named" role="status">
        {#each brought as line (line)}<li>{line}</li>{/each}
      </ul>
    {/if}

    {#if error}<p class="err" role="alert">{error}</p>{/if}
    <div class="acts">
      <button class="btn" type="button" onclick={onclose}>{phase === 'ask' ? 'Cancel' : 'Close'}</button>
      {#if phase === 'ask'}
        <button class="btn primary" type="submit" disabled={kind === 'backup' ? !contents : !file}>{kind === 'backup' ? 'Download the backup' : 'Import'}</button>
      {/if}
    </div>
  </form>
</dialog>

<style>
  dialog { width: min(480px, calc(100vw - 32px)); padding: var(--sp-4); background: var(--bg-panel); color: var(--text); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop); }
  dialog::backdrop { background: var(--scrim); }
  form { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); }
  h3 { font-size: var(--fs-lg); overflow-wrap: anywhere; }
  p, li { overflow-wrap: anywhere; }
  fieldset { border: 0; margin: 0; padding: 0; display: grid; gap: var(--sp-3); min-width: 0; }
  fieldset label { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: var(--sp-1) var(--sp-2); align-items: baseline; padding: var(--sp-3); border: 1px solid var(--border); border-radius: var(--r-2); cursor: pointer; }
  fieldset label:has(input:checked) { border-color: var(--accent); background: var(--accent-soft); }
  fieldset .note { grid-column: 2; }
  .visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .named { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-1); max-height: 12rem; overflow: auto; }
  .warn { color: var(--warn-ink); }
  .btn { height: 36px; }
  .acts { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--sp-2); }
</style>
