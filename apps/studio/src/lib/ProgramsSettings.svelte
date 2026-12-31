<script lang="ts">
  // Settings, "Programs": what was downloaded for this computer. Only the app on its own computer
  // may ask, so a Studio that refuses shows nothing.
  import { onMount, untrack } from 'svelte';
  import { api, type Program } from './api.ts';
  import { formatBytes } from './catalogs.ts';
  import { sizeWords, stateWords } from './programs.ts';
  import ProgramProgress from './ProgramProgress.svelte';
  import ThisComputer from './ThisComputer.svelte';
  import Panel from './ui/Panel.svelte';

  let listed = $state.raw<Program[] | null>(null);
  let error = $state('');
  let doomed = $state('');
  const busy = $derived(!!listed?.some((p) => p.download));

  async function ask(run: () => Promise<{ programs: Program[] }>) {
    error = '';
    try {
      listed = (await run()).programs;
    } catch (e) {
      error = (e as Error).message;
    }
  }
  const look = () =>
    api
      .programs()
      .then((got) => (listed = got.programs))
      .catch(() => {});
  onMount(() => {
    void look();
    let turn = 0;
    const timer = setInterval(() => {
      // A download another page started is seen too, a few seconds late.
      if (untrack(() => busy) || ++turn % 5 === 0) void look();
    }, 1000);
    return () => clearInterval(timer);
  });
  const remove = (name: string) => {
    doomed = '';
    void ask(() => api.removeProgram(name));
  };
</script>

{#if listed}
  <div id="programs">
    <Panel title="Programs" meta="on this computer">
      <ThisComputer offer />
      <p class="note">Separate free programs that Recce downloads from their makers when a model needs one.</p>
      <ul>
        {#each listed as p (p.name)}
          <li>
            <p class="head"><b>{p.title}</b><span class="state">{stateWords(p)}</span></p>
            <p class="note">{p.purpose}</p>
            <p class="note">{sizeWords(p)} · <a href={p.page} target="_blank" rel="noreferrer">Release page</a></p>
            {#each p.older as o (o.version)}<p class="note">An older version, {o.version} ({formatBytes(o.size)}), is still on the disk and is not used.</p>{/each}
            {#if p.note}<p class="note warn">{p.note}</p>{/if}
            {#if p.warning}<p class="note warn">{p.warning}</p>{/if}
            {#if p.download}<ProgramProgress download={p.download} title={p.title} />{/if}
            {#if p.error}<p class="note err" role="alert">{p.error.sentence}</p>{/if}
            <div class="acts">
              {#if p.download && p.download.phase !== 'starting'}
                <button type="button" class="btn small" onclick={() => ask(() => api.cancelDownload(p.name))}>Cancel</button>
              {:else if !p.download && !p.installed && p.state === 'download' && p.error?.retry !== false}
                <button type="button" class="btn small" onclick={() => ask(() => api.downloadProgram(p.name))}>{p.error ? 'Try again' : 'Download'}</button>
              {/if}
              {#if !p.download && (p.installed || p.older.length || p.partial)}
                {#if doomed === p.name}
                  <span class="note">Remove {p.title}? It is downloaded again when a model needs it.</span>
                  <button type="button" class="btn small" onclick={() => remove(p.name)}>Yes, remove</button>
                  <button type="button" class="btn small" onclick={() => (doomed = '')}>Keep</button>
                {:else}
                  <button type="button" class="btn small" onclick={() => (doomed = p.name)}>Remove</button>
                {/if}
              {/if}
            </div>
          </li>
        {/each}
      </ul>
      {#if error}<p class="note err" role="alert">{error}</p>{/if}
    </Panel>
  </div>
{/if}

<style>
  #programs { display: grid; }
  #programs :global(.sec) { background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); display: grid; gap: var(--sp-3); }
  #programs :global(.sec > h2) { margin: 0; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-3); }
  li { display: grid; gap: var(--sp-1); padding-top: var(--sp-3); border-top: 1px solid var(--border); }
  p { margin: 0; overflow-wrap: anywhere; }
  .head { display: flex; justify-content: space-between; flex-wrap: wrap; gap: var(--sp-2); }
  .state { font-family: var(--mono); font-size: var(--fs-sm); color: var(--text-dim); }
  .acts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); }
  .acts:empty { display: none; }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
</style>
