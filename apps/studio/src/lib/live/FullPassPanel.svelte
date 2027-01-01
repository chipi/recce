<script lang="ts">
  // Starting the full pass on the Recce server, and following it until its mesh shows.
  import { failedMark, productsLine } from '../placement.ts';
  import { CAMERAS_ONLY, camerasOnly } from '../workflows.ts';
  import { api, type NodesView, type WorkflowSteps } from '../api.ts';
  import { chosenServer } from '../servers.ts';
  import { hereFor } from '../programs.ts';
  import { askFor } from '../programs.svelte.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import Panel from '../ui/Panel.svelte';
  import JobProgress from './JobProgress.svelte';
  import RunsOnControl from '../RunsOnControl.svelte';
  import Icon from '../Icon.svelte';
  import ProductIcon from '../ProductIcon.svelte';
  import HardDrives from 'phosphor-svelte/lib/HardDrivesIcon';

  let {
    store,
    open = $bindable(false),
    stored = 0,
    workflow = null
  }: { store: ProjectStore; open?: boolean; stored?: number; workflow?: { id: string; version: number; name: string | null } | null } = $props();
  // Imported photographs the preview cannot place still make a full pass (from the photographs
  // alone), so a stored photograph is enough to start one.
  const photographs = $derived(Math.max(store.s.received, stored));
  // The products come from the project's workflow (owner, 2026-12-24): the panel shows what it
  // will make and sends none of its own.
  const hasDepth = $derived(store.camList.some((c) => c.depth_m && c.depth_m > 0));
  let steps = $state<WorkflowSteps | null>(null);
  let named = $state<string | null>(null);
  $effect(() => {
    if (!open || !workflow) return;
    api
      .workflow(workflow.id, workflow.version)
      .then((w) => ((steps = w.steps), (named = w.server)))
      .catch(() => (steps = null));
  });
  const on = (id: string) => !!steps?.[id]?.on;
  // A full pass with nothing to show but its cameras: not a preview, and nothing failed.
  const bare = $derived(store.datasheet?.kind === 'full' && !store.datasheet.products?.some((p) => p.path));
  const makes = $derived(
    steps === null
      ? []
      : [
          hasDepth && on('fused') && { id: 'mesh', label: on('texture') ? 'Textured mesh' : 'Fused mesh', note: 'the LiDAR surface' + (on('texture') ? ', painted from the photographs' : '') },
          on('dense') && { id: 'mesh_dense', label: 'Dense mesh', note: 'OpenMVS: sharp where photographs overlap; holes on blank surfaces' },
          on('splat') && { id: 'splat', label: 'Splat', note: 'Brush: looks like the photographs near where you stood' }
        ].filter((p): p is { id: string; label: string; note: string } => !!p)
  );
  let view = $state.raw<NodesView | null>(null);
  $effect(() => {
    if (!open) return;
    void api.nodes().then((v) => (view = v)).catch(() => (view = null));
  });
  // Where the workflow sends the pass: its server, else the Studio's default.
  const target = $derived(view ? chosenServer(view.servers, named) : null);
  const offered = $derived(target?.server?.reachable ? target.server.offered_stages : null);
  // A product shows as available only when a live node offers every stage it needs.
  const needs: Record<string, string[]> = { mesh_dense: ['sfm/colmap', 'mesh/openmvs'], splat: ['sfm/colmap', 'splat/brush'] };
  // What a download gives this computer is not missing: it is asked for when the pass starts.
  const here = $derived(hereFor(view, named));
  const gets = (stage: string) => here[stage]?.state === 'download' || here[stage]?.state === 'installed';
  function missing(id: string) {
    return offered === null ? [] : (needs[id] ?? []).filter((s) => !offered!.includes(s) && !gets(s));
  }
  const why = (id: string) => (needs[id] ?? []).map((s) => here[s]).find((p) => p?.why)?.why;
  const later = (id: string) => (needs[id] ?? []).some((s) => !offered?.includes(s) && here[s]?.state === 'download');
  let error = $state('');
  let runsOn = $state<string | undefined>();
  async function automatic(id: string) {
    error = '';
    try {
      await api.continueAutomatic(store.id, id);
    } catch (e) {
      error = (e as Error).message;
    }
  }
  const job = $derived(store.s.job);
  const busy = $derived(job?.state === 'queued' || job?.state === 'running');

  async function start(e?: Event) {
    e?.preventDefault();
    error = '';
    try {
      const { job_id } = await api.fullPass(store.id, runsOn);
      open = false;
      store.followJob(job_id);
    } catch (err) {
      if (!askFor(err, () => start())) error = `The full pass did not start: ${(err as Error).message}`;
    }
  }

  // The stream carries the job's status; a slow poll covers a stream that dropped meanwhile.
  $effect(() => {
    if (!busy || !job) return;
    const id = job.id;
    const t = setInterval(async () => {
      try {
        const j = await api.job(store.id, id);
        if (store.s.job?.id === id) store.s.job = { id, state: j.state, progress: j.progress, stages: j.stages ?? store.s.job.stages, ...(j.error ? { error: j.error } : {}) };
        if (j.state === 'done') void store.loadDatasheet();
      } catch {
        /* the next tick tries again */
      }
    }, 3000);
    return () => clearInterval(t);
  });
</script>


<Panel title="Full pass" meta="Recce server">
  {#if job}
    <JobProgress
      state={job.state}
      progress={job.progress}
      stages={job.stages}
      oncancel={() => store.cancelJob()}
      onautomatic={() => automatic(job.id)}
      error={job.state === 'failed'
        ? (job.error ?? 'The job failed on the server. Its log is on the Jobs page; start it again when the cause is fixed.')
        : job.state === 'cancelled'
          ? 'The job was cancelled. Finished stages are reused by the next full pass.'
          : null}
    />
    <p class="note"><a href={`/projects/${store.id}/jobs`}>All jobs of this project</a></p>
  {:else if store.fullMeshPath}
    <p class="note">The scene shows the full pass mesh.</p>
  {:else if failedMark(store.datasheet?.product_states)}
    <p class="note">{productsLine(store.datasheet?.product_states)}</p>
  {:else if bare}
    <p class="note">This full pass has the cameras and their points. Add a dense mesh or a splat from the view.</p>
  {:else if !open}
    <p class="note first">The full pass rebuilds the model from every photograph on the Recce server and returns a mesh and a datasheet.</p>
  {/if}
  {#if open}
    <form class="form" onsubmit={start}>
      {#if target?.server}
        <p class="note">Sent to <b>{target.server.label}</b> (<a href="/nodes">render nodes</a>).</p>
        {#if target.gone}<p class="note err">The server this workflow names is no longer linked: this is the default.</p>{/if}
        {#if !target.server.reachable}<p class="note err">That server is not answering.</p>{/if}
      {:else if view}
        <p class="note">No Recce server is linked. <a href="/settings#server">Link one in Settings.</a></p>
      {/if}
      <fieldset class="products">
        <legend>Products, from the workflow{workflow?.name ? ` ${workflow.name}` : ''}</legend>
        {#if !hasDepth}
          <p class="note">These photographs carry no depth (an action camera, a DSLR): the model is built from the photographs alone, and its size is unknown until markers or a known distance set it.</p>
        {/if}
        {#each makes as p (p.id)}
          <p class={['made', missing(p.id).length > 0 && 'off']}><ProductIcon name={p.id === 'mesh' ? (on('texture') ? 'textured' : 'fused') : p.id} /><b>{p.label}</b> <span class="faint">{why(p.id) ?? (missing(p.id).length ? `No online node runs ${missing(p.id).join(' and ')}.` : later(p.id) ? `${p.note}. Needs a download, which you are asked about first.` : p.note)}</span></p>
        {:else}
          <p class="note">{steps === null ? 'The workflow decides the products.' : !hasDepth && camerasOnly({ ...steps, phone: { ...steps.phone, on: false } }) ? CAMERAS_ONLY : 'This workflow makes no product from these photographs: switch one on in Workflows.'}</p>
        {/each}
        <p class="note"><a href="/workflows">Change what a workflow makes</a></p>
      </fieldset>
      <RunsOnControl project={store.id} bind:choice={runsOn} />
      <div class="acts">
        <button class="btn" type="button" onclick={() => (open = false)}>Cancel</button>
        <button class="btn primary" type="submit" disabled={!!view && !target?.server}>Start</button>
      </div>
    </form>
  {:else}
    <div class="acts">
      <button class="btn primary" onclick={() => (open = true)} disabled={busy || !photographs}><Icon of={HardDrives} />Start a full pass</button>
      <button class="btn" onclick={() => api.markerSheet().catch((e) => (error = `No marker sheet: ${(e as Error).message}`))} title="A sheet of two markers 150 mm apart: lay it in view and the model comes out in metres">Print scale markers</button>
    </div>
  {/if}
  {#if error}<p class="note err">{error}</p>{/if}
</Panel>

<style>
  .note.first { margin-bottom: var(--sp-3); }
  .note { margin-top: var(--sp-2); }
  .form { display: grid; gap: var(--sp-3); }
  .products { border: 0; padding: 0; margin: 0; display: grid; gap: var(--sp-2); min-width: 0; }
  .made { margin: 0; font-size: 13px; }
  .made.off { color: var(--error-ink); }
  .made :global(.ic) { margin-right: var(--sp-1); vertical-align: -3px; }
  .products legend { font-size: 12px; color: var(--text-dim); margin-bottom: var(--sp-1); }
  .acts { display: flex; flex-wrap: wrap; gap: var(--sp-2); margin-top: var(--sp-3); }
  .acts .btn { flex: 1 1 auto; }
</style>
