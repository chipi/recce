<script lang="ts">
  // The sentence, the button and what does not fit (ADR-0052), for the report and the Live page.
  // It says what to draw on the model; the page that holds the model draws it.
  import { tick, untrack } from 'svelte';
  import { api, ApiError } from './api.ts';
  import type { CheckPoints } from './checkPoints.ts';
  import { mayChange } from './marking.ts';
  import type { Reference, Scale } from './measure.ts';
  import { card, spotCard, type Drawing, type Known, type SizeInput } from './size.ts';
  import SpotPhotos from './SpotPhotos.svelte';

  let {
    project,
    pass = null,
    checked,
    sized,
    index = $bindable(0),
    draw = $bindable(null),
    onchange,
    onnumbers,
    ontype,
    failed = ''
  }: {
    project: string;
    /** An earlier pass is only read. */
    pass?: string | null;
    checked: CheckPoints | null;
    sized: Scale | null;
    /** The length shown, of those there are. */
    index?: number;
    draw?: Drawing;
    /** A spot was left out: the service's new answer. */
    onchange: (found: CheckPoints) => void;
    /** Opens the tables, at the surveyed points or at the scale bars. */
    onnumbers: (at: 'points' | 'bars') => void;
    /** Where a length is typed on the model. */
    ontype: () => void;
    /** Why the surveyed points did not load. */
    failed?: string;
  } = $props();

  let known = $state.raw<Known[] | null>(null);
  let references = $state.raw<Reference[]>([]);
  let owner = $state(false);
  let read = $state(false);
  let spot = $state<number | null>(null);
  let telling = $state(false);
  let refused = $state('');
  let busy = $state(false);
  let unread = $state('');
  let root = $state<HTMLElement>();

  async function lengths(signal: AbortSignal) {
    try {
      known = (await api.knownLengths(project, signal, pass)).lengths;
      owner = true;
      unread = '';
    } catch (e) {
      if (signal.aborted) return;
      owner = mayChange(e instanceof ApiError ? e.status : null);
      known = null;
      // 403: a phone is not given them. Anything else is a fault, and is said.
      unread = e instanceof ApiError && e.status === 403 ? '' : (e as Error).message;
      references = await api.references(project, signal).then((got) => got.references, () => []);
    }
    read = true;
  }
  $effect(() => {
    void sized;
    const ctrl = new AbortController();
    untrack(() => void lengths(ctrl.signal));
    return () => ctrl.abort();
  });

  const input = $derived<SizeInput>({ checked, sized, known, references, owner, readOnly: !!pass, failed: failed || unread });
  const said = $derived(read ? card(input, index) : null);
  const one = $derived(spot === null ? null : spotCard(input, spot));
  $effect(() => {
    draw = one ? (one.at ? { kind: 'ring', at: one.at } : null) : (said?.draw ?? null);
  });

  async function focus(selector: string) {
    await tick();
    root?.querySelector<HTMLElement>(selector)?.focus();
  }
  function open(at: number) {
    spot = at;
    telling = false;
    refused = '';
    void focus('.spotacts button');
  }
  /** Back to the length: the keyboard goes where it was, or to the button that is left. */
  async function close() {
    spot = null;
    await tick();
    (root?.querySelector<HTMLElement>('.amber button') ?? root?.querySelector<HTMLElement>('.acts button'))?.focus();
  }
  function keep() {
    if (one && one.index + 1 < one.of) open(one.index + 1);
    else close();
  }
  async function leave() {
    if (!one) return;
    refused = '';
    busy = true;
    try {
      const answer = await api.putCheckRoles(project, { placed: true, roles: { [one.label]: 'aside' } });
      index = 0;
      onchange(answer);
      // The spot after it is now at this place; with none left, back to the length.
      await tick();
      if (!spotCard({ ...input, checked: answer }, 0)) await close();
      else void focus('.spotacts button');
    } catch (e) {
      refused = (e as Error).message;
    } finally {
      busy = false;
    }
  }
  function act(id: 'another' | 'choose' | 'second' | 'tell') {
    if (id === 'another') index += 1;
    else if (id === 'choose') onnumbers('points');
    else if (id === 'second') onnumbers('bars');
    else {
      telling = true;
      void focus('.telling button');
    }
  }
</script>

<div class="size-card" bind:this={root}>
  {#if !said}
    <div class="say"><p class="line" role="status">Reading what the model knows of its size.</p></div>
  {:else if one}
    <div class="say">
      <div class="words" aria-live="polite">
        <strong>{one.headline}</strong>
        {#if one.line}<p class="line">{one.line}</p>{/if}
        <p class="line">Look at the photographs: is the mark on the right spot?</p>
        {#if refused}<p class="err" role="alert">{refused}</p>{/if}
      </div>
      <div class="acts spotacts">
        {#if one.leave}<button class="alt" disabled={busy} onclick={leave}>Leave it out</button>{/if}
        <button class="alt" disabled={busy} onclick={keep}>{one.leave ? 'Keep it' : 'Next'}</button>
        <button class="alt" onclick={close}>Close</button>
      </div>
    </div>
    <div class="photos">
      {#key one.label}<SpotPhotos {project} point={one.label} {pass} />{/key}
    </div>
  {:else}
    <div class="say">
      <div class="words" aria-live="polite">
        <strong class={[said.tone === 'warn' && 'warn']}>{said.headline}</strong>
        {#if said.line}<p class="line">{said.line}</p>{/if}
      </div>
      {#if telling}
        <div class="acts telling">
          <button class="go" onclick={() => onnumbers('bars')}>Mark a bar in the photographs</button>
          <button class="alt" onclick={ontype}>Type a length on the model</button>
        </div>
      {:else if said.main}
        <div class="acts"><button class="go" onclick={() => act(said.main!.id)}>{said.main.label}</button></div>
      {/if}
    </div>
    {#if said.amber}
      <div class="amber">
        <svg viewBox="0 0 22 22" aria-hidden="true"><path d="M11 2 21 20H1zM11 9v5M11 16.2v1.5" /></svg>
        <span>{said.amber.text}</span>
        <button class="alt" onclick={() => (said.amber!.action === 'spots' ? open(0) : onnumbers(said.amber!.text.includes('bar') ? 'bars' : 'points'))}>Show me</button>
      </div>
    {/if}
  {/if}
</div>

<style>
  .size-card { font-family: var(--ui); background: var(--bg-panel); }
  .say { padding: var(--sp-4) var(--sp-5) var(--sp-5); display: flex; flex-wrap: wrap; gap: var(--sp-4) var(--sp-6); align-items: center; justify-content: space-between; }
  .words { flex: 1 1 340px; min-width: 0; display: grid; gap: var(--sp-1); }
  strong { font-size: clamp(22px, 3.4vw, 30px); line-height: 1.2; font-weight: 600; overflow-wrap: anywhere; }
  strong.warn { color: var(--warn-ink); }
  p { margin: 0; max-width: 68ch; overflow-wrap: anywhere; }
  .line { color: var(--text-dim); font-size: var(--fs-lg); line-height: 1.45; }
  .err { color: var(--error-ink); }
  .acts { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
  button { font: inherit; font-size: var(--fs-lg); min-height: 44px; padding: var(--sp-1) var(--sp-5); border-radius: var(--r-3); cursor: pointer; border: 1px solid transparent; }
  button:disabled { opacity: .5; cursor: default; }
  button:focus-visible { outline: 3px solid var(--accent-ink); outline-offset: 2px; }
  .go { background: var(--accent); color: var(--pin-text); font-weight: 600; }
  :global(:root[data-theme='light']) .go { background: var(--accent-ink); color: #fff; }
  .alt { background: var(--bg-hover); color: var(--text); border-color: var(--border); }
  .amber { display: flex; gap: var(--sp-3); align-items: center; border-top: 1px solid var(--border); padding: var(--sp-3) var(--sp-5); color: var(--warn-ink); font-size: var(--fs-lg); }
  .amber svg { width: 22px; height: 22px; flex: none; fill: none; stroke: currentColor; stroke-width: 2; stroke-linejoin: round; }
  .amber span { min-width: 0; }
  .amber button { flex: none; }
  .photos { display: grid; gap: var(--sp-2); padding: 0 var(--sp-5) var(--sp-4); }
  @media (max-width: 760px) {
    .say { padding: var(--sp-3) var(--sp-4) var(--sp-4); }
    .words { flex-basis: 100%; }
    .acts { width: 100%; flex-direction: column; }
    .acts button { width: 100%; }
    .amber { padding: var(--sp-3) var(--sp-4); }
    .photos { padding: 0 var(--sp-4) var(--sp-3); }
  }
</style>
