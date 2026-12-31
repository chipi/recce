<script lang="ts">
  // A pass needs a program this computer does not have yet: asked once, downloaded from its
  // makers, and then the same pass is sent.
  import { onMount, untrack } from 'svelte';
  import { api, subscribeStudio, type NeededProgram, type Program } from './api.ts';
  import { dialogTitle, downloading, sendWaiting, sizeWords, standing } from './programs.ts';
  import { dropAsk, waiting } from './programs.svelte.ts';
  import ProgramProgress from './ProgramProgress.svelte';
  import Dialog from './ui/Dialog.svelte';

  let { needed }: { needed: NeededProgram[] } = $props();

  let listed = $state.raw<Program[]>([]);
  let sending = $state(false);
  let asked = false;
  let error = $state('');
  let over = false;
  const at = $derived(standing(needed, listed));
  // Another window may have started it already.
  const busy = $derived(at.running || sending);
  const retry = $derived(at.failed.some((p) => p.error?.retry));
  const final = $derived(at.failed.length > 0 && !retry && !at.running);

  function take(got: { programs: Program[] }) {
    if (over) return;
    listed = got.programs;
    const now = standing(needed, listed);
    // One already under way, started elsewhere, is waited for too.
    asked ||= now.running;
    if (asked && now.done) {
      over = true;
      void sendWaiting(waiting);
    }
  }
  async function look() {
    try {
      take(await api.programs());
    } catch (e) {
      error = (e as Error).message;
    }
  }
  async function download() {
    error = '';
    asked = true;
    sending = true;
    try {
      const now = standing(needed, listed);
      for (const p of needed) {
        if (!now.programs.find((x) => x.name === p.name)?.installed) take(await api.downloadProgram(p.name));
      }
      if (!over) take(await api.programs());
    } catch (e) {
      error = (e as Error).message;
    } finally {
      sending = false;
    }
  }
  async function close() {
    over = true;
    // Before the ask is dropped: what this dialog knows is read through it.
    const running = downloading(at.programs);
    dropAsk();
    for (const name of running) await api.cancelDownload(name).catch(() => {});
  }
  function leave() {
    // A press beside the dialog must not throw away a download under way.
    if (!busy && waiting.ask) void close();
  }

  onMount(() => {
    void look();
    const stop = subscribeStudio({
      event: (e) => e.type === 'program' && void look(),
      state: () => {}
    });
    const timer = setInterval(() => untrack(() => busy) && void look(), 1000);
    return () => {
      over = true;
      stop();
      clearInterval(timer);
    };
  });
</script>

<Dialog title={dialogTitle(needed)} onclose={leave}>
  <p class="note">
    {needed.length > 1 ? 'They are separate free programs, not part of Recce. Recce downloads them from their own makers’ pages on GitHub.' : 'It is a separate free program, not part of Recce. Recce downloads it from its own makers’ page on GitHub.'}
  </p>
  <ul class="programs">
    {#each needed as p (p.name)}
      {const now = $derived(at.programs.find((x) => x.name === p.name))}
      <li>
        <p><b>{p.title}</b> <span class="note">{p.purpose}</span></p>
        <p class="note">{sizeWords(p)} · <a href={p.page} target="_blank" rel="noreferrer">Release page</a></p>
        {#if now?.warning}<p class="note warn">{now.warning}</p>{/if}
        {#if now?.download}<ProgramProgress download={now.download} title={p.title} />
        {:else if now?.error}<p class="note err" role="alert">{now.error.sentence}</p>
        {:else if now?.installed}<p class="note">Installed.</p>{/if}
      </li>
    {/each}
  </ul>
  {#if error}<p class="note err" role="alert">{error}</p>{/if}
  {#if busy}<p class="note">The model starts by itself when this is done, while you stay on this page.</p>{/if}
  <div class="acts">
    <button type="button" class="btn" onclick={close}>{busy ? 'Cancel' : 'Not now'}</button>
    {#if !busy && !final}
      <button type="button" class="btn primary" onclick={download}>{at.failed.length || error ? 'Try again' : 'Download'}</button>
    {/if}
  </div>
</Dialog>

<style>
  .programs { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-3); }
  .programs li { display: grid; gap: var(--sp-1); padding-top: var(--sp-3); border-top: 1px solid var(--border); }
  p { margin: 0; overflow-wrap: anywhere; }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
</style>
