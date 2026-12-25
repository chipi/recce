<script lang="ts">
  // Full pass jobs (RC-05 section 9): every job this project sent to the Recce server, its stages
  // as the server reports them, and a new one.
  import { onMount } from 'svelte';
  import { api, type Job } from '#lib/api.ts';
  import { projectInfo } from '#lib/projectContext.svelte.ts';
  import { clearFrame, frame, prefs, setServer } from '#lib/frame.svelte.ts';
  import { when } from '#lib/stats.ts';
  import JobProgress from '#lib/live/JobProgress.svelte';
  import JobInventory from '#lib/JobInventory.svelte';
  import Page from '#lib/ui/Page.svelte';
  import Banner from '#lib/ui/Banner.svelte';
  import EmptyState from '#lib/ui/EmptyState.svelte';
  import Panel from '#lib/ui/Panel.svelte';
  import Icon from '#lib/Icon.svelte';
  import HardDrives from 'phosphor-svelte/lib/HardDrivesIcon';

  const info = projectInfo();
  let jobs = $state<Job[]>([]);
  let loaded = $state(false);
  let error = $state('');
  let formOpen = $state(false);
  let server = $state(prefs.server);
  let token = $state('');
  let startError = $state('');
  const ctrl = new AbortController();

  async function load() {
    try {
      jobs = await api.jobs(info.id, ctrl.signal);
      error = '';
    } catch (e) {
      if (!ctrl.signal.aborted) error = (e as Error).message;
    } finally {
      loaded = true;
    }
  }
  const busy = $derived(jobs.some((j) => j.state === 'queued' || j.state === 'running'));
  let cancelError = $state('');
  async function cancel(jobId: string) {
    cancelError = '';
    try {
      await api.cancelJob(info.id, jobId);
    } catch (e) {
      cancelError = `The job was not cancelled: ${(e as Error).message}`;
    }
    await load();
  }
  // While a job runs, the list follows it; the server reports its stages every few seconds.
  $effect(() => {
    if (!busy) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  });
  onMount(() => {
    void load();
    return () => {
      ctrl.abort();
      clearFrame();
    };
  });
  $effect(() => {
    frame.crumbs = [{ label: 'Projects', href: '/' }, { label: info.name || info.id, href: `/projects/${info.id}` }, { label: 'Jobs' }];
  });

  async function start(e: Event) {
    e.preventDefault();
    startError = '';
    try {
      setServer(server);
      await api.fullPass(info.id, server.trim(), token.trim());
      token = '';
      formOpen = false;
      await load();
    } catch (err) {
      startError = `The full pass did not start: ${(err as Error).message}`;
    }
  }
</script>

<Page title="Jobs" lede="Each full pass this project sent to the Recce server: the stages it ran, what failed and why.">
  {#snippet actions()}
    <button class="btn primary" onclick={() => (formOpen = !formOpen)} disabled={busy} aria-expanded={formOpen}><Icon of={HardDrives} />Start a full pass</button>
  {/snippet}

  {#if formOpen}
    <form class="start" onsubmit={start}>
      <label class="field">Server address<input class="input mono" required placeholder="http://host:port" bind:value={server} /></label>
      <label class="field">Server token<input class="input mono" type="password" required bind:value={token} /></label>
      <div class="acts">
        <button class="btn" type="button" onclick={() => (formOpen = false)}>Cancel</button>
        <button class="btn primary" type="submit">Start</button>
      </div>
      <p class="note wide">The token goes with this request only; the Studio does not keep it.</p>
      {#if startError}<p class="note err wide">{startError}</p>{/if}
    </form>
  {/if}

  {#if error}
    <Banner>
      The jobs did not load: {error}
      {#snippet action()}<button class="btn small" onclick={load}>Try again</button>{/snippet}
    </Banner>
  {/if}

  {#if cancelError}
    <Banner ondismiss={() => (cancelError = '')}>{cancelError}</Banner>
  {/if}

  {#if loaded && !jobs.length && !error}
    <EmptyState icon={HardDrives} title="No full pass yet">
      <p>A full pass rebuilds the model from every photograph on the Recce server and returns a mesh and a fuller datasheet. The preview keeps working meanwhile.</p>
    </EmptyState>
  {/if}

  <div class="list">
    {#each jobs as j, i (j.job_id ?? i)}
      <Panel title={j.kind === 'full_pass' || !j.kind ? 'Full pass' : j.kind.replaceAll('_', ' ')} meta={j.job_id}>
        <JobProgress
          state={j.state}
          progress={j.progress}
          stages={j.stages}
          error={j.error}
          warnings={j.warnings}
          oncancel={j.job_id ? () => cancel(j.job_id!) : undefined}
        />
        {#if j.job_id}<JobInventory project={info.id} job={j.job_id} state={j.state} />{/if}
        <dl class="kv facts">
          {#if j.created_at}<dt>Started</dt><dd>{when(j.created_at)}</dd>{/if}
          {#if j.server}<dt>Server</dt><dd>{j.server}</dd>{/if}
        </dl>
        {#if j.state === 'done'}
          <p class="note"><a href={`/projects/${info.id}`}>See the mesh in the live view</a> · <a href={`/projects/${info.id}/report`}>Read the report</a></p>
        {:else if j.state === 'failed'}
          <p class="note">Fix what the error names, then start the pass again; the photographs stay where they are.</p>
        {/if}
      </Panel>
    {/each}
  </div>
</Page>

<style>
  .start {
    display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto; gap: var(--sp-3); align-items: end;
    padding: var(--sp-4); background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--r-3);
  }
  .start .acts { display: flex; gap: var(--sp-2); }
  .start .wide { grid-column: 1 / -1; }
  .list { display: grid; gap: var(--sp-4); }
  .list :global(.sec) { background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); }
  .facts { margin-top: var(--sp-3); }
  .note { margin-top: var(--sp-3); }
  @media (max-width: 700px) { .start { grid-template-columns: minmax(0, 1fr); } }
</style>
