<script lang="ts">
  // Add photographs and videos from the computer the browser runs on: chosen or dropped, sent to the Studio
  // a few at a time, then imported there. The send itself lives outside the page (uploads.svelte.ts).
  import { untrack } from 'svelte';
  import type { ImportAnswer } from './api.ts';
  import { addText } from './browse.ts';
  import { job, sending } from './uploads.svelte.ts';
  import { isVideo, progressOf, itemsOf, sieve, SUFFIXES, unverified, VIDEO_SUFFIXES, walkEntries, type Chosen, type Entry, type Skipped } from './uploading.ts';
  import Banner from './ui/Banner.svelte';
  import Icon from './Icon.svelte';
  import FilesIcon from 'phosphor-svelte/lib/FilesIcon';
  import FolderOpen from 'phosphor-svelte/lib/FolderOpenIcon';
  import UploadSimple from 'phosphor-svelte/lib/UploadSimpleIcon';
  import Retry from 'phosphor-svelte/lib/ArrowCounterClockwiseIcon';
  import X from 'phosphor-svelte/lib/XIcon';

  let {
    projectId,
    projectName,
    workflow,
    running,
    onadded
  }: { projectId: string; projectName: string; workflow: string; running: boolean; onadded: (answer: ImportAnswer, bringBack?: () => void) => void } = $props();

  let chosen = $state.raw<Chosen[]>([]);
  let skipped = $state.raw<Skipped[]>([]);
  let dismissed = $state(false);
  let over = $state(false);
  let asking = $state(false);
  let files = $state<HTMLInputElement>();
  let folder = $state<HTMLInputElement>();

  const sent = $derived(sending());
  const mine = $derived(sent.projectId === projectId && sent.phase !== 'done');
  const phase = $derived(mine && sent.running ? sent.phase : 'choosing');
  const items = $derived(mine && sent.running ? sent.items : itemsOf(chosen));
  const progress = $derived(progressOf(items));
  const busy = $derived(phase !== 'choosing');
  /** Another project's send: this one waits. */
  const elsewhere = $derived(sent.running && !mine);
  const error = $derived(dismissed ? '' : sent.projectId === projectId || !sent.projectId ? sent.error : '');
  const now = $derived(items.filter((i) => i.state === 'sending'));
  const failed = $derived(items.filter((i) => i.state === 'failed'));
  const LISTED = 200;
  const clips = $derived(chosen.filter((c) => isVideo(c.file.name)).length);
  const accept = [...SUFFIXES, ...VIDEO_SUFFIXES].join(',');
  const mb = (n: number) => `${(n / 1048576).toFixed(n < 10485760 ? 1 : 0)} MB`;

  // What a send that ended while the page was elsewhere, or here, added.
  $effect(() => {
    if (sent.phase !== 'done' || sent.projectId !== projectId) return;
    untrack(() => {
      const done = job.take(projectId);
      if (!done) return;
      const { answer } = done;
      const back = new Set(answer.deleted_indices ?? []);
      chosen = [];
      skipped = [];
      onadded(
        {
          found: answer.photos,
          runs: answer.runs,
          already: answer.already,
          deleted: answer.deleted,
          unreadable: answer.unreadable,
          not_imported_files: answer.not_imported_files,
          unverified: unverified(answer),
          repaired: answer.repaired,
          workflow_chosen: answer.workflow_chosen
        },
        back.size ? () => void begin(done.sent.filter((_, i) => back.has(i + 1)), false) : undefined
      );
    });
  });

  function take(list: Chosen[]) {
    dismissed = true;
    const got = sieve(list);
    chosen = got.take;
    skipped = got.skipped;
  }

  function picked(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    take([...(input.files ?? [])].map((file) => ({ file, path: file.webkitRelativePath || file.name })));
    input.value = '';
  }

  async function dropped(e: DragEvent) {
    e.preventDefault();
    over = false;
    if (busy || !e.dataTransfer) return;
    // The entries are read before anything is awaited: the drop's data does not outlive the event.
    const entries = [...e.dataTransfer.items].map((i) => i.webkitGetAsEntry?.() as Entry | null).filter((x): x is Entry => !!x);
    const loose = [...e.dataTransfer.files].map((file) => ({ file, path: file.name }));
    take(entries.length ? await walkEntries(entries) : loose);
  }

  async function begin(list: Chosen[], onlyNew: boolean) {
    dismissed = false;
    asking = false;
    await job.begin(projectId, list, { name: projectName, workflow, onlyNew });
  }

  function clear() {
    chosen = [];
    skipped = [];
    dismissed = true;
  }

  function cancel() {
    job.cancel();
    asking = false;
    clear();
  }
</script>

<div class="from">
  {#if elsewhere}
    <Banner tone="info">Photographs are being sent to “{sent.name}”. Add more here when that send ends.</Banner>
  {:else if phase === 'choosing'}
    <div
      class={['zone', over && 'over']}
      role="group"
      aria-label="Photographs and videos from this computer"
      ondragover={(e) => (e.preventDefault(), (over = true))}
      ondragleave={() => (over = false)}
      ondrop={dropped}
    >
      <p>Drop photographs, videos or folders here</p>
      <div class="pickers">
        <button type="button" class="btn" onclick={() => files?.click()}><Icon of={FilesIcon} />Choose files</button>
        <button type="button" class="btn" onclick={() => folder?.click()}><Icon of={FolderOpen} />Choose a folder</button>
      </div>
      <input type="file" multiple hidden {accept} bind:this={files} onchange={picked} />
      <input type="file" webkitdirectory hidden bind:this={folder} onchange={picked} />
    </div>
  {/if}

  {#if error}<Banner tone="err" ondismiss={() => (dismissed = true)}>{error}</Banner>{/if}

  {#if skipped.length}
    <details>
      <summary>{skipped.length} {skipped.length === 1 ? 'file' : 'files'} left out</summary>
      <ul class="names mono">
        {#each skipped.slice(0, LISTED) as s (s.path)}<li>{s.path} <span class="faint">{s.why}</span></li>{/each}
        {#if skipped.length > LISTED}<li class="faint">and {skipped.length - LISTED} more</li>{/if}
      </ul>
    </details>
  {/if}

  {#if phase === 'choosing' && chosen.length}
    <div class="row">
      <button type="button" class="btn primary" disabled={running || elsewhere} onclick={() => begin(chosen, true)}><Icon of={UploadSimple} />{addText(chosen.length - clips, true, clips)}</button>
      <button type="button" class="btn" onclick={clear}><Icon of={X} />Clear</button>
      <span class="note mono">{mb(progress.total)}</span>
    </div>
  {:else if busy}
    <div role="status">
      <p>
        {phase === 'finishing' ? 'All sent; the Studio is taking them in' : `${progress.sent} of ${items.length} sent`}
        <span class="faint mono">{mb(progress.done)} of {mb(progress.total)}</span>
      </p>
      <div class="bar" aria-hidden="true"><i style:width="{progress.share * 100}%"></i></div>
    </div>
    <ul class="files mono">
      {#each now as i (i.index)}
        <li><span>{i.name}</span><span class="bar" aria-hidden="true"><i style:width="{(i.done / Math.max(1, i.bytes)) * 100}%"></i></span></li>
      {/each}
      {#each failed.slice(0, LISTED) as i (i.index)}<li class="err"><span>{i.name}</span><span>{i.error}</span></li>{/each}
    </ul>
    <div class="row">
      {#if phase === 'stopped'}
        <button type="button" class="btn primary" onclick={() => job.retry()}><Icon of={Retry} />Try again</button>
        {#if progress.sent}<button type="button" class="btn" onclick={() => job.finish(progress.sent < items.length)}><Icon of={UploadSimple} />Add the {progress.sent} that arrived</button>{/if}
      {/if}
      {#if phase !== 'finishing'}
        {#if asking}
          <span class="note">Stop the send? What has arrived is removed.</span>
          <button type="button" class="btn" onclick={() => (asking = false)}>Keep sending</button>
          <button type="button" class="btn" onclick={cancel}><Icon of={X} />Stop</button>
        {:else}
          <button type="button" class="btn" onclick={() => (asking = true)}><Icon of={X} />Cancel</button>
        {/if}
      {/if}
    </div>
  {/if}
</div>

<style>
  .from { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); min-width: 0; }
  .zone { display: grid; justify-items: center; gap: var(--sp-3); padding: var(--sp-8) var(--sp-4); border: 1px dashed var(--border-strong); border-radius: var(--r-3); background: var(--bg-raised); text-align: center; }
  .zone.over { border-color: var(--accent); background: var(--accent-soft); }
  .pickers, .row { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-3); justify-content: inherit; }
  .bar { display: block; height: 4px; border-radius: 2px; background: var(--bg-field); overflow: hidden; margin-top: var(--sp-2); }
  .bar i { display: block; height: 100%; background: var(--accent); }
  ul { list-style: none; margin: 0; padding: 0; }
  .names { overflow-wrap: anywhere; max-height: 14rem; overflow: auto; }
  .files { max-height: 16rem; overflow: auto; overflow-wrap: anywhere; }
  .files li { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: var(--sp-3); align-items: center; }
  .files .bar { margin: 0; }
  summary { cursor: pointer; color: var(--accent-ink); width: fit-content; font-size: var(--fs-sm); }
</style>
