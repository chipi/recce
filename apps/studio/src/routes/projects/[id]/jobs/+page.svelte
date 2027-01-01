<script lang="ts">
  // Full pass jobs (RC-05 section 9): every job this project sent to the Recce server, its stages
  // as the server reports them, and a new one.
  import { askFor } from '#lib/programs.svelte.ts';
  import { onMount } from 'svelte';
  import { api, type Job } from '#lib/api.ts';
  import { freedWords } from '#lib/servers.ts';
  import { projectInfo } from '#lib/projectContext.svelte.ts';
  import { clearFrame, frame } from '#lib/frame.svelte.ts';
  import { when } from '#lib/stats.ts';
  import JobProgress from '#lib/live/JobProgress.svelte';
  import { rememberedLine } from '#lib/runsOn.ts';
  import JobInventory from '#lib/JobInventory.svelte';
  import OutcomeBadge from '#lib/OutcomeBadge.svelte';
  import { earlierNotes, failedMark, readyLine, unsaid } from '#lib/placement.ts';
  import { withPass } from '#lib/passes.ts';
  import { mayRetry, retryNote } from '#lib/retry.ts';
  import ProjectOnServer from '#lib/ProjectOnServer.svelte';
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
  let starting = $state(false);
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
  async function automatic(jobId: string) {
    cancelError = '';
    try {
      await api.continueAutomatic(info.id, jobId);
    } catch (e) {
      cancelError = `The job still waits: ${(e as Error).message}`;
    }
    await load();
  }
  let retrying = $state('');
  let retryError = $state('');
  async function retry(jobId: string) {
    retryError = '';
    retrying = jobId;
    try {
      await api.retryJob(info.id, jobId);
      await load();
    } catch (err) {
      if (!askFor(err, () => retry(jobId))) retryError = `The pass was not tried again: ${(err as Error).message}`;
    } finally {
      retrying = '';
    }
  }
  // Deleting from the server asks first; what it freed is said under the job.
  let doomed = $state('');
  let freed = $state<Record<string, string>>({});
  async function forget(jobId: string) {
    doomed = '';
    cancelError = '';
    try {
      freed[jobId] = freedWords((await api.deleteServerJob(info.id, jobId)).freed_bytes);
    } catch (e) {
      cancelError = `The job was not deleted from the server: ${(e as Error).message}`;
    }
    await load();
  }
  // While a job runs, the list follows it; the server reports its stages every few seconds.
  $effect(() => {
    if (!busy) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  });
  let runsOn = $state<string | null>(null);
  onMount(() => {
    void load();
    void api.runsOn(info.id).then((found) => (runsOn = rememberedLine(found))).catch(() => (runsOn = null));
    return () => {
      ctrl.abort();
      clearFrame();
    };
  });
  $effect(() => {
    frame.crumbs = [{ label: 'Projects', href: '/' }, { label: info.name || info.id, href: `/projects/${info.id}` }, { label: 'Jobs' }];
  });

  async function start() {
    startError = '';
    starting = true;
    try {
      await api.fullPass(info.id);
      await load();
    } catch (err) {
      if (!askFor(err, start)) startError = `The full pass did not start: ${(err as Error).message}`;
    } finally {
      starting = false;
    }
  }
</script>

<Page title="Jobs" lede="Each full pass this project sent to the Recce server: the stages it ran, what failed and why.">
  {#snippet actions()}
    {#if runsOn}<span class="note">{runsOn}</span>{/if}
    <button class="btn primary" onclick={start} disabled={busy || starting}><Icon of={HardDrives} />Start a full pass</button>
  {/snippet}

  {#if startError}
    <Banner ondismiss={() => (startError = '')}>{startError}</Banner>
  {/if}

  {#if error}
    <Banner>
      The jobs did not load: {error}
      {#snippet action()}<button class="btn small" onclick={load}>Try again</button>{/snippet}
    </Banner>
  {/if}

  {#if retryError}
    <Banner ondismiss={() => (retryError = '')}>{retryError}</Banner>
  {/if}

  {#if cancelError}
    <Banner ondismiss={() => (cancelError = '')}>{cancelError}</Banner>
  {/if}

  {#if loaded && !jobs.length && !error}
    <EmptyState icon={HardDrives} title="No full pass yet">
      <p>A full pass rebuilds the model from every photograph on the Recce server and returns a mesh and a fuller datasheet. The preview keeps working meanwhile.</p>
    </EmptyState>
  {/if}

  {#if loaded}<ProjectOnServer project={info.id} onchanged={load} />{/if}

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
          onautomatic={j.job_id ? () => automatic(j.job_id!) : undefined}
        />
        {#if j.state === 'done' && (j.outcome?.state === 'partial' || failedMark(j.product_states))}
          {const more = $derived(unsaid(j.outcome, [...(j.warnings ?? []), ...(j.stages ?? []).map((s) => s.warning)]))}
          {const ready = $derived(readyLine(j.product_states))}
          <div class="outcomeline">
            <OutcomeBadge outcome={j.outcome} products={j.product_states} />
            {#if more.length}<p class="note">{more.join('; ')}</p>{/if}
            {#if ready}<p class="note">{ready}</p>{/if}
            {#each earlierNotes(j.product_states) as note (note.text)}
              <p class="note">{#if note.pass}<a href={withPass(`/projects/${info.id}`, note.pass)}>{note.text}</a>{:else}{note.text}{/if}</p>
            {/each}
          </div>
        {/if}
        {#if j.job_id}<JobInventory project={info.id} job={j.job_id} state={j.state} />{/if}
        <dl class="kv facts">
          {#if j.created_at}<dt>Started</dt><dd>{when(j.created_at)}</dd>{/if}
          {#if j.server}<dt>Server</dt><dd title={j.server}>{j.server_label ?? `${j.server} (not linked)`}</dd>{/if}
        </dl>
        {#if j.job_id && freed[j.job_id]}<p class="note" role="status">{freed[j.job_id]}</p>{/if}
        {#if j.job_id && j.on_server && j.state !== 'queued' && j.state !== 'running'}
          {#if doomed === j.job_id}
            <p class="note">Delete this job from the server? Its uploaded photographs and results there go, and the space they take is freed. What is in this project stays.</p>
            <div class="acts">
              <button class="btn small" onclick={() => (doomed = '')}>Keep it</button>
              <button class="btn small danger" onclick={(e) => e.detail < 2 && forget(j.job_id!)}>Delete from the server</button>
            </div>
          {:else}
            <div class="acts"><button class="btn small" onclick={() => (doomed = j.job_id!)}>Delete from the server…</button></div>
          {/if}
        {/if}
        {#if j.state === 'done'}
          <p class="note"><a href={`/projects/${info.id}`}>See what it made in the live view</a> · <a href={`/projects/${info.id}/report`}>Read the report</a></p>
        {:else if j.state === 'failed'}
          <p class="note">Fix what the error names, then start the pass again; the photographs stay where they are.</p>
        {/if}
        {#if mayRetry(j)}
          <p class="note">{retryNote(j)}</p>
          <div class="acts"><button class="btn small" onclick={(e) => e.detail < 2 && retry(j.job_id!)} disabled={busy || retrying !== ''}>{retrying === j.job_id ? 'Starting' : 'Try again'}</button></div>
        {/if}
      </Panel>
    {/each}
  </div>
</Page>

<style>
  .list { display: grid; gap: var(--sp-4); }
  .list :global(.sec) { background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); }
  .outcomeline { display: grid; margin-top: var(--sp-2); }
  .facts { margin-top: var(--sp-3); }
  .note { margin-top: var(--sp-3); }
  .acts { display: flex; flex-wrap: wrap; gap: var(--sp-2); margin-top: var(--sp-2); }
  .danger { color: var(--error-ink); }
</style>
