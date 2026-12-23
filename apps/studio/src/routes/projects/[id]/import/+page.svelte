<script lang="ts">
  // Import (RC-05 section 9): photographs already on this computer join the project as one run.
  // The engine reads the folder itself; nothing is uploaded through the browser.
  import { onMount } from 'svelte';
  import { api } from '#lib/api.ts';
  import { projectInfo } from '#lib/projectContext.svelte.ts';
  import { clearFrame, frame } from '#lib/frame.svelte.ts';
  import { when } from '#lib/stats.ts';
  import Page from '#lib/ui/Page.svelte';
  import Panel from '#lib/ui/Panel.svelte';
  import Banner from '#lib/ui/Banner.svelte';
  import Icon from '#lib/Icon.svelte';
  import FolderOpen from 'phosphor-svelte/lib/FolderOpenIcon';

  const info = projectInfo();
  let folder = $state('');
  let error = $state('');
  let started = $state<{ run_id: string; found: number } | null>(null);

  onMount(() => clearFrame);
  $effect(() => {
    frame.crumbs = [{ label: 'Projects', href: '/' }, { label: info.name || info.id, href: `/projects/${info.id}` }, { label: 'Import' }];
  });

  const run = $derived(started ? info.detail?.runs.find((r) => r.run_id === started!.run_id) : undefined);
  const running = $derived(!!started && !run?.ended_at);
  // The catalog counts the photographs as the engine stores them: follow it until the run ends.
  $effect(() => {
    if (!running) return;
    const t = setInterval(() => void info.reload(), 1500);
    return () => clearInterval(t);
  });

  async function submit(e: Event) {
    e.preventDefault();
    error = '';
    try {
      started = await api.importFolder(info.id, folder.trim());
      await info.reload();
    } catch (err) {
      error = (err as Error).message;
    }
  }
  const runs = $derived([...(info.detail?.runs ?? [])].reverse());
</script>

<Page title="Import photographs" lede="Bring photographs already on this computer into the project. They become one run, beside the phone's captures.">
  <form class="form" onsubmit={submit}>
    <label class="field grow">Folder on this computer
      <input class="input mono" required placeholder="/home/you/Pictures/site-visit" bind:value={folder} disabled={running} />
    </label>
    <button class="btn primary" type="submit" disabled={running || !folder.trim()}><Icon of={FolderOpen} />Import</button>
  </form>
  <p class="note hint">JPEG, PNG and HEIC, up to 5,000 a folder, in name order. A photograph the project already holds is skipped.</p>

  <Banner tone="info">
    <b>The images place imported photographs, not a phone.</b> Each one's lens is read from its EXIF focal length, a guess good to a few percent; with no pose and no scale bar, the model's size is unknown. A photograph whose EXIF gives no focal length is stored but not placed.
  </Banner>

  {#if error}<Banner ondismiss={() => (error = '')}>The import did not start: {error}</Banner>{/if}

  {#if started}
    <Panel title="This import" meta={started.run_id}>
      <dl class="kv">
        <dt>Found in the folder</dt><dd>{started.found}</dd>
        <dt>Stored so far</dt><dd>{run?.photos ?? 0}</dd>
        <dt>State</dt><dd>{running ? 'importing' : 'done'}</dd>
      </dl>
      <div class="bar" aria-hidden="true"><i style:width="{Math.min(100, ((run?.photos ?? 0) / Math.max(1, started.found)) * 100)}%"></i></div>
      {#if !running}<p class="note">Fewer stored than found means some were already in the project or could not be read; the project history says how many of each.</p>{/if}
    </Panel>
  {/if}

  {#if runs.length}
    <section>
      <h3 class="subhead">Runs in this project</h3>
      <div class="runs">
        {#each runs as r (r.run_id)}
          <div class="run">
            <span class="mono">{r.run_id}</span>
            <span>{r.kind === 'capture_set' && r.device === 'import' ? 'Imported' : (r.device ?? r.kind)}</span>
            <span class="mono">{r.photos} <span class="unit">photographs</span></span>
            <span class="faint">{r.ended_at ? when(r.started_at) : 'open'}</span>
          </div>
        {/each}
      </div>
    </section>
  {/if}
</Page>

<style>
  .form { display: flex; gap: var(--sp-3); align-items: end; }
  .grow { flex: 1; min-width: 0; }
  .bar { height: 4px; border-radius: 2px; background: var(--bg-field); overflow: hidden; margin-top: var(--sp-3); }
  .bar i { display: block; height: 100%; background: var(--accent); transition: width var(--dur); }
  :global(.page > .sec) { background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); }
  .hint { margin-top: calc(var(--sp-3) * -1); }
  .bar + .note { margin-top: var(--sp-3); }
  .subhead { font-size: var(--fs-xs); letter-spacing: .08em; text-transform: uppercase; color: var(--text-faint); margin-bottom: var(--sp-2); }
  .runs { display: grid; border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-raised); }
  .run { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr); gap: var(--sp-3); padding: var(--sp-2) var(--sp-4); border-top: 1px solid var(--border); align-items: center; }
  .run:first-child { border-top: 0; }
  @media (max-width: 600px) {
    .form { flex-direction: column; align-items: stretch; }
    .run { grid-template-columns: minmax(0, 1fr) auto; }
    .run > :nth-child(2), .run > :nth-child(4) { display: none; }
  }
</style>
