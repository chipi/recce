<script lang="ts">
  // Surveyed points on the report (ADR-0048, ADR-0049): give the two files, say which points
  // place the model and which check it, and read the error at the points no fit used. That figure
  // comes before anything else.
  import { onMount, tick } from 'svelte';
  import { withPass } from './passes.ts';
  import CheckPhotos from './CheckPhotos.svelte';
  import Dialog from './ui/Dialog.svelte';
  import MarkPoint from './MarkPoint.svelte';
  import { api, ApiError } from './api.ts';
  import { marksCount, mayChange, type MarkPointRow, type MarksOverview } from './marking.ts';
  import { byLabel, CONSEQUENCES, countLine, errorLine, farOut, farOutLine, holdNone, length, MOST_BYTES, near, NOT_USED, PLACE_SAID, placing, ROLES, rowNote, sorted, two, UNITS, type CheckPoints, type CheckRow, type Role, type Unit } from './checkPoints.ts';

  let {
    project,
    pass = null,
    onchange,
    onfail
  }: {
    project: string;
    /** An earlier pass is only read. */
    pass?: string | null;
    /** Told of what the service says, at first and after a change. */
    onchange?: (found: CheckPoints, changed: boolean) => void;
    /** They did not load: said by the page too, where this part is folded. */
    onfail?: (why: string) => void;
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
  let pasted = $state('');
  // Null for a pass that is only read and for who may not mark (a phone): no marking controls.
  let marking = $state.raw<MarksOverview | null>(null);
  let marked = $state(false);
  // False until the marking route says this role may change the points (a phone's may not).
  let owner = $state(false);
  let dropping = $state(false);
  /** The label the panel opened at, '' for the first still to mark; null while it is closed. */
  let at = $state<string | null>(null);
  let downloadSaid = $state('');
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

  const waiting = $derived(new Map((marking?.points ?? []).map((p) => [p.label, p])));
  // Points with no row in the figures: all of them until something is marked.
  const unmarked = $derived((marking?.points ?? []).filter((p) => !rows.some((r) => r.label === p.label)));
  const anyMarks = $derived((marking?.points ?? []).some((p) => p.hand + p.file > 0));

  function took(answer: CheckPoints, changed: boolean) {
    found = answer;
    unit = answer.given?.unit ?? unit;
    onchange?.(answer, changed);
    void overview();
  }
  async function overview() {
    if (pass) return;
    try {
      const got = await api.marksOverview(project);
      owner = true;
      marking = found?.given && !found.given.error ? got : null;
    } catch (e) {
      marking = null;
      owner = mayChange(e instanceof ApiError ? e.status : null);
      if (found?.given && !(e instanceof ApiError && (e.status === 403 || e.status === 404))) refused = (e as Error).message;
    }
  }
  /** The figures are read again only now: reading them while marking would say what was seen. */
  async function closeMarking() {
    at = null;
    if (!marked) return;
    marked = false;
    try {
      took(await api.checkPoints(project, undefined, pass), true);
    } catch (e) {
      failed = (e as Error).message;
    }
  }
  async function dropUnused() {
    refused = '';
    busy = true;
    try {
      for (const u of marking?.unused ?? []) await api.removeMark(project, u.label, u.run_id, u.photo_id);
      dropping = false;
      took(await api.checkPoints(project, undefined, pass), true);
    } catch (e) {
      refused = (e as Error).message;
      void overview();
    } finally {
      busy = false;
    }
  }
  async function downloadMarks() {
    downloadSaid = '';
    try {
      const { blob, leftOut } = await api.marksFile(project);
      const url = URL.createObjectURL(blob);
      Object.assign(document.createElement('a'), { href: url, download: 'observations.csv' }).click();
      URL.revokeObjectURL(url);
      if (leftOut) downloadSaid = `${leftOut} mark${leftOut === 1 ? '' : 's'} made by hand could not be written to the file.`;
    } catch (e) {
      downloadSaid = `The marks did not download: ${(e as Error).message}`;
    }
  }
  async function load(signal?: AbortSignal) {
    failed = '';
    onfail?.('');
    try {
      took(await api.checkPoints(project, signal, pass), false);
      if (location.hash === '#check-points') {
        await tick();
        section?.scrollIntoView();
      }
    } catch (e) {
      if (!signal?.aborted) onfail?.((failed = (e as Error).message));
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
    if (pointsFile && pasted.trim()) {
      refused = 'Choose a points file or paste the lines, not both.';
      return;
    }
    for (const [file, name] of [[pointsFile, 'points'], [seenFile, 'observations']] as const) {
      if (file && file.size > MOST_BYTES) {
        refused = `The ${name} file is larger than 1 MB.`;
        return;
      }
    }
    busy = true;
    try {
      const points = pasted.trim() ? pasted : await pointsFile?.text();
      const observations = await seenFile?.text();
      took(await api.giveCheckPoints(project, { points, observations, unit }), true);
      editing = false;
      pointsFile = seenFile = null;
      pasted = '';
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
          <thead><tr><th>Point</th>{#if placed}<th>Role</th>{/if}<th>Photographs</th><th>Error, left out</th><th>Pixels off in its photographs</th>{#if marking}<th>Marks</th>{/if}<th></th></tr></thead>
          <tbody>
            {#each rows as p (p.label)}
              <tr class={[far.has(p.label) && 'far']}>
                <td><button type="button" class="point mono" onclick={() => (opened = p)} title="Point {p.label} on the photographs that see it">{p.label}</button></td>
                {#if placed}
                  <td>
                    {#if pass || !owner}
                      <span class="name">{ROLES.find((r) => r.value === found?.roles[p.label])?.label ?? ''}</span>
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
                {#if marking}<td class="marks">{@render marksCell(waiting.get(p.label))}</td>{/if}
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

    {#if marking}
      {#if unmarked.length}
        <div class="scroll"><table aria-label="Points to mark">
          <thead><tr><th>Point</th><th>Role</th><th>Marks</th></tr></thead>
          <tbody>
            {#each unmarked as p (p.label)}
              <tr><td class="mono">{p.label}</td><td>{ROLES.find((r) => r.value === p.role)?.label ?? ''}</td><td class="marks">{@render marksCell(p)}</td></tr>
            {/each}
          </tbody>
        </table></div>
      {/if}
      {#if marking.error}<p class="err">{marking.error}</p>{/if}
      <div class="acts">
        <button class={['btn small', marking.points.some((p) => !p.usable) && 'primary']} onclick={() => (at = '')}>Mark points</button>
        {#if anyMarks}<button class="btn small" onclick={downloadMarks}>Download the marks</button>{/if}
      </div>
      {#if downloadSaid}<p class="note" role="status">{downloadSaid}</p>{/if}
      {#if marking.unused.length}
        <p class="note">Marks made by hand that are not used:</p>
        <ul class="note">{#each marking.unused as u (`${u.label} ${u.run_id} ${u.photo_id}`)}<li>Point {u.label}: {u.why}.</li>{/each}</ul>
        {#if dropping}
          <p>Remove the unused marks? This cannot be undone.</p>
          <div class="acts">
            <button class="btn small" onclick={() => (dropping = false)}>Keep them</button>
            <button class="btn small" disabled={busy} onclick={dropUnused}>Remove them</button>
          </div>
        {:else}
          <div class="acts"><button class="btn small" onclick={() => (dropping = true)}>Remove the unused marks</button></div>
        {/if}
      {/if}
    {/if}

    {#if !pass && owner}
      {#if editing}
        <form onsubmit={save}>
          <label class="field">Points: label,X,Y,Z<input type="file" accept=".csv,.txt,text/plain,text/csv" required={!given && !pasted.trim()} onchange={(e) => (pointsFile = e.currentTarget.files?.[0] ?? null)} /></label>
          <label class="field paste">Or paste them, one a line<textarea class="input mono" rows="4" spellcheck="false" placeholder="P1,455012.431,434108.220,38.114" bind:value={pasted}></textarea></label>
          <p class="note">Coordinates are in a local or projected frame, in metres or the unit chosen below, with height up; latitude and longitude in degrees must be converted first.</p>
          <label class="field">Where each is seen: photo,label,x,y (optional)<input type="file" accept=".csv,.txt,text/plain,text/csv" onchange={(e) => (seenFile = e.currentTarget.files?.[0] ?? null)} /></label>
          <p class="note">Without this file, mark the points in the photographs here.</p>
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
        <p>Remove the points from the project, with their file of marks and the marks made by hand?</p>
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

{#snippet marksCell(row: MarkPointRow | undefined)}
  {#if row}<span>{marksCount(row)}</span><button class="btn small" aria-label="Mark point {row.label}" onclick={() => (at = row.label)}>Mark</button>{/if}
{/snippet}

{#if at !== null}
  <MarkPoint {project} start={at || null} onclose={closeMarking} onchange={() => (marked = true)} />
{/if}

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
  .paste { justify-self: stretch; max-width: 64ch; }
  textarea.input { height: auto; padding-block: var(--sp-2); resize: vertical; width: 100%; }
  .name, .marks { white-space: nowrap; }
  .marks span { display: block; }
  .acts { display: flex; gap: var(--sp-2); flex-wrap: wrap; }
</style>
