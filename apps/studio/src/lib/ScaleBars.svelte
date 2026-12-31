<script lang="ts">
  // Scale bars on the report (ADR-0051): give a bar's length, mark its two ends, and read what the
  // service says of the bars. A paired phone has the service's statement and nothing to press.
  import { onMount, tick, untrack } from 'svelte';
  import { api, ApiError } from './api.ts';
  import { BAR_UNITS, barBody, barLength, barSays, endMarks, formOf, notesBeside, othersLine, type BarChange, type BarForm, type BarList, type BarRow } from './bars.ts';
  import { mayChange } from './marking.ts';
  import type { Scale } from './measure.ts';
  import MarkBarEnd from './MarkBarEnd.svelte';

  let {
    project,
    pass = null,
    scale,
    onchange
  }: {
    project: string;
    /** An earlier pass is only read. */
    pass?: string | null;
    /** The scale of the pass shown, as the report has it. */
    scale: Scale | null;
    /** A bar or a mark changed, and so the size may have. */
    onchange: () => void;
  } = $props();

  const EMPTY = 'Any bar of known length in the scene gives the model its size. Say its length and mark its two ends in at least two photographs.';

  let found = $state.raw<BarList | null>(null);
  // Null until the bars' route has answered; false where it refuses this role.
  let owner = $state<boolean | null>(null);
  let failed = $state('');
  let refused = $state('');
  let busy = $state(false);
  type Form = BarForm & { id: string | null };
  const fresh = (): Form => ({ ...formOf(null), id: null });
  /** The form a button opened, for a new bar (no id) or a kept one. */
  let form = $state<Form | null>(null);
  /** The form that stands where there is no bar yet. */
  let first = $state(fresh());
  let removing = $state<string | null>(null);
  /** The bar the marking panel opened at; null while it is closed. */
  let marking = $state<string | null>(null);
  let marked = false;
  let section = $state<HTMLElement>();
  /** Where the keyboard goes back to. */
  let from = '';

  const bars = $derived(found?.bars ?? []);
  const statement = $derived(bars.length ? (scale?.statement ?? '') : '');
  const notes = $derived(notesBeside(statement, found?.state.notes ?? []));
  const changing = $derived(!pass && !!owner && !found?.error);
  // With no bar the form stands open: it is the way in.
  const shown = $derived(form ?? (bars.length ? null : first));

  async function load(signal?: AbortSignal) {
    failed = '';
    try {
      found = await api.bars(project, signal, pass);
      owner = true;
    } catch (e) {
      if (signal?.aborted) return;
      owner = mayChange(e instanceof ApiError ? e.status : null) ? null : false;
      if (owner !== false) failed = (e as Error).message;
    }
  }
  onMount(() => {
    const ctrl = new AbortController();
    void load(ctrl.signal);
    return () => ctrl.abort();
  });

  async function refocus() {
    await tick();
    section?.querySelector<HTMLElement>(`[data-focus="${from}"]`)?.focus();
  }
  function open(bar: BarRow | null) {
    from = bar ? `edit-${bar.id}` : 'add';
    refused = '';
    removing = null;
    form = { ...formOf(bar), id: bar?.id ?? null };
  }
  function close() {
    form = null;
    refused = '';
    void refocus();
  }

  async function change(act: () => Promise<BarList>): Promise<boolean> {
    if (busy) return false;
    busy = true;
    refused = '';
    try {
      found = await act();
      onchange();
      return true;
    } catch (e) {
      refused = (e as Error).message;
      return false;
    } finally {
      busy = false;
    }
  }

  async function save(event: SubmitEvent) {
    event.preventDefault();
    if (!shown) return;
    const said = barBody(shown);
    if ('refused' in said) {
      refused = said.refused;
      return;
    }
    const { id } = shown;
    if (await change(() => (id ? api.editBar(project, id, said.body) : api.addBar(project, said.body)))) {
      first = fresh();
      // A new bar is the last listed: the next thing to do is to mark its ends.
      if (!id) from = `mark-${found?.bars.at(-1)?.id}`;
      close();
    }
  }
  const edit = (bar: BarRow, body: BarChange) => void change(() => api.editBar(project, bar.id, body));
  async function remove(bar: BarRow) {
    if (await change(() => api.removeBar(project, bar.id))) {
      removing = null;
      from = 'add';
      void refocus();
    }
  }
  function mark(bar: BarRow) {
    from = `mark-${bar.id}`;
    marking = bar.id;
  }
  function closeMarking() {
    marking = null;
    void refocus();
    if (!marked) return;
    marked = false;
    void load();
    onchange();
  }
  const focused = (node: HTMLElement) => node.focus();
</script>

{#if owner !== false || scale?.bars}
  <div class="bars" id="scale-bars" bind:this={section}>
    <h4>Scale bars</h4>
    {#if owner === false}
      <p>{scale?.statement}</p>
    {:else if failed}
      <p class="note">The scale bars did not load: {failed} <button class="btn small" onclick={() => load()}>Try again</button></p>
    {:else if !found}
      <p class="note" role="status">Reading the scale bars.</p>
    {:else}
      {#if found.error}<p class="err" role="alert">{found.error}</p>{/if}
      {#if !bars.length}
        <p>{EMPTY}</p>
      {:else}
        {#if statement}<p>{statement}</p>{/if}
        {#if notes.length}<ul class="note">{#each notes as note (note)}<li>{note}</li>{/each}</ul>{/if}
        <div class="scroll">
          <table aria-label="Scale bars" aria-busy={busy}>
            <thead><tr><th>Bar</th><th>Length</th><th>Usable marks</th><th>As the other bars size it</th></tr></thead>
            {#each bars as bar (bar.id)}
              <tbody class={[bar.disagrees && 'far']}>
                <tr>
                  <td class="name">{bar.name}</td>
                  <td class="mono length">{barLength(bar)}</td>
                  <td class="mono ends">{#each endMarks(bar) as end (end)}<span>{end}</span>{/each}</td>
                  <td class="mono">{othersLine(bar)}</td>
                </tr>
                <tr class="below">
                  <td colspan="4">
                    {#each barSays(bar) as said (said)}<p class={[bar.disagrees && 'warn']}>{said}</p>{/each}
                    {#if changing}
                      {#if removing === bar.id}
                        <div class="acts" role="alertdialog" aria-label="Remove {bar.name}?">
                          <span>Remove “{bar.name}” and its marks?</span>
                          <button class="btn small" {@attach focused} onclick={() => ((removing = null), (from = `remove-${bar.id}`), refocus())}>Keep it</button>
                          <button class="btn small" onclick={() => remove(bar)}>Remove it</button>
                        </div>
                      {:else}
                        <div class="acts">
                          <button class="btn small" data-focus="mark-{bar.id}" aria-label="Mark ends of {bar.name}" onclick={() => mark(bar)}>Mark ends</button>
                          <button class="btn small" data-focus="edit-{bar.id}" aria-label="Edit {bar.name}" onclick={() => open(bar)}>Edit</button>
                          <button class="btn small" aria-label="{bar.aside ? 'Use again' : 'Set aside'}: {bar.name}" onclick={() => edit(bar, { aside: !bar.aside })}>{bar.aside ? 'Use again' : 'Set aside'}</button>
                          <button class="btn small" data-focus="remove-{bar.id}" aria-label="Remove {bar.name}" onclick={() => (removing = bar.id)}>Remove…</button>
                        </div>
                      {/if}
                    {/if}
                  </td>
                </tr>
              </tbody>
            {/each}
          </table>
        </div>
      {/if}

      {#if changing}
        {#if shown}
          <form onsubmit={save} aria-label={shown.id ? 'Change the bar' : 'Add a bar'}>
            <label class="field">Name (optional)<input class="input" maxlength="100" autocomplete="off" bind:value={shown.name} {@attach (node) => { if (untrack(() => form)) node.focus(); }} /></label>
            <label class="field short">Length<input class="input mono" inputmode="decimal" autocomplete="off" maxlength="20" required bind:value={shown.length} /></label>
            <label class="field short">Unit<select class="input" bind:value={shown.unit}>{#each BAR_UNITS as u (u)}<option value={u}>{u}</option>{/each}</select></label>
            <label class="field short" title="How far off the length may be, in the same unit: 19 times in 20. Empty: half of its last digit, at most 1%">Good to ± (optional)<input class="input mono" inputmode="decimal" autocomplete="off" bind:value={shown.tolerance} /></label>
            <div class="acts">
              <button class="btn small primary" disabled={busy}>{shown.id ? 'Save' : 'Add bar'}</button>
              {#if form}<button type="button" class="btn small" onclick={close}>Cancel</button>{/if}
            </div>
          </form>
        {:else}
          <div class="acts"><button class="btn small" data-focus="add" onclick={() => open(null)}>Add a bar</button></div>
        {/if}
      {/if}
      {#if refused}<p class="err" role="alert">{refused}</p>{/if}
    {/if}
  </div>
{/if}

{#if marking !== null}
  <MarkBarEnd {project} start={marking} onclose={closeMarking} onchange={() => (marked = true)} />
{/if}

<style>
  .bars { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-2); margin-bottom: var(--sp-3); font-family: var(--ui); font-size: var(--fs-md); }
  h4 { margin: 0; font-size: var(--fs-md); font-weight: 600; }
  p { margin: 0; max-width: 64ch; overflow-wrap: anywhere; }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
  ul.note { margin: 0; padding-left: var(--sp-4); max-width: 64ch; }
  .scroll { overflow-x: auto; }
  table { border-collapse: collapse; justify-self: start; font-size: var(--fs-sm); }
  th, td { text-align: left; vertical-align: top; padding: var(--sp-1) var(--sp-4) var(--sp-1) 0; overflow-wrap: break-word; }
  th { color: var(--text-dim); font-weight: 500; overflow-wrap: normal; border-bottom: 1px solid var(--border); }
  .below td { padding-top: 0; padding-bottom: var(--sp-2); border-bottom: 1px solid var(--border); }
  .below p { margin-bottom: var(--sp-1); }
  .name { font-weight: 500; }
  .length { white-space: nowrap; }
  .ends span { display: block; white-space: nowrap; }
  .far .name, .far td.mono { color: var(--warn-ink); }
  form { display: flex; flex-wrap: wrap; align-items: end; gap: var(--sp-3); }
  /* A field's label is dim; what is typed in it is not. */
  form .input { color: var(--text); }
  .short .input { width: 9em; }
  .acts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); }
</style>
