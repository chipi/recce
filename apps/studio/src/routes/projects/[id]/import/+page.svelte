<script lang="ts">
  // Add photographs (RC-05 sections 8 and 9): from the Studio's own computer, where the engine
  // reads them itself, or from the browser's, which sends them. One run for each capture session.
  import { onMount } from 'svelte';
  import { api, type ImportAnswer, type ImportRun, type WorkflowSummary } from '#lib/api.ts';
  import type { InventoryCounts } from '#lib/inventory.ts';
  import InventoryLine from '#lib/InventoryLine.svelte';
  import { runsNote, whyRun, readingVideo, sumImports } from '#lib/importing.ts';
  import VideoResult from '#lib/VideoResult.svelte';
  import StrayNote from '#lib/StrayNote.svelte';
  import Icon from '#lib/Icon.svelte';
  import StopIcon from 'phosphor-svelte/lib/StopIcon';
  import ImportResult from '#lib/ImportResult.svelte';
  import { projectInfo } from '#lib/projectContext.svelte.ts';
  import { clearFrame, frame } from '#lib/frame.svelte.ts';
  import { when } from '#lib/stats.ts';
  import Page from '#lib/ui/Page.svelte';
  import Panel from '#lib/ui/Panel.svelte';
  import Banner from '#lib/ui/Banner.svelte';
  import Segmented from '#lib/ui/Segmented.svelte';
  import FolderBrowser from '#lib/FolderBrowser.svelte';
  import FromThisComputer from '#lib/FromThisComputer.svelte';
  import { chosenLine, FROM_PHOTOGRAPHS } from '#lib/workflows.ts';
  import SkippedLine from '#lib/SkippedLine.svelte';
  import SetAside from '#lib/SetAside.svelte';

  const info = projectInfo();
  // null until a person chooses, or the Studio says where the browser is.
  let source = $state<'studio' | 'here' | null>(null);
  let local = $state<boolean | null>(null);
  const shownSource = $derived(source ?? (local === false ? 'here' : 'studio'));
  let bringBack = $state<(() => void) | undefined>();
  let error = $state('');
  let started = $state<ImportAnswer | null>(null);
  let workflows = $state<WorkflowSummary[]>([]);
  // Empty: this import follows the project's workflow.
  let workflow = $state('');

  onMount(() => {
    api.workflows().then((l) => (workflows = l.workflows), (e) => (error = `The workflows did not load: ${(e as Error).message}`));
    return clearFrame;
  });
  $effect(() => {
    frame.crumbs = [{ label: 'Projects', href: '/' }, { label: info.name || info.id, href: `/projects/${info.id}` }, { label: 'Add photographs' }];
  });

  // Each run this import made, as the engine's catalog now holds it.
  const made = $derived(
    (started?.runs ?? []).map((r) => ({ ...r, row: info.detail?.runs.find((x) => x.run_id === r.run_id) }))
  );
  const why = $derived(made.map((r, i) => (r.video ? '' : whyRun(r, made[i - 1]))));
  const running = $derived(!!started && made.some((r) => !r.row?.ended_at));
  const stored = $derived(made.reduce((n, r) => n + (r.row?.photos ?? 0), 0));
  // A video's frames are counted only once they are taken: its run says how many.
  const found = $derived(made.reduce((n, r) => n + (r.video ? (r.row?.import?.found ?? 0) : r.found), 0));
  const videos = $derived(made.flatMap((r) => (r.row?.import?.video ? [r.row.import.video] : [])));
  let stopping = $state(false);
  async function stop() {
    stopping = true;
    try {
      await api.cancelImport(info.id);
    } catch (err) {
      stopping = false;
      error = `The video was not stopped: ${(err as Error).message}`;
    }
  }
  // The answer says what was left out at once; the runs say the rest as each one ends.
  const result = $derived.by(() => {
    const sum = sumImports(made.flatMap((r) => r.row?.import ?? []));
    const left = { not_imported: started?.not_imported, unreadable_folders: started?.unreadable_folders };
    return running ? { found: sum.found, ...left } : { ...sum, ...left };
  });
  const shownAbove = $derived(new Set(started?.runs.map((r) => r.run_id)));
  const stamp = (t: string) => t.replace('T', ' ').slice(0, 16);
  const span = (r: ImportRun) =>
    r.undated ? 'No capture time' : r.captured ? `${stamp(r.captured.from)} to ${stamp(r.captured.to)}` : '';
  // The catalog counts the photographs as the engine stores them: follow it until the run ends.
  $effect(() => {
    if (!running) return;
    const t = setInterval(() => void info.reload(), 1500);
    return () => clearInterval(t);
  });

  async function added(answer: ImportAnswer, again?: () => void) {
    stopping = false;
    started = answer;
    bringBack = again && (() => ((bringBack = undefined), again()));
    await info.reload();
  }
  const runs = $derived([...(info.detail?.runs ?? [])].reverse());

  // What arrived whole, asked once for each run and again when it ends.
  let inventories = $state<Record<string, InventoryCounts>>({});
  const askedFor = new Set<string>();
  $effect(() => {
    const todo = runs.filter((r) => !askedFor.has(`${r.run_id}:${r.ended_at}`));
    for (const r of todo) askedFor.add(`${r.run_id}:${r.ended_at}`);
    void (async () => {
      for (const r of todo) {
        // A Studio without the route shows nothing.
        await api.runInventory(info.id, r.run_id).then((i) => (inventories[r.run_id] = i), () => undefined);
      }
    })();
  });
</script>

<Page title="Add photographs" lede="Bring photographs into the project from a card, a disk or a folder. A gap of half an hour between shots starts a new run, beside the phone's captures.">
  <div class="choices">
    <Segmented
      label="Where the photographs are"
      options={[{ id: 'studio', label: "On the Studio's computer" }, { id: 'here', label: 'On this computer' }]}
      value={shownSource}
      onchange={(id) => (source = id as 'studio' | 'here')}
    />
    {#if workflows.length}
      <label class="field">Workflow
        <select class="input" bind:value={workflow}>
          <option value="">Follows the project{info.detail?.workflow ? ` (${info.detail.workflow.name})` : info.detail?.workflow === null ? ` (${FROM_PHOTOGRAPHS.toLowerCase()})` : ''}</option>
          {#each workflows as w (w.id)}<option value={w.id}>{w.name}</option>{/each}
        </select>
      </label>
    {/if}
  </div>
  <div hidden={shownSource !== 'studio'}>
    <FolderBrowser projectId={info.id} {workflow} {running} active={shownSource === 'studio'} onlocal={(l) => (local = l)} onadded={added} />
  </div>
  <div hidden={shownSource !== 'here'}>
    <FromThisComputer projectId={info.id} projectName={info.name || info.id} {workflow} {running} onadded={added} />
  </div>
  <p class="note hint">JPEG, PNG, HEIC and RAW, up to 50,000 at a time, and videos (MP4, MOV, M4V, MKV, AVI) up to 8 GB and 2 hours each: sharp frames of a video become photographs. A photograph or video the project already holds is skipped, and one deleted from it stays out. A phone over USB is not read; pair it instead.</p>

  <Banner tone="info">
    <b>The images place imported photographs, not a phone.</b> Each one's lens is read from its EXIF focal length, a first guess; with no pose and no scale bar, the model's size is unknown. A photograph whose EXIF gives no focal length, as a video's frames, is not placed in the live view; a full pass estimates its camera from the pictures.
  </Banner>

  {#if error}<Banner tone="warn" ondismiss={() => (error = '')}>{error}</Banner>{/if}

  {#if started}
    <SkippedLine
      already={started.already}
      deleted={started.deleted}
      unreadable={started.runs.length ? 0 : started.unreadable}
      files={started.not_imported_files}
      unverified={started.unverified}
      repaired={started.repaired}
      others={started.not_supported}
      othersCount={started.not_supported_count}
      onbringback={bringBack}
    />
  {/if}
  {#if started?.workflow_chosen}
    <p class="note">{chosenLine(started.workflow_chosen)} To change it, open the project's menu on <a href="/">Projects</a> and choose Workflow.</p>
  {/if}
  {#if started && !started.runs.length}
    <Banner tone="info">Nothing new to add.</Banner>
  {:else if started}
    <Panel title="This import" meta={found + ' found'}>
      <dl class="kv">
        <dt>Runs made</dt><dd>{made.length}</dd>
        <dt>Stored so far</dt><dd>{stored}</dd>
        <dt>State</dt><dd>{running ? 'importing' : 'done'}</dd>
      </dl>
      <div class="bar" aria-hidden="true"><i style:width="{Math.min(100, (stored / Math.max(1, found)) * 100)}%"></i></div>
      {#each videos as v, i (i)}<div class="made"><VideoResult video={v} /></div>{/each}
      {#if running && readingVideo(made.map((r) => r.row?.import))}
        <div class="made"><button type="button" class="btn" disabled={stopping} onclick={stop}><Icon of={StopIcon} />{stopping ? 'Stopping' : 'Stop reading video'}</button></div>
      {/if}
      <div class="made"><ImportResult counts={result} message={started.message} /></div>
      <div class="runs made">
        {#each made as r, i (r.run_id)}
          <div class="run">
            <span class="mono">{r.run_id}</span>
            <span>{r.video ?? span(r)}</span>
            <span class="mono">{r.row?.photos ?? 0} <span class="unit">of {r.video ? r.row?.import?.found || (r.row?.ended_at ? 0 : '?') : r.found}</span></span>
            <span class="faint">{r.row?.ended_at ? 'done' : 'importing'}</span>
            {#if why[i]}<p class="wide note">{why[i]}</p>{/if}
          </div>
        {/each}
      </div>
      {#if runsNote(made)}<p class="note made">{runsNote(made)}</p>{/if}
    </Panel>
  {/if}

  {#if !running}<StrayNote project={info.id} strays={info.detail?.strays} onchange={() => info.reload()} />{/if}

  <SetAside projectId={info.id} locked={!!info.detail?.protected} changed={`${running}:${runs.length}`} />

  {#if runs.length}
    <section>
      <h3 class="subhead">Runs in this project</h3>
      {#if runsNote(runs)}<p class="note">{runsNote(runs)}</p>{/if}
      <div class="runs">
        {#each runs as r (r.run_id)}
          <div class="run">
            <span class="mono">{r.run_id}</span>
            <span>{r.kind === 'capture_set' && r.device === 'import' ? 'Imported' : (r.device ?? r.kind)}</span>
            <span class="mono">{r.photos} <span class="unit">photographs</span></span>
            <span class="faint">{r.ended_at ? when(r.started_at) : 'open'}</span>
            {#if r.import?.video && !shownAbove.has(r.run_id)}<div class="wide"><VideoResult video={r.import.video} /></div>{/if}
            {#if r.import?.stored !== undefined && !shownAbove.has(r.run_id)}<div class="wide"><ImportResult counts={r.import} /></div>{/if}
            {#if inventories[r.run_id]?.declared}<div class="wide"><InventoryLine counts={inventories[r.run_id]} /></div>{/if}
          </div>
        {/each}
      </div>
    </section>
  {/if}
</Page>

<style>
  .choices { display: flex; flex-wrap: wrap; gap: var(--sp-3); align-items: end; justify-content: space-between; }
  .bar { height: 4px; border-radius: 2px; background: var(--bg-field); overflow: hidden; margin-top: var(--sp-3); }
  .bar i { display: block; height: 100%; background: var(--accent); transition: width var(--dur); }
  :global(.page > .sec) { background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); }
  .hint { margin-top: calc(var(--sp-3) * -1); }
  .subhead { font-size: var(--fs-xs); letter-spacing: .08em; text-transform: uppercase; color: var(--text-faint); margin-bottom: var(--sp-2); }
  .made { margin-top: var(--sp-3); }
  .runs { display: grid; border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-raised); }
  .run { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr); gap: var(--sp-3); padding: var(--sp-2) var(--sp-4); border-top: 1px solid var(--border); align-items: center; }
  .run:first-child { border-top: 0; }
  .run > span { min-width: 0; overflow-wrap: anywhere; }
  .wide { grid-column: 1 / -1; min-width: 0; }
  @media (max-width: 600px) {
    .choices { flex-direction: column; align-items: stretch; }
    .run { grid-template-columns: minmax(0, 1fr) auto; }
    .run > :nth-child(2), .run > :nth-child(4) { display: none; }
  }
</style>
