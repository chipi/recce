<script lang="ts">
  // Surveyed check points on the report (ADR-0048): give the two files, and read the error at
  // points that each fit left out. The count and the error come before anything else.
  import { onMount, tick } from 'svelte';
  import { withPass } from './passes.ts';
  import CheckPhotos from './CheckPhotos.svelte';
  import Dialog from './ui/Dialog.svelte';
  import { api } from './api.ts';
  import { countLine, errorLine, farOut, farOutLine, length, MOST_BYTES, type CheckRow, NOT_USED, rowNote, sorted, two, UNITS, type CheckPoints, type Unit } from './checkPoints.ts';

  let {
    project,
    pass = null,
    onchange
  }: {
    project: string;
    /** An earlier pass is only read. */
    pass?: string | null;
    /** Told of what the service says, at first and after a change. */
    onchange?: (found: CheckPoints, changed: boolean) => void;
  } = $props();

  let found = $state.raw<CheckPoints | null>(null);
  let failed = $state('');
  let refused = $state('');
  let busy = $state(false);
  let editing = $state(false);
  let removing = $state(false);
  let pointsFile = $state.raw<File | null>(null);
  let seenFile = $state.raw<File | null>(null);
  let unit = $state<Unit>('unknown');
  let section = $state<HTMLElement>();
  let opened = $state.raw<CheckRow | null>(null);
  const onModel = $derived(opened ? `${withPass(`/projects/${project}`, pass)}${pass ? '&' : '?'}check=${encodeURIComponent(opened.label)}` : '');

  const given = $derived(found?.given ?? null);
  const result = $derived(found?.result ?? null);
  // The figures are in the unit that is kept, not in the one the form holds.
  const kept = $derived<Unit>(given?.unit ?? 'unknown');
  const far = $derived(result ? farOut(result) : new Set<string>());

  function took(answer: CheckPoints, changed: boolean) {
    found = answer;
    unit = answer.given?.unit ?? unit;
    onchange?.(answer, changed);
  }
  async function load(signal?: AbortSignal) {
    failed = '';
    try {
      took(await api.checkPoints(project, signal, pass), false);
      if (location.hash === '#check-points') {
        await tick();
        section?.scrollIntoView();
      }
    } catch (e) {
      if (!signal?.aborted) failed = (e as Error).message;
    }
  }
  onMount(() => {
    const ctrl = new AbortController();
    void load(ctrl.signal);
    return () => ctrl.abort();
  });

  async function save(event: SubmitEvent) {
    event.preventDefault();
    refused = '';
    for (const [file, name] of [[pointsFile, 'points'], [seenFile, 'observations']] as const) {
      if (file && file.size > MOST_BYTES) {
        refused = `The ${name} file is larger than 1 MB.`;
        return;
      }
    }
    busy = true;
    try {
      const points = await pointsFile?.text();
      const observations = await seenFile?.text();
      took(await api.giveCheckPoints(project, { points, observations, unit }), true);
      editing = false;
      pointsFile = seenFile = null;
    } catch (e) {
      refused = (e as Error).message;
    } finally {
      busy = false;
    }
  }
  async function remove() {
    refused = '';
    busy = true;
    try {
      await api.removeCheckPoints(project);
      took(await api.checkPoints(project, undefined, pass), true);
      removing = editing = false;
    } catch (e) {
      refused = (e as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<div class="check" id="check-points" bind:this={section}>
  <h4>Check points</h4>
  {#if failed}
    <p class="note">The check points did not load: {failed} <button class="btn small" onclick={() => load()}>Try again</button></p>
  {:else if !found}
    <p class="note" role="status">Reading the check points.</p>
  {:else}
    {#if result}
      {#if result.points_given}<p>{countLine(result)}</p>{/if}
      <p class={['figure', result.state !== 'figure' && 'not']}>{errorLine(result, kept)}</p>
      {#if result.near_line}<p class="warn">{result.near_line}</p>{/if}
      {#if result.size.words}<p>{result.size.words}</p>{/if}
      {#if farOutLine(result)}<p class="warn">{farOutLine(result)}</p>{/if}
      <p class="note">{NOT_USED}</p>
      {#if result.points.length}
        <p class="note">Open a point to see it on its photographs.</p>
        <table aria-label="Check points">
          <thead><tr><th>Point</th><th>Photographs</th><th>Error, left out</th><th>Pixels off in its photographs</th><th></th></tr></thead>
          <tbody>
            {#each sorted(result.points) as p (p.label)}
              <tr class={[far.has(p.label) && 'far']}>
                <td><button type="button" class="point mono" onclick={() => (opened = p)} title="Point {p.label} on the photographs that see it">{p.label}</button></td>
                <td class="mono">{p.photographs ?? ''}</td>
                <td class="mono">{p.error === null ? '' : length(p.error, kept)}</td>
                <td class="mono">{p.pixels === null ? '' : two(p.pixels)}</td>
                <td>{rowNote(p, far)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
      {#if result.unknown_labels.length}<p class="note">Seen in the photographs and not among the points: {result.unknown_labels.join(', ')}.</p>{/if}
      {#if result.ambiguous_names.length}<p class="note">Names that two photographs answer to, not used: {result.ambiguous_names.join(', ')}.</p>{/if}
      {#if result.left_out.total}
        <details class="note">
          <summary>Observations not used ({result.left_out.total})</summary>
          <ul>{#each result.left_out.first as o, i (i)}<li>{o.photo}, point {o.label}: {o.why}</li>{/each}</ul>
        </details>
      {/if}
    {:else}
      <p>Give surveyed points and where each is seen in the photographs, and the report says how far the model is from them.</p>
      <p class="note">{NOT_USED}</p>
    {/if}

    {#if !pass}
      {#if editing}
        <form onsubmit={save}>
          <label class="field">Points: label,X,Y,Z<input type="file" accept=".csv,.txt,text/plain,text/csv" required={!given} onchange={(e) => (pointsFile = e.currentTarget.files?.[0] ?? null)} /></label>
          <label class="field">Where each is seen: photo,label,x,y<input type="file" accept=".csv,.txt,text/plain,text/csv" required={!given} onchange={(e) => (seenFile = e.currentTarget.files?.[0] ?? null)} /></label>
          <label class="field">Unit of the points<select class="input" bind:value={unit}>{#each UNITS as u (u.value)}<option value={u.value}>{u.label}</option>{/each}</select></label>
          <p class="note">x and y are pixels of the photograph at its full size, from the top left corner. A file is at most 1 MB.{#if given} A file not chosen stays as it is.{/if}</p>
          {#if refused}<p class="err" role="alert">{refused}</p>{/if}
          <div class="acts">
            <button class="btn small primary" disabled={busy}>{busy ? 'Working it out' : 'Save'}</button>
            <button type="button" class="btn small" disabled={busy} onclick={() => ((editing = false), (refused = ''))}>Cancel</button>
          </div>
        </form>
      {:else if removing}
        <p>Remove both files from the project?</p>
        {#if refused}<p class="err" role="alert">{refused}</p>{/if}
        <div class="acts">
          <button class="btn small" onclick={() => (removing = false)}>Keep them</button>
          <button class="btn small" disabled={busy} onclick={remove}>Remove them</button>
        </div>
      {:else}
        <div class="acts">
          <button class="btn small" onclick={() => (editing = true)}>{given ? 'Replace or change the unit' : 'Add check points'}</button>
          {#if given}<button class="btn small" onclick={() => (removing = true)}>Remove…</button>{/if}
        </div>
      {/if}
    {/if}
  {/if}
</div>

{#if opened}
  <Dialog title="Point {opened.label}" wide onclose={() => (opened = null)}>
    <CheckPhotos {project} point={opened.label} {pass} why={opened.why} />
    <div class="acts">
      {#if opened.at}<a class="btn" href={onModel}>Show on the model</a>{/if}
      <button class="btn" onclick={() => (opened = null)}>Close</button>
    </div>
  </Dialog>
{/if}

<style>
  .check { display: grid; gap: var(--sp-2); margin-bottom: var(--sp-3); font-family: var(--ui); font-size: var(--fs-md); }
  h4 { margin: 0; font-size: var(--fs-md); font-weight: 600; }
  p { margin: 0; max-width: 64ch; overflow-wrap: anywhere; }
  .figure { font-size: var(--fs-lg); font-weight: 500; }
  .figure.not { color: var(--warn-ink); }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
  table { border-collapse: collapse; justify-self: start; font-size: var(--fs-sm); }
  th, td { text-align: left; padding: var(--sp-1) var(--sp-4) var(--sp-1) 0; border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
  th { color: var(--text-dim); font-weight: 500; overflow-wrap: normal; }
  tr.far { color: var(--warn-ink); }
  .point { border: 0; background: none; padding: 0; color: var(--accent); text-decoration: underline; cursor: pointer; font-size: inherit; }
  form { display: grid; gap: var(--sp-3); justify-items: start; }
  .acts { display: flex; gap: var(--sp-2); flex-wrap: wrap; }
</style>
