<script lang="ts">
  // Add photographs and videos from the computer the browser runs on: chosen or dropped, sent to the Studio
  // a few at a time, then imported there.
  import { onMount } from 'svelte';
  import { api, type ImportAnswer } from './api.ts';
  import { plain } from './errors.ts';
  import { addText } from './browse.ts';
  import { fileHasher, isVideo, itemsOf, progressOf, retrying, sendAll, sieve, SUFFIXES, unverified, VIDEO_SUFFIXES, walkEntries, type Chosen, type Entry, type Item, type Skipped } from './uploading.ts';
  import Banner from './ui/Banner.svelte';
  import Icon from './Icon.svelte';
  import FilesIcon from 'phosphor-svelte/lib/FilesIcon';
  import FolderOpen from 'phosphor-svelte/lib/FolderOpenIcon';
  import UploadSimple from 'phosphor-svelte/lib/UploadSimpleIcon';
  import Retry from 'phosphor-svelte/lib/ArrowCounterClockwiseIcon';
  import X from 'phosphor-svelte/lib/XIcon';

  let {
    projectId,
    workflow,
    running,
    onadded
  }: { projectId: string; workflow: string; running: boolean; onadded: (answer: ImportAnswer, bringBack?: () => void) => void } = $props();

  let chosen = $state.raw<Chosen[]>([]);
  let skipped = $state.raw<Skipped[]>([]);
  let items = $state<Item[]>([]);
  let phase = $state<'choosing' | 'sending' | 'stopped' | 'finishing'>('choosing');
  let error = $state('');
  let over = $state(false);
  let files = $state<HTMLInputElement>();
  let folder = $state<HTMLInputElement>();
  let upload = '';
  let onlyNew = true;
  let abort = new AbortController();
  const sha256 = fileHasher(globalThis.crypto?.subtle);

  const progress = $derived(progressOf(items));
  const busy = $derived(phase !== 'choosing');
  const now = $derived(items.filter((i) => i.state === 'sending'));
  const failed = $derived(items.filter((i) => i.state === 'failed'));
  const LISTED = 200;
  const clips = $derived(chosen.filter((c) => isVideo(c.file.name)).length);
  const accept = [...SUFFIXES, ...VIDEO_SUFFIXES].join(',');
  const mb = (n: number) => `${(n / 1048576).toFixed(n < 10485760 ? 1 : 0)} MB`;

  function take(list: Chosen[]) {
    error = '';
    const got = sieve(list);
    chosen = got.take;
    skipped = got.skipped;
    items = itemsOf(chosen);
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

  async function send() {
    const mine = abort;
    const id = upload;
    phase = 'sending';
    error = '';
    const outcome = await sendAll(items, {
      cancelled: () => mine.signal.aborted,
      send: async (item, sent) => {
        const { file } = chosen[item.index - 1];
        await api.sendUpload(projectId, id, file, item.name, item.index, await sha256(file), sent, mine.signal);
      }
    });
    if (mine.signal.aborted) return;
    if (outcome === 'sent') return finish(false);
    phase = 'stopped';
    if (outcome === 'full') error = "The Studio's disk is full. Free some space, then try again.";
  }

  async function finish(partial: boolean) {
    const mine = abort;
    phase = 'finishing';
    error = '';
    try {
      // 503 is another import of this project still running: it ends by itself.
      const answer = await retrying(() => api.finishUpload(projectId, upload, partial, onlyNew), { tries: 60, cancelled: () => mine.signal.aborted });
      const sent = chosen;
      const back = new Set(answer.deleted_indices ?? []);
      upload = '';
      clear();
      onadded(
        {
          found: answer.photos,
          runs: answer.runs,
          already: answer.already,
          deleted: answer.deleted,
          unreadable: answer.unreadable,
          not_imported_files: answer.not_imported_files,
          unverified: unverified(answer),
          repaired: answer.repaired
        },
        back.size ? () => void begin(sent.filter((_, i) => back.has(i + 1)), false) : undefined
      );
    } catch (err) {
      if (mine.signal.aborted) return;
      phase = 'stopped';
      error = plain(err);
    }
  }

  async function begin(list: Chosen[], leaveOut: boolean) {
    if (busy || !list.length) return;
    chosen = list;
    items = itemsOf(list);
    onlyNew = leaveOut;
    abort = new AbortController();
    phase = 'sending';
    error = '';
    try {
      upload = (
        await api.startUpload(projectId, {
          device: 'Browser',
          workflow: workflow ? { id: workflow } : undefined,
          items: items.map(({ index, name, bytes }) => ({ index, name, bytes }))
        })
      ).run_id;
    } catch (err) {
      phase = 'choosing';
      error = plain(err);
      return;
    }
    await send();
  }

  function clear() {
    phase = 'choosing';
    chosen = [];
    items = [];
    skipped = [];
  }

  function drop_upload() {
    abort.abort();
    // Frees what was staged; an upload already gone needs nothing.
    if (upload) void api.cancelUpload(projectId, upload).catch(() => undefined);
    upload = '';
  }

  function cancel() {
    drop_upload();
    error = '';
    clear();
  }

  onMount(() => drop_upload);
</script>

<svelte:window onbeforeunload={(e) => phase === 'sending' && e.preventDefault()} />

<div class="from">
  {#if phase === 'choosing'}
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

  {#if error}<Banner tone="err" ondismiss={() => (error = '')}>{error}</Banner>{/if}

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
      <button type="button" class="btn primary" disabled={running} onclick={() => begin(chosen, true)}><Icon of={UploadSimple} />{addText(chosen.length - clips, true, clips)}</button>
      <button type="button" class="btn" onclick={cancel}><Icon of={X} />Clear</button>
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
        <button type="button" class="btn primary" onclick={send}><Icon of={Retry} />Try again</button>
        {#if progress.sent}<button type="button" class="btn" onclick={() => finish(progress.sent < items.length)}><Icon of={UploadSimple} />Add the {progress.sent} that arrived</button>{/if}
      {/if}
      {#if phase !== 'finishing'}<button type="button" class="btn" onclick={cancel}><Icon of={X} />Cancel</button>{/if}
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
