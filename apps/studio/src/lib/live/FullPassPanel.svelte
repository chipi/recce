<script lang="ts">
  // Starting the full pass on the Recce server, and following it until its mesh shows.
  import { api } from '../api.ts';
  import { prefs, setServer } from '../frame.svelte.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import Panel from '../ui/Panel.svelte';
  import JobProgress from './JobProgress.svelte';
  import Icon from '../Icon.svelte';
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
  let steps = $state<Record<string, { on: boolean }> | null>(null);
  $effect(() => {
    if (!open || !workflow) return;
    api
      .workflow(workflow.id, workflow.version)
      .then((w) => (steps = w.steps))
      .catch(() => (steps = null));
  });
  const on = (id: string) => !!steps?.[id]?.on;
  const makes = $derived(
    steps === null
      ? []
      : [
          hasDepth && on('fused') && { id: 'mesh', label: on('texture') ? 'Textured mesh' : 'Fused mesh', note: 'the LiDAR surface' + (on('texture') ? ', painted from the photographs' : '') },
          on('dense') && { id: 'mesh_dense', label: 'Dense mesh', note: 'OpenMVS: sharp where photographs overlap; holes on blank surfaces' },
          on('splat') && { id: 'splat', label: 'Splat', note: 'Brush: looks like the photographs near where you stood' }
        ].filter((p): p is { id: string; label: string; note: string } => !!p)
  );
  let server = $state(prefs.server);
  let token = $state('');
  // The server saved on the Nodes page: then no address or token is asked for here.
  let saved = $state<string | null>(null);
  let offered = $state<string[] | null>(null);
  $effect(() => {
    if (!open) return;
    void api.serverLink().then((l) => (saved = l.server && l.reachable ? l.server : null)).catch(() => (saved = null));
    void api.nodes().then((v) => (offered = v.offered_stages)).catch(() => (offered = null));
  });
  // A product shows as available only when a live node offers every stage it needs.
  const needs: Record<string, string[]> = { mesh_dense: ['sfm/colmap', 'mesh/openmvs'], splat: ['sfm/colmap', 'splat/brush'] };
  function missing(id: string) {
    return offered === null ? [] : (needs[id] ?? []).filter((s) => !offered!.includes(s));
  }
  let error = $state('');
  const job = $derived(store.s.job);
  const busy = $derived(job?.state === 'queued' || job?.state === 'running');

  async function start(e: Event) {
    e.preventDefault();
    error = '';
    try {
      if (!saved) setServer(server);
      const { job_id } = saved ? await api.fullPass(store.id, '', '') : await api.fullPass(store.id, server.trim(), token.trim());
      token = '';
      open = false;
      store.followJob(job_id);
    } catch (err) {
      error = `The full pass did not start: ${(err as Error).message}`;
    }
  }

  // The stream carries the job's status; a slow poll covers a stream that dropped meanwhile.
  $effect(() => {
    if (!busy || !job) return;
    const id = job.id;
    const t = setInterval(async () => {
      try {
        const j = await api.job(store.id, id);
        if (store.s.job?.id === id) store.s.job = { id, state: j.state, progress: j.progress, stages: j.stages ?? store.s.job.stages };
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
      error={job.state === 'failed'
        ? 'The job failed on the server. Its log is on the Jobs page; start it again when the cause is fixed.'
        : job.state === 'cancelled'
          ? 'The job was cancelled. Finished stages are reused by the next full pass.'
          : null}
    />
    <p class="note"><a href={`/projects/${store.id}/jobs`}>All jobs of this project</a></p>
  {:else if store.fullMeshPath}
    <p class="note">The scene shows the full pass mesh.</p>
  {:else if !open}
    <p class="note first">The full pass rebuilds the model from every photograph on the Recce server and returns a mesh and a datasheet.</p>
  {/if}
  {#if open}
    <form class="form" onsubmit={start}>
      {#if saved}
        <p class="note">Sent to <span class="mono">{saved}</span> (<a href="/nodes">render nodes</a>).</p>
      {:else}
        <label class="field">Server address<input class="input mono" required placeholder="http://host:port" bind:value={server} /></label>
        <label class="field">Server token<input class="input mono" type="password" required bind:value={token} /></label>
      {/if}
      <fieldset class="products">
        <legend>Products, from the workflow{workflow?.name ? ` ${workflow.name}` : ''}</legend>
        {#if !hasDepth}
          <p class="note">These photographs carry no depth (an action camera, a DSLR): the model is built from the photographs alone, and its size is unknown until markers or a known distance set it.</p>
        {/if}
        {#each makes as p (p.id)}
          <p class={['made', missing(p.id).length > 0 && 'off']}><b>{p.label}</b> <span class="faint">{missing(p.id).length ? `No online node runs ${missing(p.id).join(' and ')}.` : p.note}</span></p>
        {:else}
          <p class="note">{steps === null ? 'The workflow decides the products.' : 'This workflow makes no product from these photographs: switch one on in Workflows.'}</p>
        {/each}
        <p class="note"><a href="/workflows">Change what a workflow makes</a></p>
      </fieldset>
      <div class="acts">
        <button class="btn" type="button" onclick={() => (open = false)}>Cancel</button>
        <button class="btn primary" type="submit">Start</button>
      </div>
    </form>
  {:else}
    <div class="acts">
      <button class="btn primary" onclick={() => (open = true)} disabled={busy || !photographs}><Icon of={HardDrives} />Start a full pass</button>
      <button class="btn" onclick={() => api.markerSheet().catch((e) => (error = (e as Error).message))} title="A sheet of two markers 150 mm apart: lay it in view and the model comes out in metres">Print scale markers</button>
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
  .products legend { font-size: 12px; color: var(--text-dim); margin-bottom: var(--sp-1); }
  .acts { display: flex; gap: var(--sp-2); margin-top: var(--sp-3); }
  .acts .btn { flex: 1; }
</style>
