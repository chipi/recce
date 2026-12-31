<script lang="ts">
  // Surveyed points on the report (ADR-0048, ADR-0049): give the two files, say which points
  // place the model and which check it, and read the error at the points no fit used. That figure
  // comes before anything else.
  import { onMount, tick } from 'svelte';
  import { withPass } from './passes.ts';
  import CheckPhotos from './CheckPhotos.svelte';
  import Dialog from './ui/Dialog.svelte';
  import { api } from './api.ts';
  import { byLabel, CONSEQUENCES, countLine, errorLine, farOut, farOutLine, holdNone, length, MOST_BYTES, near, NOT_USED, PLACE_SAID, placing, ROLES, rowNote, sorted, two, UNITS, type CheckPoints, type CheckRow, type Role, type Unit } from './checkPoints.ts';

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
  const placement = $derived(found?.placement ?? null);
  const placed = $derived(placing(found));
  const rows = $derived(result ? (placed ? byLabel(result.points) : sorted(result.points)) : []);
  const held = $derived(Object.values(found?.roles ?? {}).includes('check'));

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
  // One change after another: a select stays enabled, so that the keyboard stays on it.
  let changes = Promise.resolve();
  function setRoles(body: { placed: boolean; roles?: Record<string, Role> | null }) {
    changes = changes.then(async () => {
      refused = '';
      busy = true;
      try {
        took(await api.putCheckRoles(project, body), true);
      } catch (e) {
        refused = (e as Error).message;
      } finally {
        busy = false;
      }
    });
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
  <h4>{placed ? 'Control and check points' : 'Check points'}</h4>
  {#if failed}
    <p class="note">The check points did not load: {failed} <button class="btn small" onclick={() => load()}>Try again</button></p>
  {:else if !found}
    <p class="note" role="status">Reading the check points.</p>
  {:else}
    {#if result}
      {#if placed && placement}
        <p class={['figure', !placement.checked && 'not']}>{placement.line}</p>
        {#each placement.notes as note (note)}<p class="warn">{note}</p>{/each}
        {#if result.size.words}<p>{result.size.words}</p>{/if}
        {#if result.points_given}<p class="note">{countLine(result)}</p>{/if}
      {:else}
        {#if result.points_given}<p>{countLine(result)}</p>{/if}
        <p class={['figure', result.state !== 'figure' && 'not']}>{errorLine(result, kept)}</p>
        {#if result.near_line}<p class="warn">{result.near_line}</p>{/if}
        {#if result.size.words}<p>{result.size.words}</p>{/if}
        {#if farOutLine(result)}<p class="warn">{farOutLine(result)}</p>{/if}
        {#each placement?.notes ?? [] as note (note)}<p class="warn">{note}</p>{/each}
        <p class="note">{NOT_USED}</p>
      {/if}
      {#if result.points.length}
        <p class="note">Open a point to see it on its photographs.</p>
        <div class="scroll"><table aria-label={placed ? 'Control and check points' : 'Check points'} aria-busy={busy}>
          <thead><tr><th>Point</th>{#if placed}<th>Role</th>{/if}<th>Photographs</th><th>Error, left out</th><th>Pixels off in its photographs</th><th></th></tr></thead>
          <tbody>
            {#each rows as p (p.label)}
              <tr class={[far.has(p.label) && 'far']}>
                <td><button type="button" class="point mono" onclick={() => (opened = p)} title="Point {p.label} on the photographs that see it">{p.label}</button></td>
                {#if placed}
                  <td>
                    {#if pass}
                      {ROLES.find((r) => r.value === found?.roles[p.label])?.label ?? ''}
                    {:else}
                      <select class="input role" aria-label="Role of point {p.label}" value={found?.roles[p.label] ?? ''} onchange={(e) => setRoles({ placed: true, roles: { [p.label]: e.currentTarget.value as Role } })}>
                        {#if !found?.roles[p.label]}<option value="" disabled>Not usable</option>{/if}
                        {#each ROLES as r (r.value)}<option value={r.value}>{r.label}</option>{/each}
                      </select>
                    {/if}
                  </td>
                {/if}
                <td class="mono">{p.photographs ?? ''}</td>
                <td class="mono">{p.error === null ? '' : (placed ? near : length)(p.error, kept)}</td>
                <td class="mono">{p.pixels === null ? '' : two(p.pixels)}</td>
                <td class="says">{rowNote(p, far)}</td>
              </tr>
            {/each}
          </tbody>
        </table></div>
      {/if}
      {#if result.unknown_labels.length}<p class="note">Seen in the photographs and not among the points: {result.unknown_labels.join(', ')}.</p>{/if}
      {#if result.ambiguous_names.length}<p class="note">Names that two photographs answer to, not used: {result.ambiguous_names.join(', ')}.</p>{/if}
      {#if result.left_out.total}
        <details class="note">
          <summary>Observations not used ({result.left_out.total})</summary>
          <ul>{#each result.left_out.first as o, i (i)}<li>{o.photo}, point {o.label}: {o.why}</li>{/each}</ul>
        </details>
      {/if}
      {#if placed}
        <ul class="note">{#each CONSEQUENCES as c (c)}<li>{c}</li>{/each}</ul>
      {/if}
    {:else}
      <p>Give surveyed points and where each is seen in the photographs. They place the model, and the report says how far it is from those held back.</p>
    {/if}

    {#if !pass}
      {#if editing}
        <form onsubmit={save}>
          <label class="field">Points: label,X,Y,Z<input type="file" accept=".csv,.txt,text/plain,text/csv" required={!given} onchange={(e) => (pointsFile = e.currentTarget.files?.[0] ?? null)} /></label>
          <label class="field">Where each is seen: photo,label,x,y<input type="file" accept=".csv,.txt,text/plain,text/csv" required={!given} onchange={(e) => (seenFile = e.currentTarget.files?.[0] ?? null)} /></label>
          <label class="field">Unit of the points<select class="input" bind:value={unit}>{#each UNITS as u (u.value)}<option value={u.value}>{u.label}</option>{/each}</select></label>
          {#if !given}<p class="note">{PLACE_SAID}</p>{/if}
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
        {#if refused}<p class="err" role="alert">{refused}</p>{/if}
        {#if given && !given.error && result}
          {#if placed}
            <div class="acts">
              {#if held}<button class="btn small" disabled={busy} onclick={() => setRoles({ placed: true, roles: holdNone(found!.roles) })}>Hold none back</button>{/if}
              {#if placement?.chosen === 'person'}<button class="btn small" disabled={busy} onclick={() => setRoles({ placed: true, roles: null })}>Default choice</button>{/if}
              <button class="btn small" disabled={busy} onclick={() => setRoles({ placed: false })}>Do not place the model</button>
            </div>
          {:else}
            <p class="note">{PLACE_SAID}</p>
            <div class="acts"><button class="btn small primary" disabled={busy} onclick={() => setRoles({ placed: true })}>Place the model</button></div>
          {/if}
        {/if}
        <div class="acts">
          <button class="btn small" onclick={() => (editing = true)}>{given ? 'Replace or change the unit' : 'Add surveyed points'}</button>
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
  .check { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-2); margin-bottom: var(--sp-3); font-family: var(--ui); font-size: var(--fs-md); }
  h4 { margin: 0; font-size: var(--fs-md); font-weight: 600; }
  p { margin: 0; max-width: 64ch; overflow-wrap: anywhere; }
  .figure { font-size: var(--fs-lg); font-weight: 500; }
  .figure.not { color: var(--warn-ink); }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
  ul.note { margin: 0; padding-left: var(--sp-4); max-width: 64ch; }
  .role { height: 28px; padding-block: 0; }
  .says { min-width: 9em; }
  td.mono { white-space: nowrap; }
  .scroll { overflow-x: auto; }
  table { border-collapse: collapse; justify-self: start; font-size: var(--fs-sm); }
  th, td { text-align: left; padding: var(--sp-1) var(--sp-4) var(--sp-1) 0; border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
  th { color: var(--text-dim); font-weight: 500; overflow-wrap: normal; }
  tr.far { color: var(--warn-ink); }
  .point { border: 0; background: none; padding: 0; color: var(--accent); text-decoration: underline; cursor: pointer; font-size: inherit; }
  form { display: grid; gap: var(--sp-3); justify-items: start; }
  .acts { display: flex; gap: var(--sp-2); flex-wrap: wrap; }
</style>
