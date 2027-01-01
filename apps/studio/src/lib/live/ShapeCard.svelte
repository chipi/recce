<script lang="ts">
  // One result under the model: the figure large, one plain line, then the service's notes.
  import type { Card, NextId } from '../shapeCard.ts';
  import type { Snippet } from 'svelte';

  let { card, title = '', onnext, onstop, picture }: { card: Card; title?: string; onnext: (id: NextId) => void; onstop?: () => void; picture?: Snippet } = $props();

  let covering = $state(false);
</script>

<div class="card">
  <div class="words">
    <div aria-live="polite">
      {#if title}<p class="title">{title}</p>{/if}
      <p class="main">
        <strong class={[card.state === 'done' ? '' : card.state === 'working' ? 'working' : 'warn']}>{card.main}</strong>
        {#if card.plus}<span class="plus">{card.plus}</span>{/if}
        {#if card.covers}<button class="what" aria-expanded={covering} onclick={() => (covering = !covering)}>What does ± cover?</button>{/if}
      </p>
      {#if card.line}<p class="line">{card.line}</p>{/if}
    </div>
    {#if covering && card.covers}<p class="note">{card.covers}</p>{/if}
    {#if card.two}
      <ul class="legend" aria-label="The colours on the model">
        <li><i class="above"></i>Counted, above the flat base</li>
        <li><i class="below"></i>Counted, below it</li>
        <li><i class="base"></i>The flat base through your clicks</li>
        <li><i class="hole"></i>Nothing counted here</li>
      </ul>
    {/if}
    {#each card.notes as note (note)}<p class="note">{note}</p>{/each}
    {#if card.state === 'working' && onstop}
      <div class="acts"><button class="alt" onclick={onstop}>Stop</button></div>
    {:else if card.next.length}
      <div class="acts">
        {#each card.next as n, i (n.id)}<button class={[i === 0 && n.id !== 'set' ? 'go' : 'alt']} onclick={() => onnext(n.id)}>{n.label}</button>{/each}
      </div>
    {/if}
  </div>
  {@render picture?.()}
</div>

<style>
  .card { display: flex; flex-wrap: wrap; gap: var(--sp-4) var(--sp-6); align-items: flex-start; padding: var(--sp-3) var(--sp-5) var(--sp-4); }
  .words { flex: 1 1 240px; min-width: 0; display: grid; gap: var(--sp-2); }
  p { margin: 0; max-width: 72ch; overflow-wrap: anywhere; }
  .title { color: var(--text-faint); font-size: var(--fs-md); }
  .main { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--sp-1) var(--sp-3); }
  strong { font-size: clamp(26px, 3.4vw, 34px); line-height: 1.15; font-weight: 600; font-variant-numeric: tabular-nums; }
  strong.warn { color: var(--warn-ink); }
  strong.working::after { content: '…'; animation: pulse 1s ease-in-out infinite alternate; }
  @keyframes pulse { to { opacity: .2; } }
  @media (prefers-reduced-motion: reduce) { strong.working::after { animation: none; } }
  .plus { color: var(--text-dim); font-size: var(--fs-xl); }
  .line { font-size: var(--fs-lg); line-height: 1.45; margin-top: var(--sp-1); }
  .note { color: var(--text-dim); font-size: var(--fs-md); line-height: 1.45; }
  .legend { display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-4); list-style: none; margin: 0; padding: 0; color: var(--text-dim); font-size: var(--fs-md); }
  .legend li { display: flex; align-items: center; gap: var(--sp-2); }
  i { width: 18px; height: 12px; border-radius: 3px; display: inline-block; }
  .above { background: var(--plan-weak); }
  .below { background: var(--accent); }
  .base { background: var(--unconfirmed); }
  .hole { background: repeating-linear-gradient(45deg, var(--pin-stroke) 0 2px, var(--plan-weak) 2px 5px); border: 1px solid var(--border-strong); }
  .acts { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
  button { font: inherit; font-size: var(--fs-lg); min-height: 44px; padding: 0 var(--sp-4); border-radius: var(--r-3); cursor: pointer; border: 1px solid transparent; }
  button:focus-visible { outline: 3px solid var(--accent-ink); outline-offset: 2px; }
  .go { background: var(--button); color: var(--on-button); font-weight: 600; }
  .alt { background: var(--bg-hover); color: var(--text); border-color: var(--border); }
  .what { background: none; color: var(--accent-ink); padding: 0 var(--sp-1); font-size: var(--fs-md); text-decoration: underline; }
  @media (max-width: 760px) {
    .card { padding: var(--sp-2) var(--sp-3) var(--sp-3); }
    .words { flex-basis: 100%; }
  }
</style>
