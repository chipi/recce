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
    extras = $bindable<string[]>([])
  }: { store: ProjectStore; open?: boolean; extras?: string[] } = $props();
  // Beyond the textured mesh, which every pass makes; each runs on a node that can (RFC-0020).
  const optional = [
    { id: 'mesh_dense', label: 'Dense mesh', note: 'OpenMVS: sharp where photographs overlap; holes on blank surfaces.' },
    { id: 'splat', label: 'Splat', note: 'Brush: looks like the photographs near where you stood; needs a GPU node.' }
  ];
  function toggle(id: string) {
    extras = extras.includes(id) ? extras.filter((x) => x !== id) : [...extras, id];
  }
  let server = $state(prefs.server);
  let token = $state('');
  let error = $state('');
  const job = $derived(store.s.job);
  const busy = $derived(job?.state === 'queued' || job?.state === 'running');

  async function start(e: Event) {
    e.preventDefault();
    error = '';
    try {
      setServer(server);
      const { job_id } = await api.fullPass(store.id, server.trim(), token.trim(), ['mesh_textured', ...extras]);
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
    <JobProgress state={job.state} progress={job.progress} stages={job.stages} error={job.state === 'failed' ? 'The job failed on the server. Its log is on the Jobs page; start it again when the cause is fixed.' : null} />
    <p class="note"><a href={`/projects/${store.id}/jobs`}>All jobs of this project</a></p>
  {:else if store.fullMeshPath}
    <p class="note">The scene shows the full pass mesh.</p>
  {:else if !open}
    <p class="note first">The full pass rebuilds the model from every photograph on the Recce server and returns a mesh and a datasheet.</p>
  {/if}
  {#if open}
    <form class="form" onsubmit={start}>
      <label class="field">Server address<input class="input mono" required placeholder="http://host:port" bind:value={server} /></label>
      <label class="field">Server token<input class="input mono" type="password" required bind:value={token} /></label>
      <fieldset class="products">
        <legend>Products</legend>
        <label class="check"><input type="checkbox" checked disabled /> Textured mesh <span class="faint">always: the LiDAR surface painted from the photographs</span></label>
        {#each optional as p (p.id)}
          <label class="check"><input type="checkbox" checked={extras.includes(p.id)} onchange={() => toggle(p.id)} /> {p.label} <span class="faint">{p.note}</span></label>
        {/each}
      </fieldset>
      <div class="acts">
        <button class="btn" type="button" onclick={() => (open = false)}>Cancel</button>
        <button class="btn primary" type="submit">Start</button>
      </div>
    </form>
  {:else}
    <div class="acts">
      <button class="btn primary" onclick={() => (open = true)} disabled={busy || !store.s.received}><Icon of={HardDrives} />Start a full pass</button>
    </div>
  {/if}
  {#if error}<p class="note err">{error}</p>{/if}
</Panel>

<style>
  .note.first { margin-bottom: var(--sp-3); }
  .note { margin-top: var(--sp-2); }
  .form { display: grid; gap: var(--sp-3); }
  .products { border: 0; padding: 0; margin: 0; display: grid; gap: var(--sp-2); min-width: 0; }
  .products legend { font-size: 12px; color: var(--text-dim); margin-bottom: var(--sp-1); }
  .check { display: block; font-size: 13px; }
  .check .faint { display: block; margin-left: 22px; color: var(--text-faint); font-size: 12px; }
  .acts { display: flex; gap: var(--sp-2); margin-top: var(--sp-3); }
  .acts .btn { flex: 1; }
</style>
