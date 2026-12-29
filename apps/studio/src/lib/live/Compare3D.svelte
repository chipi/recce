<script lang="ts">
  // Two passes of a project in one 3D view (UXS-0001): an A | B switch flips the model in place.
  // Both models are loaded and one is drawn. It reads the passes and changes nothing.
  import { onMount, untrack } from 'svelte';
  import { api, type Datasheet } from '../api.ts';
  import { chosenKind, fitWords, keyAction, kindWords, KINDS, missingWords, offered, productOf, tooLarge, type Alignment, type CompareKind, type Side, type SideProduct } from '../compare.ts';
  import { CompareScene } from '../compareScene.ts';
  import { sceneTheme } from '../frame.svelte.ts';
  import { differences, passDate, type PassRow } from '../passes.ts';
  import { progressText } from '../products.ts';
  import Dialog from '../ui/Dialog.svelte';
  import Segmented from '../ui/Segmented.svelte';

  let { project, pair, onclose }: { project: string; pair: PassRow[]; onclose: () => void } = $props();

  const SIDES: Side[] = ['a', 'b'];
  // The two that were picked, for as long as the view is open.
  const passes = untrack(() => ({ a: pair[0], b: pair[1] }));
  const differs = differences(passes.a, passes.b);

  let side = $state<Side>('a');
  let asked = $state<CompareKind | null>(null);
  let sheets = $state.raw<Record<Side, Datasheet | null>>({ a: null, b: null });
  let sheetError = $state<Record<Side, string | null>>({ a: null, b: null });
  let alignment = $state.raw<Alignment | null>(null);
  let alignmentError = $state<string | null>(null);
  interface Model {
    state: 'none' | 'loading' | 'drawn' | 'error';
    received: number;
    total: number | null;
    error?: string;
  }
  const EMPTY: Model = { state: 'none', received: 0, total: null };
  let models = $state<Record<Side, Model>>({ a: EMPTY, b: EMPTY });

  const kind = $derived(chosenKind(asked, [sheets.a, sheets.b]));
  const product = (s: Side): SideProduct => (kind ? productOf(sheets[s], kind) : { state: 'none' });
  const fit = $derived(alignment ? fitWords(alignment, differs) : null);

  let host = $state<HTMLElement>();
  let scene = $state.raw<CompareScene | null>(null);
  const closing = new AbortController();
  // What each side's load is for; another kind or path replaces it.
  const loads: Partial<Record<Side, { key: string; abort: AbortController }>> = {};
  let again = $state(0);

  async function readSheet(s: Side) {
    sheetError[s] = null;
    try {
      const got = await api.datasheet(project, closing.signal, passes[s].id);
      sheets = { ...sheets, [s]: got };
    } catch (e) {
      if (!closing.signal.aborted) sheetError[s] = `Pass ${s.toUpperCase()} did not load: ${(e as Error).message}`;
    }
  }

  async function lineUp() {
    alignmentError = null;
    try {
      // A model opens seen from where it was photographed; without cameras, from the usual side.
      const camerasOf = (s: Side) => api.passCameras(project, closing.signal, passes[s].id).catch(() => null);
      const [got, a] = await Promise.all([api.passAlignment(project, passes.a.id, passes.b.id, closing.signal), camerasOf('a')]);
      // Not lined up, B stands in its own frame, where A's cameras say nothing.
      const b = got.fit ? null : await camerasOf('b');
      scene?.setFrame(got.fit, got.up);
      if (a) scene?.setCameras('a', a.cameras, got.up !== null);
      if (b) scene?.setCameras('b', b.cameras, b.frame.up !== null);
      // Models drawn before the answer stood unplaced: they are loaded again into the frame.
      for (const s of SIDES) drop(s);
      alignment = got;
    } catch (e) {
      if (!closing.signal.aborted) alignmentError = `The passes were not lined up: ${(e as Error).message}`;
    }
  }

  function drop(s: Side) {
    loads[s]?.abort.abort();
    delete loads[s];
    scene?.remove(s);
    models[s] = EMPTY;
  }

  async function load(s: Side, k: CompareKind, p: SideProduct & { state: 'ready' }, abort: AbortController) {
    const current = () => loads[s]?.abort === abort;
    models[s] = { state: 'loading', received: 0, total: null };
    try {
      let refused = false;
      const buf = await api.file(project, p.path, abort.signal, (received, total) => {
        if (tooLarge(k, p, total ?? received)) {
          refused = true;
          abort.abort();
        } else models[s] = { state: 'loading', received, total };
      }).catch((e) => {
        if (refused) throw new Error('it has no viewing copy, and the full mesh is too large to compare here');
        throw e;
      });
      if (!current() || !scene) return;
      if (await scene.add(s, k, buf, current)) models[s] = { ...EMPTY, state: 'drawn' };
    } catch (e) {
      if (!current()) return;
      models[s] = { ...EMPTY, state: 'error', error: `The ${kindWords(k)} did not load: ${(e as Error).message}` };
    }
  }

  $effect(() => {
    void again;
    // Loaded once the frame is known, so that no model jumps into it.
    if (!scene || (!alignment && !alignmentError)) return;
    for (const s of SIDES) {
      const k = kind;
      const p = product(s);
      const key = p.state === 'ready' ? `${k}:${p.path}` : `${k}`;
      untrack(() => {
        if (loads[s]?.key === key) return;
        drop(s);
        const abort = new AbortController();
        loads[s] = { key, abort };
        if (k && p.state === 'ready') void load(s, k, p, abort);
      });
    }
  });

  // While the Studio makes a viewing copy, that pass is asked again.
  $effect(() => {
    const waiting = SIDES.filter((s) => product(s).state === 'making');
    if (!waiting.length) return;
    const timer = setTimeout(() => waiting.forEach((s) => void readSheet(s)), 2000);
    return () => clearTimeout(timer);
  });

  $effect(() => {
    const s = side;
    scene?.show(s);
  });

  onMount(() => {
    const made = new CompareScene(host!, sceneTheme().surface);
    scene = made;
    void readSheet('a');
    void readSheet('b');
    void lineUp();
    return () => {
      closing.abort();
      for (const s of SIDES) loads[s]?.abort.abort();
      made.dispose();
    };
  });

  function retry() {
    if (sheetError[side]) return void readSheet(side);
    drop(side);
    again += 1;
  }

  // Ahead of the page under this one: its letter keys and Escape are not to act on it.
  function onKey(e: KeyboardEvent) {
    const typing = e.target instanceof Element && !!e.target.closest('input, textarea, select, [contenteditable]');
    const chord = e.metaKey || e.ctrlKey || e.altKey;
    if (!chord && (e.key === 'Escape' || (e.key.length === 1 && e.key !== ' '))) e.stopPropagation();
    const act = keyAction(e.key, { typing, chord });
    if (act === 'fit') scene?.fit();
    else if (act) side = act;
  }

  interface Said {
    text: string;
    failed?: boolean;
  }
  const said = $derived.by((): Said | null => {
    const s = side;
    if (sheetError[s]) return { text: sheetError[s]!, failed: true };
    if (!sheets[s] || (!alignment && !alignmentError)) return { text: `Loading pass ${s.toUpperCase()}` };
    if (!kind) return { text: 'Neither pass has a dense mesh or points.' };
    const p = product(s);
    if (p.state === 'none') return { text: missingWords(kind) };
    if (p.state === 'making') return { text: 'The viewing copy of this pass’s dense mesh is being made. It is shown here when it is ready.' };
    const m = models[s];
    if (m.state === 'error') return { text: m.error!, failed: true };
    return m.state === 'drawn' ? null : { text: progressText(kindWords(kind), m.received, m.total) };
  });
</script>

<svelte:window onkeydowncapture={onKey} />

<Dialog title="Compare in 3D" full {onclose}>
  <div class="tools">
    <div class="switch">
      <Segmented label="Pass shown" value={side} options={[{ id: 'a', label: 'A', title: 'The older pass (A)' }, { id: 'b', label: 'B', title: 'The newer pass (B)' }]} onchange={(id) => (side = id as Side)} />
    </div>
    <div class="kinds">
      <Segmented label="What is compared" value={kind} options={KINDS.map((k) => ({ ...k, disabled: !offered([sheets.a, sheets.b], k.id) }))} onchange={(id) => (asked = id as CompareKind)} />
    </div>
    <button class="btn" onclick={() => scene?.fit()} title="Fit the view to the model (F)">Fit</button>
    <button class="btn close" onclick={onclose} title="Close (Escape)">Close</button>
  </div>
  <p class="note which">
    {#each SIDES as s (s)}
      <span class={[side === s && 'on']}>{s.toUpperCase()}: {passDate(passes[s].made_at)}, {s === 'a' ? 'older' : 'newer'}{side === s ? ', shown' : ''}</span>
    {/each}
  </p>
  <div class="stage">
    <div class="canvas" bind:this={host} role="img" aria-label="The model of pass {side.toUpperCase()}"></div>
    {#if said}
      <div class="said" role={said.failed ? 'alert' : 'status'}>
        <span>{said.text}</span>
        {#if said.failed}<button class="btn small" onclick={retry}>Try again</button>{/if}
      </div>
    {/if}
  </div>
  <div class="below">
    {#if alignmentError}
      <p class="note" role="alert">{alignmentError} <button class="btn small" onclick={lineUp}>Try again</button></p>
    {:else if fit}
      <p class="note" role="status">{fit.text}{#if fit.warn}<span class="warn"> {fit.warn}</span>{/if}</p>
    {:else}
      <p class="note">Lining the passes up.</p>
    {/if}
    {#if differs.length}
      <table>
        <thead><tr><th scope="col">Figure</th>{#each SIDES as s (s)}<th scope="col" class={[side === s && 'on']}>{s.toUpperCase()}</th>{/each}</tr></thead>
        <tbody>
          {#each differs as d (d.label)}<tr><th scope="row">{d.label}</th><td class={[side === 'a' && 'on']}>{d.a}</td><td class={[side === 'b' && 'on']}>{d.b}</td></tr>{/each}
        </tbody>
      </table>
    {:else}
      <p class="note">Nothing the list records differs.</p>
    {/if}
  </div>
</Dialog>

<style>
  .tools { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); }
  .switch { width: 112px; }
  .kinds { width: 220px; max-width: 100%; }
  .close { margin-left: auto; }
  .which { display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-4); margin: 0; }
  .which .on { color: var(--text); font-weight: 500; }
  .stage {
    position: relative; flex: 1 0 auto; min-height: max(240px, 45vh); border: 1px solid var(--border); border-radius: var(--r-2); overflow: hidden;
    background: radial-gradient(120% 90% at 50% 40%, var(--view-glow) 0%, var(--view-edge) 70%);
  }
  .canvas { position: absolute; inset: 0; touch-action: none; }
  .said {
    position: absolute; left: 50%; top: var(--sp-3); transform: translateX(-50%); display: flex; align-items: center; gap: var(--sp-3);
    width: max-content; max-width: calc(100% - 2 * var(--sp-3)); padding: var(--sp-2) var(--sp-3);
    background: var(--bg-raised); border: 1px solid var(--border-strong); border-radius: var(--r-3); font-size: var(--fs-sm);
  }
  .below { flex: 0 1 auto; max-height: 28vh; min-height: 64px; overflow: auto; }
  .below p { margin: 0 0 var(--sp-2); }
  .warn { color: var(--warn-ink); }
  table { width: 100%; table-layout: fixed; border-collapse: collapse; font-size: var(--fs-sm); }
  th, td { text-align: left; vertical-align: top; padding: var(--sp-1) var(--sp-3) var(--sp-1) 0; border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
  th { font-weight: 500; color: var(--text-dim); }
  td { color: var(--text-dim); }
  td.on, th.on { color: var(--text); }
</style>
