<script lang="ts">
  // The measuring tools, under the model (PRD-0004, "Measuring on the model"): the tray, the one
  // sentence while clicking, the card of a result, and "The numbers".
  import { canBack, canFinish, instruction, TOOLS } from '../bench.ts';
  import { cardOf, distanceCard, type NextId } from '../shapeCard.ts';
  import { flatCut } from '../shapeDrawing.ts';
  import { lengthNote } from '../measure.ts';
  import type { Measurer } from '../measurer.svelte.ts';
  import ShapeCard from './ShapeCard.svelte';
  import CutPicture from './CutPicture.svelte';
  import ToolIcon from './ToolIcon.svelte';
  import Numbers from './Numbers.svelte';
  import Icon from '../Icon.svelte';
  import X from 'phosphor-svelte/lib/XIcon';

  let { measurer, onfly }: { measurer: Measurer; onfly: (id: string) => void } = $props();

  const b = $derived(measurer.bench);
  const may = $derived(measurer.owner === true && !measurer.readOnly);
  const clicking = $derived(measurer.clicking && (b.spots.length > 0 || !!b.held || b.missed));
  const distance = $derived(measurer.distances.find((m) => m.id === measurer.selected));
  const shape = $derived(measurer.measured.find((s) => s.id === measurer.selected));
  const card = $derived.by(() => {
    if (measurer.refusal) return measurer.refusal.card;
    if (shape) return cardOf(shape);
    if (!distance) return null;
    const found = distanceCard(distance, lengthNote([distance], measurer.store.scale));
    return may && distance.reconstruction === measurer.shown ? found : { ...found, next: [] };
  });
  const shownCard = $derived(card && !may ? { ...card, next: [] } : card);
  const cut = $derived.by(() => {
    const outline = shape && measurer.outlines[shape.id];
    const ends = shape?.shape?.ends;
    if (shape?.kind !== 'section' || shape.state !== 'done' || !outline || !Array.isArray(ends)) return null;
    const flat = flatCut(outline.polylines, [ends[0].at, ends[1].at], measurer.up);
    const width = shape.figures.find((f) => f.figure === 'width');
    const height = shape.figures.find((f) => f.figure === 'height');
    return flat && width && height ? { flat, width, height, name: shape.name } : null;
  });
  const next = (id: NextId) => measurer.next(id, measurer.refusal ? null : (shape ?? null));
  const count = $derived(measurer.distances.length + measurer.measured.length);
  /** Asked for by the person; without tools the list is what there is. */
  let listAsked = $state<boolean | null>(null);
  const listOpen = $derived(listAsked ?? !may);
</script>

<section class="bench" aria-label="Measuring">
  {#if may}
    <div class="tray" role="group" aria-label="What do you want to know?">
      {#each TOOLS as t (t.id)}
        <button class="tool" aria-pressed={b.tool === t.id} onclick={() => measurer.send({ type: 'choose', tool: t.id })}>
          <ToolIcon tool={t.id} /><span>{t.label}</span>
        </button>
      {/each}
      <button class="close" aria-label="Close measuring" title="Close (Esc)" onclick={() => measurer.send({ type: 'close' })}><Icon of={X} /></button>
    </div>
  {:else if measurer.owner === false || measurer.readOnly}
    <div class="plain">
      <p>{measurer.owner === false ? 'On this device the figures can be read. Measuring is done on the Studio’s own computer, and the shapes are drawn there.' : 'This is an earlier pass: what was measured can be looked at, and nothing new is measured on it.'}</p>
      <button class="close" aria-label="Close measuring" title="Close (Esc)" onclick={() => measurer.send({ type: 'close' })}><Icon of={X} /></button>
    </div>
  {/if}

  {#if may && b.tool && (clicking || !shownCard)}
    <div class="asking">
      <p class="sentence" role="status" aria-live="polite">{measurer.busy ? 'Working it out' : measurer.available ? instruction(b) : 'A mesh is needed to measure on.'}</p>
      <div class="acts">
        {#if b.tool === 'long' && !b.held}
          <div class="pair" role="group" aria-label="How many spots">
            <button aria-pressed={!b.path} onclick={() => measurer.send({ type: 'path', on: false })}>Two spots</button>
            <button aria-pressed={b.path} onclick={() => measurer.send({ type: 'path', on: true })}>Several spots</button>
          </div>
        {/if}
        {#if canBack(b)}<button class="alt" onclick={() => measurer.send({ type: 'back' })}>Back a spot</button>{/if}
        {#if canFinish(b)}<button class="go" onclick={() => measurer.send({ type: 'finish' })}>Done</button>{/if}
        <button class="alt" onclick={() => measurer.send({ type: 'escape' })}>Leave</button>
      </div>
    </div>
  {:else if shownCard}
    <ShapeCard card={shownCard} title={measurer.refusal ? '' : (shape?.name ?? distance?.name ?? '')} onnext={next} onstop={shape && may ? () => measurer.stop(shape) : undefined}>
      {#snippet picture()}
        {#if cut}<CutPicture {...cut} />{/if}
      {/snippet}
    </ShapeCard>
  {:else if may}
    <p class="sentence idle" role="status" aria-live="polite">Pick what you want to know.</p>
  {/if}

  {#if measurer.error && !measurer.form}<p class="err" role="alert">{measurer.error}</p>{/if}
  {#if measurer.doomed}
    <p class="undo" role="status"><span>Deleted “{measurer.doomed.name}”.</span><button class="alt" onclick={() => measurer.keep()}>Undo</button></p>
  {/if}

  <div class="fold">
    <button class="summary" aria-expanded={listOpen} onclick={() => (listAsked = !listOpen)}>{listOpen ? '▾' : '▸'} The numbers <span>{count || ''}</span></button>
    {#if listOpen}<div class="list"><Numbers {measurer} {onfly} /></div>{/if}
  </div>
</section>

<style>
  .bench { background: var(--bg-panel); border-top: 1px solid var(--border-strong); overflow: auto; min-height: 0; font-family: var(--ui); }
  p { margin: 0; }
  button { font: inherit; cursor: pointer; }
  button:focus-visible { outline: 3px solid var(--accent-ink); outline-offset: 2px; }
  .tray { display: flex; gap: var(--sp-2); padding: var(--sp-2) var(--sp-3) 0 var(--sp-5); align-items: stretch; }
  .tool { flex: 1 1 0; max-width: 128px; display: inline-flex; flex-direction: column; justify-content: center; align-items: center; gap: 2px; min-height: 60px; padding: var(--sp-1); border-radius: var(--r-3); border: 1px solid var(--border); background: var(--bg-field); color: var(--text-dim); font-size: var(--fs-md); line-height: 1.2; text-align: center; }
  .tool:hover { color: var(--text); background: var(--bg-hover); }
  .tool[aria-pressed='true'] { border-color: var(--accent-ink); background: var(--accent-soft); color: var(--text); box-shadow: inset 0 0 0 1px var(--accent-ink); }
  .close { margin-left: auto; width: 44px; min-height: 44px; display: grid; place-items: center; background: none; border: 0; color: var(--text-dim); flex: none; }
  .plain { display: flex; align-items: center; gap: var(--sp-3); padding: var(--sp-2) var(--sp-3) 0 var(--sp-5); color: var(--text-dim); font-size: var(--fs-md); }
  .asking { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--sp-3) var(--sp-5); padding: var(--sp-3) var(--sp-5) var(--sp-4); }
  .sentence { flex: 1 1 320px; font-size: clamp(20px, 2.4vw, 26px); font-weight: 600; line-height: 1.25; }
  .sentence.idle { padding: var(--sp-3) var(--sp-5) var(--sp-4); }
  .acts { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
  .acts .alt, .acts .go, .undo button { min-height: 44px; padding: 0 var(--sp-4); border-radius: var(--r-3); border: 1px solid var(--border); background: var(--bg-hover); color: var(--text); font-size: var(--fs-lg); }
  .acts .go { background: var(--button); color: var(--on-button); border-color: transparent; font-weight: 600; }
  .pair { display: inline-flex; border: 1px solid var(--border); border-radius: var(--r-3); padding: 2px; background: var(--bg-field); }
  .pair button { min-height: 40px; padding: 0 var(--sp-3); border: 0; border-radius: var(--r-2); background: none; color: var(--text-dim); }
  .pair button[aria-pressed='true'] { background: var(--accent-soft); color: var(--text); }
  .err { color: var(--error-ink); padding: 0 var(--sp-5) var(--sp-2); }
  .undo { display: flex; gap: var(--sp-3); align-items: center; padding: var(--sp-1) var(--sp-5) var(--sp-3); }
  .fold { border-top: 1px solid var(--border); }
  .summary { width: 100%; text-align: left; min-height: 44px; padding: 0 var(--sp-5); background: none; border: 0; color: var(--text); font-weight: 600; font-size: var(--fs-lg); }
  .summary span { color: var(--text-faint); font-weight: 400; margin-left: var(--sp-2); }
  .list { padding: 0 var(--sp-5) var(--sp-4); }
  @media (max-width: 760px) {
    .tray { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)) 44px; gap: var(--sp-1); padding: var(--sp-2) var(--sp-2) 0; }
    .tool { max-width: none; gap: 0; font-size: var(--fs-sm); }
    .close { grid-column: 4; grid-row: 1; width: 44px; margin: 0; }
    .asking { padding: var(--sp-2) var(--sp-3) var(--sp-3); }
    .sentence { flex-basis: 100%; }
    .summary, .list, .err, .undo { padding-left: var(--sp-3); padding-right: var(--sp-3); }
  }
</style>
